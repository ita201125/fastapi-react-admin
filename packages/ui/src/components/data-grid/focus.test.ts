import { describe, expect, it } from 'vitest'

import { moveGridFocus } from './focus'

const IDS = Array.from({ length: 200 }, (_, i) => `row-${i}`)

describe('moveGridFocus', () => {
  it('按行 id 往下走一行，和虚拟窗口滚到哪无关', () => {
    // 焦点在第 150 行（虚拟滚动下它在窗口里的下标可能是 3），往下是第 151 行
    expect(moveGridFocus(IDS, { rowId: 'row-150', c: 2 }, 1, 0, 5)).toEqual({
      focus: { rowId: 'row-151', c: 2 },
      index: 151,
    })
  })

  it('还没有焦点时从第一行起步', () => {
    expect(moveGridFocus(IDS, null, 1, 0, 5)?.focus).toEqual({ rowId: 'row-1', c: 0 })
  })

  it('到边界停住', () => {
    expect(moveGridFocus(IDS, { rowId: 'row-199', c: 4 }, 1, 1, 5)?.focus).toEqual({ rowId: 'row-199', c: 4 })
    expect(moveGridFocus(IDS, { rowId: 'row-0', c: 0 }, -1, -1, 5)?.focus).toEqual({ rowId: 'row-0', c: 0 })
  })

  it('焦点行已经不在了（被筛掉）时从第一行算', () => {
    expect(moveGridFocus(IDS, { rowId: 'gone', c: 1 }, 0, 0, 5)?.focus).toEqual({ rowId: 'row-0', c: 1 })
  })

  it('没有行时返回 null', () => {
    expect(moveGridFocus([], null, 1, 0, 5)).toBeNull()
  })
})
