import assert from "node:assert/strict"
import { test } from "node:test"

// 直接 import 前端的 .ts（Node 22 的类型剥离）：apps/web 没有单测运行器，为一个纯函数文件不值得给它加一套
import { parseSearch as rawParse, stringifySearch } from "../../apps/web/src/lib/search-params.ts"

// 展开成普通对象再比：只比内容，不比原型（TanStack 的 decode 出来的是 `Object.create(null)`）
const parseSearch = (s) => ({ ...rawParse(s) })

// 路由的 search 解析（硬纪律 6 · #499）。这几个 ID 不是编的：前两个是 AI 对话限流 E2E 红的那几轮建出来的会话 ID，
// 第三个是同一批里绿的那轮；第四个是 search-params.ts 头注释里那条原始事故的角色 ID
const ROUND = ["2239776241832038400", "2239771607755264000"]
const UNROUND = ["2239777129992687616", "2202097973238829056"]

test("雪花 ID 一律解析成字符串，包括「最短十进制写法就是它自己」的那一批", () => {
  for (const id of [...ROUND, ...UNROUND]) {
    assert.deepEqual(parseSearch(`?c=${id}`), { c: id }, id)
  }
})

test("前提：那一批真的会被 TanStack 的 qss 先转成 number（这条不成立，上一条就证明不了什么）", () => {
  // 照抄 router-core/src/qss.ts 的 toValue；它要是改了，这条红，提醒回头看 parseSearch 那段注释还对不对
  const toValue = (s) => (+s * 0 === 0 && +s + "" === s ? +s : s)
  for (const id of ROUND) assert.equal(typeof toValue(id), "number", id)
  for (const id of UNROUND) assert.equal(typeof toValue(id), "string", id)
})

test("其余的值照旧：安全整数、布尔、null、普通文本、空串", () => {
  assert.deepEqual(parseSearch("?page=2&hide=true&x=null&q=admin&e="), {
    page: 2,
    hide: true,
    x: null,
    q: "admin",
    e: "",
  })
})

test("同一个键出现多次收成数组；原型上的名字不算「已经有了」", () => {
  assert.deepEqual(parseSearch("?a=1&a=2&a=x"), { a: [1, 2, "x"] })
  assert.deepEqual(parseSearch("?toString=1"), { toString: 1 })
})

test("`?__proto__=…` 只是一个普通的键，改不了原型（PR #504 评审）", () => {
  // 普通对象上 `out["__proto__"] = {c: …}` 是换原型：`search.c` 读得出来，zod 的 `c: z.string()` 照样过
  const raw = rawParse(`?__proto__=${encodeURIComponent(JSON.stringify({ c: ROUND[0] }))}`)
  assert.equal(Object.getPrototypeOf(raw), null)
  assert.equal(raw.c, undefined, "原型被换掉了：c 从原型上读得出来")
  assert.deepEqual(Object.keys(raw), ["__proto__"])
  assert.deepEqual(raw["__proto__"], { c: ROUND[0] })
})

test("写出去的读得回来：ID 裸写，会被读成别的类型的字符串加引号", () => {
  for (const search of [{ c: ROUND[0] }, { c: UNROUND[0] }, { s: "123" }, { s: "true" }, { page: 3, q: "a b" }]) {
    assert.deepEqual(parseSearch(stringifySearch(search)), search)
  }
  assert.equal(stringifySearch({ c: ROUND[0] }), `?c=${ROUND[0]}`)
})
