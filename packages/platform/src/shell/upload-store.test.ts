import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { tokenStore } from '../api-client/token-store'
import { createResumeStore, fingerprint, type ResumeEntry } from '../upload/resume'
import { memoryStorage } from '../upload/test-utils'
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
