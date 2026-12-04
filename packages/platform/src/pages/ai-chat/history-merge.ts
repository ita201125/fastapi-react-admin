import type { Bubble } from './message'

/**
 * 历史回来时，眼前的气泡换成什么（#499）。
 *
 * - `mine`：眼前这些气泡属于这个会话、而且本地刚在这里发过一轮（不是刚切过来的）
 * - 历史还没回来：`mine` 时保留眼前的（不能把刚发的那句清掉），否则清空（不能留着上一个会话的气泡）
 * - 历史回来了：整体换成历史 —— 卡片 / 轨迹 / 报错都要从历史还原；`mine` 时把**没落库**的那几条
 *   （`localOnly`：被后端当场拒掉的轮次）接在末尾
 *
 * 🔴 不能按条数比「历史比眼前少就不换」：被拒过一轮之后库里永远比本地少两条，此后历史再也换不进来；
 * `get_messages` 的 limit 把 tool 消息算进去再过滤，长对话也会落进这个分支；另一个页签同时发成功、条数相等时
 * 又会把被拒那一轮的提示盖掉（PR #504 评审）
 */
export function mergeHistory(prev: readonly Bubble[], history: readonly Bubble[] | undefined, mine: boolean): Bubble[] {
  if (!history) return mine ? [...prev] : []
  if (!mine) return [...history]
  return [...history, ...prev.filter((b) => b.localOnly)]
}
