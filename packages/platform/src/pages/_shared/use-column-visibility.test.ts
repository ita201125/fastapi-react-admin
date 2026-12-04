import { describe, expect, it } from 'vitest'

import { HIDE_NONE, parseHidden, serializeHidden } from './use-column-visibility'

describe('列显隐 ↔ URL', () => {
  it('没有默认隐藏列时与原行为一致', () => {
    expect(parseHidden(undefined)).toEqual({})
    expect(parseHidden('browser,os')).toEqual({ browser: false, os: false })
    expect(serializeHidden({ os: false, browser: false, ip: true })).toBe('browser,os')
    expect(serializeHidden({ ip: true })).toBeUndefined()
  })

  it('URL 没有 hide 时按默认隐藏', () => {
    expect(parseHidden(undefined, ['session_uuid'])).toEqual({ session_uuid: false })
  })

  it('和默认一致时不写 URL', () => {
    expect(serializeHidden({ session_uuid: false }, ['session_uuid'])).toBeUndefined()
  })

  it('把默认隐藏的列勾出来：写占位值，读回来是全部显示（不被默认值摁回去）', () => {
    const hide = serializeHidden({ session_uuid: true }, ['session_uuid'])
    expect(hide).toBe(HIDE_NONE)
    expect(parseHidden(hide, ['session_uuid'])).toEqual({})
  })

  it('「恢复默认」写的是空对象：回到默认（不写 URL），不是全部显示', () => {
    expect(serializeHidden({}, ['session_uuid'])).toBeUndefined()
    expect(parseHidden(serializeHidden({}, ['session_uuid']), ['session_uuid'])).toEqual({ session_uuid: false })
    // 没有默认隐藏列的页面，空对象同样是不写
    expect(serializeHidden({})).toBeUndefined()
  })

  it('默认之外再隐藏一列', () => {
    const hide = serializeHidden({ session_uuid: false, ip: false }, ['session_uuid'])
    expect(hide).toBe('ip,session_uuid')
    expect(parseHidden(hide, ['session_uuid'])).toEqual({ ip: false, session_uuid: false })
  })
})
