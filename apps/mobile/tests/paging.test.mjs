import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { test } from 'node:test'
import vm from 'node:vm'
import { InfiniteQueryObserver, QueryClient } from '@tanstack/react-query'
import ts from 'typescript'

/**
 * #496 第 5 条：通知列表原来 `page: 1, size: 50` 一次拉完，超过 50 条的永远看不到。
 * 改成 `useInfiniteQuery` 之后，翻页判据和乐观更新的纯逻辑在 `src/lib/paging.ts`。
 * 用真的 query-core（`InfiniteQueryObserver`）按通知屏的配置翻到底，确认第 51 条之后的都拿得到。
 */
function load(relative) {
  const filename = path.resolve(import.meta.dirname, relative)
  const js = ts.transpileModule(readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const exports = {}
  vm.runInNewContext(js, { exports, require: () => ({}) })
  return exports
}

const { nextPageParam, mapPagedItems } = load('../src/lib/paging.ts')

test('下一页按 total_pages 判，最后一页刚好装满时不多要一页空的', () => {
  assert.equal(nextPageParam({ page: 1, total_pages: 3 }), 2)
  assert.equal(nextPageParam({ page: 3, total_pages: 3 }), undefined)
  assert.equal(nextPageParam({ page: 1, total_pages: 0 }), undefined)
})

/** 假的 `/sys/notifications`：共 `total` 条，按 FBA `PageData` 的形状分页 */
function fakeServer(total) {
  const requested = []
  return {
    requested,
    fetchPage: async (page, size) => {
      requested.push(page)
      const all = Array.from({ length: total }, (_, i) => ({ id: String(1000 + i), read_time: null }))
      return {
        items: all.slice((page - 1) * size, page * size),
        page,
        size,
        total,
        total_pages: Math.ceil(total / size),
      }
    },
  }
}

test('翻到底：120 条通知全拿得到（原来只有前 50 条），到底之后不再请求', async () => {
  const server = fakeServer(120)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const observer = new InfiniteQueryObserver(qc, {
    queryKey: ['notifications', 'list', 'all'],
    initialPageParam: 1,
    queryFn: ({ pageParam }) => server.fetchPage(pageParam, 20),
    getNextPageParam: nextPageParam,
  })
  const unsubscribe = observer.subscribe(() => {})
  await observer.refetch()
  while (observer.getCurrentResult().hasNextPage) await observer.fetchNextPage()
  const r = observer.getCurrentResult()
  const ids = r.data.pages.flatMap((p) => p.items).map((n) => n.id)
  assert.equal(ids.length, 120)
  assert.equal(new Set(ids).size, 120)
  assert.equal(ids.at(-1), '1119')
  assert.deepEqual(server.requested, [1, 2, 3, 4, 5, 6])
  unsubscribe()
})

test('乐观标已读：只改那一条所在的页，其余页引用不变；没命中就原样返回', () => {
  const data = {
    pageParams: [1, 2],
    pages: [
      { page: 1, total_pages: 2, items: [{ id: 'a', read_time: null }] },
      { page: 2, total_pages: 2, items: [{ id: 'b', read_time: null }] },
    ],
  }
  const mark = (id) => (x) => (x.id === id ? { ...x, read_time: 'now' } : x)
  const next = mapPagedItems(data, mark('b'))
  assert.notEqual(next, data)
  assert.equal(next.pages[0], data.pages[0])
  assert.equal(next.pages[1].items[0].read_time, 'now')
  assert.deepEqual(next.pageParams, [1, 2])
  assert.equal(data.pages[1].items[0].read_time, null)
  assert.equal(mapPagedItems(data, mark('zzz')), data)
  assert.equal(mapPagedItems(undefined, mark('a')), undefined)
})
