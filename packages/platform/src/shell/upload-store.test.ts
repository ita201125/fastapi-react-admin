import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { tokenStore } from '../api-client/token-store'
import { createResumeStore, fingerprint, type ResumeEntry } from '../upload/resume'
import { deferred, memoryStorage } from '../upload/test-utils'
import { useUploadStore } from './upload-store'

const client = vi.hoisted(() => ({
  api: { GET: vi.fn(), POST: vi.fn(), DELETE: vi.fn() },
  uploadFile: vi.fn(),
  uploadBlob: vi.fn(),
}))
vi.mock('../api-client/client', () => client)
vi.mock('../upload/hash', () => ({ sha256File: async () => 'file-hash' }))
const toast = vi.hoisted(() => ({ warning: vi.fn(), error: vi.fn() }))
vi.mock('@admin/ui/components/toast', () => ({ toast }))

const jwt = (id: string) => `e30.${btoa(JSON.stringify({ sub: id, session_uuid: 's1' }))}.sig`
const user = '2048601263834267648'
const file = new File(['bytes'], 'big.zip', { lastModified: 1 })
const fp = fingerprint(file)

function seed(extra: Partial<ResumeEntry>) {
  createResumeStore(user).set(fp, {
    upload_id: 'old',
    name: file.name,
    size: file.size,
    lastModified: 1,
    source: '附件',
    created_at: Date.now(),
    ...extra,
  })
}

beforeEach(() => {
  tokenStore.clear()
  useUploadStore.getState().reset()
  vi.resetAllMocks()
  vi.stubGlobal('localStorage', memoryStorage())
  client.api.GET.mockImplementation(async (path: string) => {
    if (path.includes('/check?')) return null
    // 小于阈值：续传选回来的文件走一次性上传就够测收尾了
    if (path.endsWith('/upload-policy')) return { chunk_threshold: Infinity, chunk_size: 10 }
    if (path.endsWith('/multipart/old'))
      return { upload_id: 'old', size: file.size, chunk_size: 10, total_parts: 1, uploaded_parts: [] }
    throw new Error(`unexpected request ${path}`)
  })
  client.api.POST.mockResolvedValue(null)
  client.uploadFile.mockResolvedValue({ id: '2049629108245233664' })
  tokenStore.set(jwt(user))
})

afterEach(() => {
  tokenStore.clear()
  vi.unstubAllGlobals()
})

async function continueFromTray() {
  useUploadStore.getState().bind(vi.fn())
  await vi.waitFor(() => expect(useUploadStore.getState().resumable).toHaveLength(1))
  expect(useUploadStore.getState().continueResumable(fp, file)).toBe(true)
  await vi.waitFor(() => expect(useUploadStore.getState().items[0]?.status).toBe('done'))
}

describe('从浮窗「继续」的续传（#495）', () => {
  it('续传记录里有挂载目标：传完补挂到原业务对象', async () => {
    seed({ attach: { target_type: 'notice', target_id: '2049629108245233000' } })
    await continueFromTray()
    expect(client.api.POST).toHaveBeenCalledWith('/api/v1/sys/files/relations', {
      body: { file_ids: ['2049629108245233664'], target_type: 'notice', target_id: '2049629108245233000' },
    })
    expect(toast.warning).not.toHaveBeenCalled()
  })

  it('有收尾但没有可存的目标（公告草稿的附件）：明说只进了文件管理', async () => {
    seed({ needsReattach: true })
    await continueFromTray()
    expect(client.api.POST).not.toHaveBeenCalledWith('/api/v1/sys/files/relations', expect.anything())
    expect(toast.warning).toHaveBeenCalledTimes(1)
  })

  it('文件管理页传的（没有收尾）：什么都不补', async () => {
    seed({})
    await continueFromTray()
    expect(client.api.POST).not.toHaveBeenCalled()
    expect(toast.warning).not.toHaveBeenCalled()
  })
})

/** 走分片：阈值 1 字节；status('old') 第一次（浮窗核对）活着、第二次（真正续传时）已过期 */
function chunkedServer() {
  const complete = deferred<{ id: string }>()
  let oldLookups = 0
  client.api.GET.mockImplementation(async (path: string) => {
    if (path.includes('/check?')) return null
    if (path.endsWith('/upload-policy')) return { chunk_threshold: 1, chunk_size: 10 }
    if (path.endsWith('/multipart/old')) {
      oldLookups++
      if (oldLookups === 1)
        return { upload_id: 'old', size: file.size, chunk_size: 10, total_parts: 1, uploaded_parts: [] }
      throw Object.assign(new Error('gone'), { httpStatus: 404 })
    }
    throw new Error(`unexpected request ${path}`)
  })
  client.api.POST.mockImplementation(async (path: string) => {
    if (path.endsWith('/multipart'))
      return { upload_id: 'fresh', size: file.size, chunk_size: 10, total_parts: 1, uploaded_parts: [] }
    if (path.endsWith('/complete')) return complete.promise
    return null
  })
  client.uploadBlob.mockResolvedValue(undefined)
  return complete
}

describe('续传时旧会话已过期、重开分片会话（#501 评审）', () => {
  it.each([
    ['attach', { attach: { target_type: 'notice', target_id: '2049629108245233000' } }],
    ['needsReattach', { needsReattach: true }],
  ] as const)('新写入的续传记录仍带 %s —— 再刷新一次也能补上', async (_label, extra) => {
    seed(extra)
    chunkedServer()
    useUploadStore.getState().bind(vi.fn())
    await vi.waitFor(() => expect(useUploadStore.getState().resumable).toHaveLength(1))
    useUploadStore.getState().continueResumable(fp, file)
    await vi.waitFor(() => expect(useUploadStore.getState().items[0]?.status).toBe('finalizing'))
    expect(createResumeStore(user).get(fp)).toMatchObject({ upload_id: 'fresh', ...extra })
  })
})

describe('关浮窗后合并中的那一项（#495 / #501 评审）', () => {
  it('关掉浮窗不取消它；之后失败要弹 toast（浮窗不在，行上看不到）', async () => {
    const complete = chunkedServer()
    useUploadStore.getState().enqueue([file])
    await vi.waitFor(() => expect(useUploadStore.getState().items[0]?.status).toBe('finalizing'))
    useUploadStore.getState().close()
    expect(useUploadStore.getState().items[0]?.status).toBe('finalizing')
    complete.reject(new Error('merge failed'))
    await vi.waitFor(() => expect(useUploadStore.getState().items[0]?.status).toBe('failed'))
    expect(toast.error).toHaveBeenCalledTimes(1)
  })

  it('浮窗开着时失败不重复弹（行上已经写着失败）', async () => {
    const complete = chunkedServer()
    useUploadStore.getState().enqueue([file])
    await vi.waitFor(() => expect(useUploadStore.getState().items[0]?.status).toBe('finalizing'))
    complete.reject(new Error('merge failed'))
    await vi.waitFor(() => expect(useUploadStore.getState().items[0]?.status).toBe('failed'))
    expect(toast.error).not.toHaveBeenCalled()
  })
})
