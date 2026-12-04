import { afterEach, describe, expect, it } from 'vitest'

import { formatDateTime, getDisplayTimeZone, setDisplayTimeZone } from '@admin/i18n'

/**
 * `meQuery` 在 queryFn 里把 `me.timezone` 设成显示时区。后端按 Python `zoneinfo` 校验，
 * 浏览器 / Electron 用自己的 ICU —— 两份库不同步时，不校验就存会让之后每一次
 * 时间格式化都抛 RangeError，凡是显示时间的页签都进错误块（#494）。
 */
afterEach(() => setDisplayTimeZone(null))

const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'

describe('setDisplayTimeZone', () => {
  it('认识的时区照存', () => {
    setDisplayTimeZone('America/Sao_Paulo')
    expect(getDisplayTimeZone()).toBe('America/Sao_Paulo')
  })

  it('浏览器不认识的时区回落到浏览器时区，格式化不抛', () => {
    setDisplayTimeZone('Not/AZone')
    expect(getDisplayTimeZone()).toBe(browserZone())
    expect(() => formatDateTime('2026-12-03T10:00:00+08:00')).not.toThrow()
  })
})
