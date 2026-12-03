import type { RowSelectionState } from '@tanstack/react-table'

/**
 * 从行选中里剔除已经不存在的记录（#494）。
 *
 * 单条删除成功后必须调用：选中态是按 `getRowId` 存的一组 id，删掉的那条
 * 不剔除的话，批量条还写着「已选 2」，接下来的批量删除会把它一起发出去 ——
 * 用户页逐条 DELETE，会弹「1 / 2 项删除失败」，而另一条其实已经删掉了。
 *
 * 写成 updater 是为了直接喂给 `setRowSelection`，不用闭包里的旧 state。
 */
export function deselect(ids: readonly string[]) {
  return (prev: RowSelectionState): RowSelectionState => {
    if (!ids.some((id) => id in prev)) return prev
    const next = { ...prev }
    for (const id of ids) delete next[id]
    return next
  }
}
