import { afterEach, describe, expect, it } from 'vitest'

import { createResumeStore, resumeFollowUp, type ResumeEntry } from './resume'
import { memoryStorage } from './test-utils'

describe('用户各自的续传记录', () => {
  it('同名同尺寸文件分属两个账号，B 的清理不删除 A 的记录，A 下次登录仍可恢复', () => {
    const storage = memoryStorage()
    const a = createResumeStore('2048601263834267648', storage)
    const b = createResumeStore('2048601263834267649', storage)
    const entry: ResumeEntry = {
      upload_id: 'session-a',
      name: 'private.zip',
      size: 100,
      lastModified: 1,
      created_at: Date.now(),
    }
    a.set('same-file', entry)
    expect(b.list()).toEqual([])
    b.set('same-file', { ...entry, upload_id: 'session-b' })
    b.remove('same-file')
    expect(createResumeStore('2048601263834267648', storage).get('same-file')).toEqual(entry)
  })

  it('旧的无归属记录不会被当前用户认领或送到后端核对', () => {
    const storage = memoryStorage()
    storage.setItem(
      'admin:uploads:resume',
      JSON.stringify({ fp: { upload_id: 'unknown-owner', created_at: Date.now() } }),
    )
    expect(createResumeStore('user-b', storage).list()).toEqual([])
    // 不认领，也不留着：里面是上一个人的文件名
    expect(storage.getItem('admin:uploads:resume')).toBeNull()
  })
})

describe('访问 localStorage 本身就抛错的环境（#495）', () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  afterEach(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original)
    else delete (globalThis as { localStorage?: Storage }).localStorage
  })

  it('Chrome「阻止所有 Cookie」/ 沙箱 iframe：读写都不抛，当没有续传记录', () => {
    Object.defineProperty(globalThis, 'localStorage', {
      configurable: true,
      get() {
        throw new DOMException('The operation is insecure.', 'SecurityError')
      },
    })
    const store = createResumeStore('user-a')
    const entry: ResumeEntry = { upload_id: 's', name: 'a.zip', size: 1, lastModified: 1, created_at: Date.now() }
    expect(() => store.set('fp', entry)).not.toThrow()
    expect(store.get('fp')).toBeUndefined()
    expect(store.list()).toEqual([])
    expect(() => store.remove('fp')).not.toThrow()
  })
})

describe('resumeFollowUp', () => {
  it('有挂载目标就补挂；有收尾没目标就提示回原页面；都没有什么都不做', () => {
    const target = { target_type: 'notice', target_id: '1' }
    expect(resumeFollowUp({ attach: target })).toEqual({ kind: 'attach', target })
    expect(resumeFollowUp({ needsReattach: true })).toEqual({ kind: 'reattach' })
    expect(resumeFollowUp({})).toBeNull()
  })
})
