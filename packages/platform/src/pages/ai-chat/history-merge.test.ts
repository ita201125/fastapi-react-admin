import { describe, expect, it } from 'vitest'

import { mergeHistory } from './history-merge'
import type { Bubble } from './message'

const user = (id: string, extra: Partial<Bubble> = {}): Bubble => ({ id, role: 'user', content: id, ...extra })
const bot = (id: string, extra: Partial<Bubble> = {}): Bubble => ({ id, role: 'assistant', content: id, ...extra })

describe('mergeHistory（#499 · PR #504 评审）', () => {
  it('历史没回来：本地刚发过就留着，刚切过来就清空', () => {
    const prev = [user('u1', { localOnly: true }), bot('a1', { localOnly: true })]
    expect(mergeHistory(prev, undefined, true)).toEqual(prev)
    expect(mergeHistory(prev, undefined, false)).toEqual([])
  })

  it('首句被当场拒掉、历史是空数组：那句话和报错都还在', () => {
    const prev = [user('u1', { localOnly: true }), bot('a1', { localOnly: true })]
    expect(mergeHistory(prev, [], true).map((b) => b.id)).toEqual(['u1', 'a1'])
  })

  it('被拒过一轮、之后发成功：历史照样换进来（卡片 / 轨迹从历史还原），被拒那一轮接在末尾', () => {
    const prev = [
      user('u1', { localOnly: true }),
      bot('a1', { localOnly: true }),
      user('u-local-2'),
      bot('a-local-2'),
    ]
    const history = [user('m2'), bot('m3', { tools: [{ name: 't', ok: true, perm: null, durationMs: null }] })]
    const out = mergeHistory(prev, history, true)
    expect(out.map((b) => b.id)).toEqual(['m2', 'm3', 'u1', 'a1'])
    expect(out[1].tools).toEqual([{ name: 't', ok: true, perm: null, durationMs: null }])
  })

  it('另一个页签同时发成功、条数相等：被拒那一轮的提示不被盖掉', () => {
    const prev = [user('u1', { localOnly: true }), bot('a1', { localOnly: true })]
    const history = [user('m1'), bot('m2')]
    expect(mergeHistory(prev, history, true).map((b) => b.id)).toEqual(['m1', 'm2', 'u1', 'a1'])
  })

  it('不是本地刚发的会话：完全以历史为准，不带上别处的 localOnly', () => {
    const prev = [user('u1', { localOnly: true }), bot('a1', { localOnly: true })]
    expect(mergeHistory(prev, [user('m1')], false).map((b) => b.id)).toEqual(['m1'])
  })
})
