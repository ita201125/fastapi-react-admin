import { describe, expect, it } from 'vitest'

import { bulkToggle } from './multi-select-state'

describe('bulkToggle', () => {
  it('全选只加过滤后看得见的那几项，已选的原样保留', () => {
    expect(bulkToggle(['x'], ['a', 'b'])).toEqual({ allOn: false, next: ['x', 'a', 'b'] })
  })

  it('已经部分选中时只补没选的，不重复', () => {
    expect(bulkToggle(['a'], ['a', 'b']).next).toEqual(['a', 'b'])
  })

  it('取消全选只去掉可见的那一批，不在 options 里的值留着', () => {
    expect(bulkToggle(['gone', 'a', 'b', 'c'], ['a', 'b'])).toEqual({ allOn: true, next: ['gone', 'c'] })
  })

  it('过滤后一项都没有时不算全选，点了也不动值', () => {
    expect(bulkToggle(['a'], [])).toEqual({ allOn: false, next: ['a'] })
  })
})
