import { describe, expect, it } from 'vitest'

import type { OnlineSession } from './api'
import { filterSessions } from './filter'

function s(uuid: string, status: number, expire: string): OnlineSession {
  return {
    id: '1',
    session_uuid: uuid,
    username: uuid,
    nickname: uuid,
    ip: '127.0.0.1',
    os: '',
    browser: '',
    device: '',
    client: 'web',
    status,
    last_login_time: '2026-12-01 00:00:00',
    last_active_time: '2026-12-01 00:00:00',
    expire_time: expire,
  }
}

const ALL = [s('a', 1, '2026-12-03 10:00:00'), s('b', 0, '2026-12-03 11:00:00')]

describe('filterSessions', () => {
  it('没提交过搜索 / 重置时「连接」缺省只看在线', () => {
    expect(filterSessions(ALL, {}, false).map((x) => x.session_uuid)).toEqual(['a'])
  })

  it('提交过之后，缺省的「连接」就是用户选的「不限」', () => {
    expect(filterSessions(ALL, {}, true).map((x) => x.session_uuid)).toEqual(['b', 'a'])
  })

  it('显式选了离线', () => {
    expect(filterSessions(ALL, { online: 0 }, true).map((x) => x.session_uuid)).toEqual(['b'])
  })
})
