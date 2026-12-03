import { describe, expect, it } from 'vitest'

import { BulkDeleteError, settleBulkDelete } from './bulk-delete'

const ok: PromiseSettledResult<unknown> = { status: 'fulfilled', value: null }
const ko: PromiseSettledResult<unknown> = { status: 'rejected', reason: new Error('x') }

describe('settleBulkDelete', () => {
  it('全部成功不抛', () => {
    expect(() => settleBulkDelete(['a', 'b'], [ok, ok])).not.toThrow()
  })

  it('部分失败：抛 BulkDeleteError，带出成功的 id（页面只剔除这些）', () => {
    let err: unknown
    try {
      settleBulkDelete(['a', 'b', 'c'], [ok, ko, ok])
    } catch (e) {
      err = e
    }
    expect(err).toBeInstanceOf(BulkDeleteError)
    expect((err as BulkDeleteError).succeeded).toEqual(['a', 'c'])
  })

  it('全部失败：成功列表为空，选中一个都不动', () => {
    expect(() => settleBulkDelete(['a'], [ko])).toThrow(BulkDeleteError)
    try {
      settleBulkDelete(['a'], [ko])
    } catch (e) {
      expect((e as BulkDeleteError).succeeded).toEqual([])
    }
  })
})
