import { queryOptions } from '@tanstack/react-query'

import { api } from '../api-client/client'
import { tryDesktop } from '../desktop'

/**
 * 企业账号登录（通用 OIDC，#528）：对接客户自己的 IdP。后端在 `plugin/oauth2`（`oidc.py`）。
 *
 * - 服务端**明确**说没配（`enabled: false`）才不显示；查询失败照样显示按钮，点了走到真实报错（硬纪律 9）
 * - 🔴 **桌面端不显示**：回调最后落到 `OAUTH2_FRONTEND_LOGIN_REDIRECT_URI`（网页地址），
 *   桌面端的窗口跳过去就离开了 `app://local`，回不到应用里 —— 按代码推出，没实测
 */
export type OidcEnabled = { enabled: boolean; display_name: string }

export const oidcEnabledQuery = queryOptions({
  queryKey: ['auth', 'oidc', 'enabled'] as const,
  queryFn: () => api.GET<OidcEnabled>('/api/v1/oauth2/oidc/enabled'),
  staleTime: 5 * 60_000,
})

export function oidcSupported(): boolean {
  return typeof window !== 'undefined' && !tryDesktop()
}

/**
 * 取登录链接并跳过去。链接指向后端的 `/oauth2/oidc/authorize`，那一跳下发 state cookie 再 302 到 IdP（#227）——
 * 所以必须是**顶层跳转**，不能改成 fetch
 */
export async function startOidcLogin(): Promise<void> {
  const url = await api.GET<string>('/api/v1/oauth2/oidc')
  window.location.assign(url)
}
