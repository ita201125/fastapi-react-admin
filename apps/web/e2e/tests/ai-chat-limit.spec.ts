import type { Page } from "@playwright/test"

import { expect, loginPageAs, test } from "../fixtures/base"

/**
 * 对话按人限流（`AI_CHAT_RATE_PER_MINUTE`）：超了后端在开始流之前回 429。
 * 前端要说「发得太快了」，不能说「请求失败（HTTP 429）」—— 后者读起来像系统坏了。
 *
 * E2E 没有模型：对话接口用 `page.route` 固定回 429，验的是提示文案。
 *
 * 🔴 429 要**当场**回，和真后端一样（#499）。这里原来故意慢 1.5 秒，注释写「瞬间返回的话新会话的历史后到、把气泡盖掉」——
 * 那不是假接口造出来的时序，是产品 bug：真后端的限流就是瞬间回的，新会话的第一句被拒时提示一闪就没。
 * 慢下来让用例绕开了它要守的那条路径。
 */
async function limitStream(page: Page) {
  await page.route("**/api/v1/ai/chat/stream", (route) =>
    // 跨源时 JS 只读得到暴露了的头：后端在 `CORS_EXPOSE_HEADERS` 里列了它（pytest 守着），假接口照样带上
    route.fulfill({
      status: 429,
      headers: { "Retry-After": "42", "Access-Control-Expose-Headers": "Retry-After" },
      body: "{}",
    })
  )
}

async function sendFirst(page: Page) {
  await loginPageAs(page, "admin", "123456")
  await page.goto("/ai/chat")
  const box = page.getByPlaceholder("问点什么…")
  await box.fill("你好")
  await box.press("Enter")
}

test("对话发得太快：说清楚要等多久，不说「请求失败」", async ({ page }) => {
  await limitStream(page)
  await sendFirst(page)
  await expect(page.getByText("发得太快了，请 42 秒后再发")).toBeVisible()
  // 会话 ID 回流到地址栏之后还在（被拒的那一轮没落库，历史回来是空的，也不能把它盖掉）
  await expect(page).toHaveURL(/[?&]c=\d+/)
  await expect(page.getByText("发得太快了，请 42 秒后再发")).toBeVisible()
  await expect(page.getByTestId("ai-user-bubble")).toHaveText("你好")
  await expect(page.getByText("请求失败（HTTP 429）")).toHaveCount(0)
})

/**
 * 🔴 会话 ID 的「最短十进制写法就是它自己」时（#499），地址栏里的 `c` 曾被路由解析成 number：
 * 和本地记的字符串 ID 对不上，气泡和提示被清掉、左栏也不高亮。原来全凭建出来的 ID 碰运气（约 1/15 红），
 * 这里把 ID 钉成那样一个值。会话本身是假的，所以历史 / 改名也用 `page.route` 接住
 */
test("会话 ID 恰好是「整」的那种：地址栏读回来还是同一个会话", async ({ page }) => {
  const id = "2239776241832038400"
  const now = new Date().toISOString()
  const conversation = { id, title: "新对话", provider_id: null, created_time: now, updated_time: null }
  const ok = (data: unknown) => ({ json: { code: 200, msg: "请求成功", data } })
  await limitStream(page)
  await page.route("**/api/v1/ai/conversations", (route) =>
    route.request().method() === "POST" ? route.fulfill(ok(conversation)) : route.fallback()
  )
  await page.route(`**/api/v1/ai/conversations/${id}/messages`, (route) => route.fulfill(ok([])))
  await page.route(`**/api/v1/ai/conversations/${id}`, (route) => route.fulfill(ok(null)))
  await page.route("**/api/v1/ai/conversations?*", (route) =>
    route.fulfill(ok({ items: [{ ...conversation, title: "你好" }], total: 1, page: 1, size: 50, total_pages: 1 }))
  )
  await sendFirst(page)
  await expect(page).toHaveURL(new RegExp(`[?&]c=${id}`))
  await expect(page.getByText("发得太快了，请 42 秒后再发")).toBeVisible()
  // 左栏高亮靠 `c.id === activeId`：c 读成 number 时这一行不是选中态
  await expect(page.locator('[data-testid="ai-conversation-row"][data-active="true"]')).toHaveText(/你好/)
})
