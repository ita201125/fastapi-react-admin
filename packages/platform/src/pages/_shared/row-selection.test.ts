import type { RowSelectionState } from '@tanstack/react-table'
import { describe, expect, it } from 'vitest'

import { deselect } from './row-selection'

describe('deselect', () => {
  it('删掉的那条从选中里剔除，其余的保留', () => {
    expect(deselect(['a'])({ a: true, b: true })).toEqual({ b: true })
  })

  it('一次剔除多条', () => {
    expect(deselect(['a', 'c'])({ a: true, b: true, c: true })).toEqual({ b: true })
  })

  it('删的那条本来就没选中时原样返回同一个对象（不触发重渲染）', () => {
    const prev: RowSelectionState = { b: true }
    expect(deselect(['a'])(prev)).toBe(prev)
  })
})
