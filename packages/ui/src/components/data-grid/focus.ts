/**
 * 键盘导航的焦点格。按**行 id** 记，不按下标（#494）。
 *
 * 开了虚拟滚动时渲染出来的只是一个窗口，`bodyRows.map((r, i) => …)` 的 `i` 是
 * **窗口下标** —— 原来焦点按它记，滚一下窗口挪了，同一个下标落到别的数据行上；
 * 方向键也只能在窗口里走。按 id 记就和滚动位置无关。
 */
export type GridFocus = { rowId: string; c: number }

/**
 * 方向键移动焦点。`rowIds` 是**全部**可导航行（不是窗口里那几行）。
 * 返回新焦点和它在 `rowIds` 里的下标（虚拟滚动用它把那一行滚进视野）；没有行时返回 null。
 */
export function moveGridFocus(
  rowIds: readonly string[],
  cur: GridFocus | null,
  dr: number,
  dc: number,
  colCount: number
): { focus: GridFocus; index: number } | null {
  if (rowIds.length === 0) return null
  const at = cur ? rowIds.indexOf(cur.rowId) : -1
  const r = Math.max(0, Math.min(rowIds.length - 1, (at < 0 ? 0 : at) + dr))
  const c = Math.max(0, Math.min(Math.max(0, colCount - 1), (cur?.c ?? 0) + dc))
  return { focus: { rowId: rowIds[r]!, c }, index: r }
}
