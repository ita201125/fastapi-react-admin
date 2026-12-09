import { createFileRoute, redirect } from "@tanstack/react-router"
import { z } from "zod"

/**
 * 旧的确认链接（#522 之前 `MCP_WEB_BASE_URL/ai/confirm?token=…`）：已经发到外部系统、聊天记录里的还会被点开，
 * 原样带着令牌转到 `/mcp/confirm`。2.0 删
 */
export const Route = createFileRoute("/_auth/ai/confirm")({
  validateSearch: z.object({ token: z.string().optional() }),
  beforeLoad: ({ search }) => {
    throw redirect({ to: "/mcp/confirm", search: { token: search.token }, replace: true })
  },
  component: () => null,
})
