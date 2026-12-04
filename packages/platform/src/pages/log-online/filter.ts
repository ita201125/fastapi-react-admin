import type { OnlineSession } from './api'

/**
 * 在线用户页的前端筛选 + 排序（接口不分页、不搜索，见 index.tsx 文件头）。
 *
 * `touched` = 用户提交过至少一次搜索 / 重置。没提交过时 `online` 缺省按「只看在线」
 * 处理；提交过之后原样尊重（「不限」也是 undefined，不能再套默认）。
 */
export function filterSessions(
  all: readonly OnlineSession[],
  params: { q?: unknown; online?: unknown },
  touched: boolean
): OnlineSession[] {
  const kw = String(params.q ?? '')
    .trim()
    .toLowerCase()
  let list = all
  if (kw) {
    list = list.filter(
      (s) =>
        s.username.toLowerCase().includes(kw) ||
        s.nickname.toLowerCase().includes(kw) ||
        s.ip.toLowerCase().includes(kw)
    )
  }
  const online = params.online ?? (touched ? undefined : 1)
  if (online !== undefined) list = list.filter((s) => s.status === Number(online))
  /**
   * 接口给的是 Redis SCAN 顺序（等于随机），必须自己排。
   *
   * 排序键用 **expire_time** 而不是 last_login_time：
   * `last_login_time` 是**用户**的最后登录时间，同一个人的多个会话经常一模一样
   * （刷新 token 也会把旧的 last_login_time 抄进新 token），排出来是一堆并列；
   * 而 expire_time = 会话创建时间 + 固定 TTL，**每个会话都不同**，倒序就是
   * 「最新的会话在最前」。并列时再用 last_login_time 兜一层。
   *
   * 两个字段都是 'YYYY-MM-DD HH:mm:ss'，可以直接字典序比。
   */
  return [...list].sort(
    (a, b) => b.expire_time.localeCompare(a.expire_time) || b.last_login_time.localeCompare(a.last_login_time)
  )
}
