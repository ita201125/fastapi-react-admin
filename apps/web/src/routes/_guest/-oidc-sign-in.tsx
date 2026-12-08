import * as React from "react"
import { useTranslation } from "react-i18next"
import { useQuery } from "@tanstack/react-query"
import { IconBuildingSkyscraper, IconLoader2 } from "@tabler/icons-react"
import { ApiError } from "@admin/platform/api-client/errors"
import { oidcEnabledQuery, oidcSupported, startOidcLogin } from "@admin/platform/auth/oidc"
import { Alert } from "@admin/ui/components/alert"
import { Button } from "@admin/ui/components/button"

/** 登录页上要不要画「企业账号登录」：查询还在路上先不画（免得闪一下）；服务端明确说没配才不画 */
export function useOidcVisible(): boolean {
  const enabled = useQuery(oidcEnabledQuery)
  return oidcSupported() && !enabled.isPending && enabled.data?.enabled !== false
}

/**
 * 登录页的「企业账号登录」（#528）。在通行密钥上面，共用同一条「或者」分隔线（`PasskeySignIn` 收 `bare`）。
 * 按钮文字用服务端配的名字（`OAUTH2_OIDC_DISPLAY_NAME`），没配叫「企业账号」。
 */
export function OidcSignIn() {
  const { t } = useTranslation()
  const enabled = useQuery(oidcEnabledQuery)
  const visible = useOidcVisible()
  const [pending, setPending] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)

  if (!visible) return null
  const name = enabled.data?.display_name || t("企业账号")

  async function signIn() {
    setError(null)
    setPending(true)
    try {
      await startOidcLogin()
      // 成功就整页跳走了；按钮保持转圈，别让人再点一次
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("企业账号登录失败，请稍后重试"))
      setPending(false)
    }
  }

  return (
    <div className="mt-6 flex flex-col gap-3" data-testid="oidc-signin">
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        <span className="h-px flex-1 bg-border" />
        {t("或者")}
        <span className="h-px flex-1 bg-border" />
      </div>
      <Button
        type="button"
        variant="outline"
        size="lg"
        className="h-11 w-full text-base"
        disabled={pending}
        onClick={() => void signIn()}
        data-testid="oidc-signin-button"
      >
        {pending ? <IconLoader2 className="size-4 animate-spin" /> : <IconBuildingSkyscraper />}
        {t("用{{name}}登录", { name })}
      </Button>
      {error && (
        <Alert tone="danger" data-testid="oidc-signin-error">
          {error}
        </Alert>
      )}
    </div>
  )
}
