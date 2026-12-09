import { createFileRoute, redirect } from "@tanstack/react-router"

/** 旧地址（#522 之前的菜单路径），书签 / 旧标签页还会打开它。2.0 删 */
export const Route = createFileRoute("/_auth/ai/tool-log")({
  beforeLoad: () => {
    throw redirect({ to: "/mcp/tool-log", replace: true })
  },
  component: () => null,
})
