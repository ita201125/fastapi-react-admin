/**
 * 分页列表的纯逻辑（`useInfiniteQuery` 那两处）。不 import 任何东西 —— `tests/paging.test.mjs` 直接在 Node 里跑。
 */

/** FBA `PageData` 里翻页要用的那两个字段 */
export type PageCursor = { page: number; total_pages: number }

/**
 * 下一页的页码；到底了返回 `undefined`（`useInfiniteQuery` 据此把 `hasNextPage` 置假）。
 *
 * 🔴 用 `page < total_pages`，**不要用 `items.length < size`** —— 后者在「最后一页刚好装满」时会多请求一次空页。
 */
export function nextPageParam(last: PageCursor): number | undefined {
  return last.page < last.total_pages ? last.page + 1 : undefined
}

/**
 * 在 `useInfiniteQuery` 的缓存里逐条改（乐观更新用）。保持 `{ pages, pageParams }` 的形状，
 * 只换掉被 `fn` 改了的那几页，没改的页原样复用（引用不变，FlatList 不重画）。
 */
export function mapPagedItems<T, P extends { items: T[] }, D extends { pages: P[] }>(
  data: D | undefined,
  fn: (item: T) => T,
): D | undefined {
  if (!data) return data
  let changed = false
  const pages = data.pages.map((p) => {
    let pageChanged = false
    const items = p.items.map((x) => {
      const y = fn(x)
      if (y !== x) pageChanged = true
      return y
    })
    if (!pageChanged) return p
    changed = true
    return { ...p, items }
  })
  return changed ? { ...data, pages } : data
}
