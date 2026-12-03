import { describe, expect, it } from 'vitest'

import { emptyQuery } from './types'
import type { FilterField, QueryValue } from './types'
import { defaultViewToApply } from './value'

const FIELDS: FilterField[] = [
  { key: 'username', label: '账号', type: 'text', defaultVisible: true },
  { key: 'status', label: '状态', type: 'select', defaultVisible: true, options: [{ value: 1, label: '正常' }] },
]

const VIEWS = [
  { id: 'v1', name: '普通', value: emptyQuery(FIELDS) },
  { id: 'v2', name: '默认', isDefault: true, value: emptyQuery(FIELDS) },
]

describe('defaultViewToApply', () => {
  it('当前没有生效条件时套用默认视图', () => {
    expect(defaultViewToApply(VIEWS, emptyQuery(FIELDS), FIELDS)?.id).toBe('v2')
  })

  it('地址栏已经带着条件（深链 / F5 / 分享链接）时不套用', () => {
    const fromUrl: QueryValue = {
      ...emptyQuery(FIELDS),
      basic: [{ id: 'c1', field: 'username', op: 'like', value: 'admin' }],
    }
    expect(defaultViewToApply(VIEWS, fromUrl, FIELDS)).toBeUndefined()
  })

  it('摆着空格子不算有条件', () => {
    const blank: QueryValue = {
      ...emptyQuery(FIELDS),
      basic: [{ id: 'c1', field: 'username', op: 'like', value: '' }],
    }
    expect(defaultViewToApply(VIEWS, blank, FIELDS)?.id).toBe('v2')
  })

  it('没有默认视图时什么都不套', () => {
    expect(defaultViewToApply(VIEWS.slice(0, 1), emptyQuery(FIELDS), FIELDS)).toBeUndefined()
  })
})
