import * as React from 'react'
import type { ColumnVisibilityState, OnChangeFn } from '@tanstack/react-table'

/**
 * 「全部列都显示」的占位值。只在页面有**默认隐藏列**时用得上：
 * 那时 URL 里没有 `hide` 表示「按默认隐藏」，用户把默认隐藏的列也勾出来之后
 * 得有个不同于「没有 hide」的写法，否则下一次渲染又被默认值摁回去。
 */
export const HIDE_NONE = '-'

/** URL 里的 `hide` → 列显隐 state。`hide` 缺省时用 `defaultHidden` */
export function parseHidden(hide: string | undefined, defaultHidden: readonly string[] = []): ColumnVisibilityState {
  const ids = hide === undefined ? defaultHidden : hide.split(',').filter((id) => id && id !== HIDE_NONE)
  return Object.fromEntries(ids.map((id) => [id, false]))
}

/**
 * 列显隐 state → URL 里的 `hide`。和默认一致时返回 `undefined`，URL 保持干净。
 *
 * 🔴 **一个键都没有的 `{}` 是「恢复默认」**（`DataTableColumnVisibility` 的按钮写的就是它），
 * 返回 `undefined`；逐列勾出来的状态带着显式的 `true` 键，那才写 `HIDE_NONE`。
 * 不分开的话在线用户页点「恢复默认」反而把默认隐藏的 UUID 列勾了出来、URL 写成 `hide=-`（#501 评审）。
 */
export function serializeHidden(
  state: ColumnVisibilityState,
  defaultHidden: readonly string[] = []
): string | undefined {
  if (Object.keys(state).length === 0) return undefined
  const hidden = Object.entries(state)
    .filter(([, visible]) => visible === false)
    .map(([id]) => id)
    .sort()
  const defaults = [...defaultHidden].sort()
  if (hidden.join(',') === defaults.join(',')) return undefined
  if (hidden.length === 0) return HIDE_NONE
  return hidden.join(',')
}

/**
 * 列显隐进 URL。
 *
 * 「列」下拉的状态原先只活在组件 state 里 —— 操作日志 12 列，隐掉一半，
 * 刷新或换 tab 回来全都冒出来了，等于每次都要重新点一遍。
 * 视图状态进 URL 是硬纪律 2，这一项之前漏了。
 *
 * URL 里存的是**被隐藏**的列 id（`hide=browser,os`）而不是全部可见列：
 * 默认全显示，所以隐藏集通常是空的，URL 干净；将来加列也不会让老链接错位。
 *
 * `defaultHidden`：默认收起的列（在线用户页的 UUID）。和默认一致时不写 URL；
 * 全部勾出来时写 `hide=-`（见 `HIDE_NONE`）。
 */
export function useUrlColumnVisibility(
  hide: string | undefined,
  onHideChange: (next: string | undefined) => void,
  defaultHidden?: readonly string[]
): [ColumnVisibilityState, OnChangeFn<ColumnVisibilityState>] {
  // 调用方常写成字面量数组，按内容记忆，别让每次渲染都换一个 state 对象
  const defaultsKey = (defaultHidden ?? []).join(',')
  const state = React.useMemo<ColumnVisibilityState>(
    () => parseHidden(hide, defaultsKey ? defaultsKey.split(',') : []),
    [hide, defaultsKey]
  )

  const setState = React.useCallback<OnChangeFn<ColumnVisibilityState>>(
    (updater) => {
      const next = typeof updater === 'function' ? updater(state) : updater
      onHideChange(serializeHidden(next, defaultsKey ? defaultsKey.split(',') : []))
    },
    [state, onHideChange, defaultsKey]
  )

  return [state, setState]
}
