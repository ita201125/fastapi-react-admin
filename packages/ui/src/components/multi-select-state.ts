/**
 * `MultiSelect` 底部「全选 / 取消全选」的算法（纯逻辑，能单测）。
 *
 * 🔴 只作用于**当前搜索过滤后**看得见、可用的那一批（#494）。原来是
 * `onValueChange(allOn ? [] : enabled)`：
 *
 * - 搜「销售」剩 3 项点全选，选中的却是全部可用项 —— 用户只看得见 3 个
 * - 整体替换，会把「已选但不在 options 里」的值（项被停用 / 选项还没取回来）静默抹掉
 *
 * 现在：全选 = 当前值 ∪ 可见可用项；取消全选只去掉可见可用项，别的原样留着。
 */
export function bulkToggle(
  selected: readonly string[],
  visibleEnabled: readonly string[]
): { allOn: boolean; next: string[] } {
  const on = new Set(selected)
  const allOn = visibleEnabled.length > 0 && visibleEnabled.every((v) => on.has(v))
  if (allOn) {
    const drop = new Set(visibleEnabled)
    return { allOn, next: selected.filter((v) => !drop.has(v)) }
  }
  return { allOn, next: [...selected, ...visibleEnabled.filter((v) => !on.has(v))] }
}
