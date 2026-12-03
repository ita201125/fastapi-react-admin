/**
 * 发起审批草稿上的「AI 填的、还没核对」标记（`wf_draft.ai_filled`，#111 第 3 条）。
 *
 * 移动端没有「AI 帮我填」，也没有逐项点「没问题」的按钮 —— 但网页端填了一半的草稿手机上能接着填（#224 2b），
 * 所以标记要**原样带着走**：
 *
 * - 🔴 保存草稿时把读到的标记写回去（去掉人改过的字段）。原来写死 `ai_filled: []`，手机上改一个字，
 *   自动保存就把服务端的标记清空，回到网页端「AI 填的，请核对」全没了，那些值看起来和人自己填的一样（#496）
 * - 🔴 还有没核对的就不让提交，提示去网页端核对（或者在手机上把那一项改过 —— 改了就算核对过，同 web）
 *
 * 不 import 任何东西：`tests/ai-marks.test.mjs` 直接在 Node 里跑。判据和 web `start-sheet.tsx` 一致。
 */

type Values = Record<string, unknown>

/** 恢复草稿时：只留草稿里确实有这个字段的标记（同 web：`id in initial`） */
export function restoreMarks(marks: readonly string[] | null | undefined, initial: Values | null | undefined): string[] {
  if (!marks || !initial) return []
  return marks.filter((id) => typeof id === 'string' && id in initial)
}

/** 人改了 AI 填的字段 = 核对过了，标记去掉。按 JSON 比（数组 / 对象值同 web） */
export function keepUntouchedMarks(marks: readonly string[], prev: Values, next: Values): string[] {
  const kept = marks.filter((id) => JSON.stringify(next[id]) === JSON.stringify(prev[id]))
  return kept.length === marks.length ? (marks as string[]) : kept
}

/**
 * 拦提交的那几项：按显示条件不显示的字段除外 —— 它画不出来，拦着就是一张永远交不了的单
 * （它的值服务端也不存，同 web `pendingMarks`）
 */
export function pendingMarks(marks: readonly string[], inactive: ReadonlySet<string>): string[] {
  return marks.filter((id) => !inactive.has(id))
}
