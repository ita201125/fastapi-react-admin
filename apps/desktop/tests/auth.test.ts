import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import path from "node:path"
import { test } from "node:test"
import vm from "node:vm"
import ts from "typescript"

/**
 * #496 第 3 条：登录 / 二次验证遇到不是 JSON 的响应（网关 502 的 HTML、地址填成了别的站），
 * 要报「请求失败（HTTP 502）」，不能把 JSON 解析错原样递给登录页。
 * 主进程模块现场转成 CommonJS 在 vm 里跑，electron / fs / fetch 全是桩（写法同 window.test.ts）。
 */
function loadAuth(respond: () => Response, storedToken?: string) {
  const filename = path.resolve(import.meta.dirname, "../src/main/auth.ts")
  const js = ts.transpileModule(readFileSync(filename, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const imports: Record<string, unknown> = {
    electron: {
      app: { getPath: () => "/nonexistent" },
      safeStorage: { isEncryptionAvailable: () => false },
    },
    "node:fs": {
      mkdirSync() {},
      writeFileSync() {},
      readFileSync() {
        if (storedToken === undefined) throw new Error("no file")
        return Buffer.from(`PLAINTEXT:${storedToken}`, "utf8")
      },
      rmSync() {},
    },
    "node:path": path,
    "./config": { readConfig: () => ({ serverUrl: "https://api.example.com" }) },
  }
  const exports: Record<string, (input: unknown) => Promise<unknown>> = {}
  vm.runInNewContext(js, {
    exports,
    Buffer,
    AbortSignal,
    fetch: async () => respond(),
    require: (name: string) => {
      assert.ok(name in imports, name)
      return imports[name]
    },
  })
  return { auth: exports }
}

const html502 = () =>
  new Response("<html><body>502 Bad Gateway</body></html>", {
    status: 502,
    headers: { "content-type": "text/html" },
  })

for (const [name, input] of [
  ["login", { username: "admin", password: "x" }],
  ["loginByPhone", { phone: "13800000000", code: "123456" }],
  ["mfaVerify", { mfaToken: "t", otp: "123456" }],
  ["mfaEnroll", { mfaToken: "t", otp: "123456" }],
] as const) {
  test(`${name}: an HTML 502 response reports the HTTP status, not a JSON parse error`, async () => {
    const { auth } = loadAuth(html502)
    await assert.rejects(auth[name](input), (err: Error) => {
      assert.equal(err.message, "请求失败（HTTP 502）")
      return true
    })
  })
}

test("refresh: an HTML 502 response is a non-terminal failure that names the HTTP status", async () => {
  const { auth } = loadAuth(html502, "stored-refresh-token")
  const result = (await auth.refresh(undefined)) as { ok: boolean; terminal: boolean; message: string }
  assert.equal(result.ok, false)
  assert.equal(result.terminal, false)
  assert.equal(result.message, "请求失败（HTTP 502）")
})

test("a JSON error envelope still surfaces the server's own message", async () => {
  const { auth } = loadAuth(
    () =>
      new Response(JSON.stringify({ code: 400, msg: "用户名或密码有误", data: null }), {
        status: 400,
        headers: { "content-type": "application/json" },
      })
  )
  await assert.rejects(auth.login({ username: "admin", password: "bad" }), /用户名或密码有误/)
})
