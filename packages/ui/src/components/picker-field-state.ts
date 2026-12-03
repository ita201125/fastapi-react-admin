/**
 * `PickerField` 的 `onOpenChange` 守卫（纯逻辑，能单测）。
 *
 * 输入框不是 `PopoverTrigger`，Base UI 把点输入框算成「点在浮层外面」，
 * 按下鼠标就发 `onOpenChange(false, { reason: 'outside-press' })` —— 这一下要吞掉。
 *
 * 🔴 只吞 `outside-press`（#494）。原来只看 `event.target` 在不在输入框里，
 * 而焦点就在输入框时按 Esc，keydown 的 target **正是**输入框，
 * `escape-key` 的关闭也被一起吞了：面板怎么按 Esc 都关不掉。
 */
export function shouldIgnoreClose(
  next: boolean,
  reason: string | undefined,
  targetInsideField: boolean
): boolean {
  return !next && reason === "outside-press" && targetInsideField
}
