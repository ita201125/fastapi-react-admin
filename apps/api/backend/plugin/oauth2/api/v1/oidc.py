"""通用 OIDC 登录（#528）的四个接口：开没开 · 授权链接 · authorize（下发 state cookie）· 回调

和 `github.py` 同形状，区别只在回调：换 token 之后多一步校验 id_token（`oidc.verify_id_token`），
用户信息从 id_token + 用户信息接口拼。PKCE 的 verifier 按 state 存在 Redis，回调时取出来
（`fastapi_oauth20` 的回调依赖从 **query** 里读 verifier，那等于把它交给浏览器，不用它）。
"""

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from fastapi_oauth20.errors import OAuth20RequestError
from pydantic import BaseModel
from pyrate_limiter import Duration, Rate
from starlette.responses import RedirectResponse

from backend.app.admin.schema.mfa import MfaChallenge
from backend.common.exception import errors
from backend.common.i18n import t
from backend.common.log import log
from backend.common.response.response_schema import ResponseSchemaModel, response_base
from backend.core.conf import settings
from backend.database.db import CurrentSessionTransaction
from backend.plugin.oauth2 import oidc
from backend.plugin.oauth2.enums import UserSocialType
from backend.plugin.oauth2.service.oauth2_service import oauth2_service
from backend.plugin.oauth2.state_binding import (
    authorize_redirect,
    authorize_url,
    callback_failed,
    clear_state_cookie,
    login_redirect_url,
    profile_security_url,
    require_state_cookie,
)
from backend.utils.limiter import RateLimiter

router = APIRouter()


class OidcEnabled(BaseModel):
    enabled: bool
    display_name: str


def _require_enabled() -> None:
    if not oidc.enabled():
        raise errors.NotFoundError(msg=t('error.oauth2.oidc_disabled'))


@router.get('/enabled', summary='登录页问：配没配企业账号登录')
async def oidc_enabled() -> ResponseSchemaModel[OidcEnabled]:
    return response_base.success(data=OidcEnabled(enabled=oidc.enabled(), display_name=oidc.display_name()))


@router.get('', summary='获取企业账号（OIDC）登录链接', dependencies=[Depends(_require_enabled)])
async def get_oidc_url() -> ResponseSchemaModel[str]:
    return response_base.success(data=authorize_url(settings.OAUTH2_OIDC_REDIRECT_URI))


@router.get('/authorize', summary='跳转到 IdP（下发 state cookie）', dependencies=[Depends(_require_enabled)])
async def oidc_authorize(request: Request, ticket: str | None = None) -> RedirectResponse:
    return await authorize_redirect(
        request, await oidc.client(), settings.OAUTH2_OIDC_REDIRECT_URI, ticket, extra_params=oidc.authorize_params
    )


@router.get(
    '/callback',
    summary='企业账号（OIDC）授权回调',
    # require_state_cookie 必须排在前面：先比对 cookie，对不上就不去 IdP 换 token（#227）
    dependencies=[
        Depends(_require_enabled),
        Depends(require_state_cookie),
        Depends(RateLimiter(Rate(5, Duration.MINUTE))),
    ],
)
async def oidc_callback(  # ruff:ignore[missing-return-type-undocumented-public-function]
    db: CurrentSessionTransaction,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    state: str,
    code: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
):
    try:
        if error or not code:
            # 用户在 IdP 那边点了取消 / IdP 拒绝了（`access_denied`、`invalid_scope`…）：带着原因回登录页
            log.warning(f'OIDC 授权被 IdP 拒绝：{error} {error_description or ""}')
            raise errors.AuthorizationError(msg=t('error.oauth2.oidc_failed'))
        client = await oidc.client()
        try:
            token = await client.get_access_token(
                code=code,
                redirect_uri=settings.OAUTH2_OIDC_REDIRECT_URI,
                code_verifier=await oidc.take_code_verifier(state),
            )
        except OAuth20RequestError as e:
            raise oidc.fail(f'换 token 失败：{e.msg}') from e
        id_token = token.get('id_token')
        if not isinstance(id_token, str):
            raise oidc.fail('令牌端点没有返回 id_token（scope 里有 openid 吗）')
        claims = await oidc.verify_id_token(id_token, state=state)
        info = await oidc.fetch_userinfo(token.get('access_token') or '', claims['sub'])
        user, email_verified = oidc.to_user(claims, info)
        data = await oauth2_service.login_or_binding(
            db=db,
            request=request,
            response=response,
            background_tasks=background_tasks,
            user=user,
            social=UserSocialType.oidc,
            state=state,
            email_verified=email_verified,
        )
    except errors.BaseExceptionError as exc:
        return await callback_failed(request, db, exc)

    # 以下同 github.py：绑定 / 重新验证回个人中心；二次验证带令牌回登录页；登录把 refresh cookie 搬到重定向上
    if data is None:
        redirect = RedirectResponse(url=profile_security_url())
    elif isinstance(data, MfaChallenge):
        redirect = RedirectResponse(url=login_redirect_url(mfa=data.mfa_token, setup='1' if data.mfa_setup else '0'))
    else:
        redirect = RedirectResponse(url=settings.OAUTH2_FRONTEND_LOGIN_REDIRECT_URI)
        for cookie in response.headers.getlist('set-cookie'):
            redirect.headers.append('set-cookie', cookie)
    clear_state_cookie(redirect, request)
    return redirect
