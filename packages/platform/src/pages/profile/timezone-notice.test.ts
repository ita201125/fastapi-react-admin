import { describe, expect, it } from 'vitest'

import { timezoneNotice } from './timezone-notice'

describe('timezoneNotice', () => {
  it('存的时区本设备不认识、已回落到系统时区：说不支持，不说「按上面选的显示」', () => {
    expect(timezoneNotice('Mars/Olympus', 'Asia/Shanghai', 'Asia/Shanghai')).toBe('unsupported')
  })

  it('生效的就是存的、和系统时区不同：原来那条提示', () => {
    expect(timezoneNotice('Asia/Tokyo', 'Asia/Tokyo', 'Asia/Shanghai')).toBe('mismatch')
  })

  it('三者一致 / 还没取到账号：不提示', () => {
    expect(timezoneNotice('Asia/Shanghai', 'Asia/Shanghai', 'Asia/Shanghai')).toBeNull()
    expect(timezoneNotice(undefined, 'Asia/Shanghai', 'Asia/Shanghai')).toBeNull()
  })
})
