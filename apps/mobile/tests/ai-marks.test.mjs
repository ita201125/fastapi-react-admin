import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { test } from 'node:test'
import vm from 'node:vm'
import ts from 'typescript'

/**
 * #496 第 1 条：网页端 AI 帮填的草稿在手机上恢复，「还没核对」的标记（`ai_filled`）不能被抹掉、也不能直接提交。
 * 纯逻辑在 `src/lib/ai-marks.ts`；`saveDraft` 那一步要真的把标记带进请求体（`src/lib/workflow.ts`，api 是桩）。
 * 写法同 `server-switch.test.mjs`：TS 现场转成 CommonJS、在 vm 里跑，`require` 换成桩。
 */
function load(relative, imports = {}) {
  const filename = path.resolve(import.meta.dirname, relative)
  const js = ts.transpileModule(readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const exports = {}
  vm.runInNewContext(js, {
    exports,
    require: (name) => {
      assert.ok(name in imports, `没给桩：${name}`)
      return imports[name]
    },
  })
  return exports
}

const { restoreMarks, keepUntouchedMarks, pendingMarks } = load('../src/lib/ai-marks.ts')
// vm 里造出来的数组和本 realm 的原型不同，deepStrictEqual 会因此判不等 —— 比之前拷一份
const plain = (v) => JSON.parse(JSON.stringify(v))

test('恢复草稿：标记原样留下，只去掉草稿里已经没有的字段', () => {
  const initial = { f_reason: '见客户', f_amount: '1280.00' }
  assert.deepEqual(plain(restoreMarks(['f_reason', 'f_amount', 'f_gone'], initial)), ['f_reason', 'f_amount'])
  assert.deepEqual(plain(restoreMarks(undefined, initial)), [])
  assert.deepEqual(plain(restoreMarks(['f_reason'], undefined)), [])
})

test('人改了 AI 填的字段就算核对过，没动的标记留着', () => {
  const prev = { f_reason: '见客户', f_amount: '1280.00', f_dates: ['2026-12-07', '2026-12-09'] }
  // 改了事由：事由的标记去掉，金额和日期的留着
  const next = { ...prev, f_reason: '见客户并签约' }
  assert.deepEqual(plain(keepUntouchedMarks(['f_reason', 'f_amount', 'f_dates'], prev, next)), ['f_amount', 'f_dates'])
  // 改了别的字段（没有标记的），标记一个都不动
  const other = { ...prev, f_note: '备注' }
  assert.deepEqual(plain(keepUntouchedMarks(['f_reason', 'f_amount'], prev, other)), ['f_reason', 'f_amount'])
  // 数组值按内容比，不按引用：附件 / 日期区间重新生成了数组但内容一样，不算改过
  const sameDates = { ...prev, f_dates: ['2026-12-07', '2026-12-09'] }
  assert.deepEqual(plain(keepUntouchedMarks(['f_dates'], prev, sameDates)), ['f_dates'])
})

test('拦提交只看显示着的字段：按条件隐藏的不拦（画不出来，拦着就永远交不了）', () => {
  assert.deepEqual(plain(pendingMarks(['f_reason', 'f_hidden'], new Set(['f_hidden']))), ['f_reason'])
  assert.deepEqual(plain(pendingMarks([], new Set())), [])
})

test('存草稿：读到的标记原样写回服务端，不再写死空数组', async () => {
  const calls = []
  const { saveDraft } = load('../src/lib/workflow.ts', {
    '@tanstack/react-query': {},
    '@admin/api': { ApiError: class ApiError extends Error {} },
    '@/lib/api': {
      api: {
        PUT: async (url, init) => {
          calls.push({ url, init })
          return null
        },
      },
    },
    '@/lib/query': { retry: () => false },
  })
  await saveDraft('trip', { f_reason: '见客户', f_amount: '1280.00' }, ['f_amount'])
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, '/api/v1/sys/workflow/drafts/{code}')
  assert.deepEqual(plain(calls[0].init), {
    params: { path: { code: 'trip' } },
    body: { form: { f_reason: '见客户', f_amount: '1280.00' }, ai_filled: ['f_amount'] },
  })
})
