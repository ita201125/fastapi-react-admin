# OAuth2

OAuth 2.0 第三方登录插件，支持 GitHub、Google 等社交平台登录，以及对接客户自己的 IdP（通用 OIDC）

- 支持 GitHub、Google 第三方登录
- 支持企业账号登录：任何标准 OIDC 身份系统（Entra ID / Okta / ADFS / Keycloak / 自建的…），本系统只做登录方
- 支持第三方账号绑定与解绑
- 支持登录回跳和绑定回跳配置

## 插件类型

- 应用级插件

## 配置说明

在 `backend/.env` 中添加以下内容：

```env
# [ Plugin ] oauth2
OAUTH2_GITHUB_CLIENT_ID='test'
OAUTH2_GITHUB_CLIENT_SECRET='test'
OAUTH2_GOOGLE_CLIENT_ID='test'
OAUTH2_GOOGLE_CLIENT_SECRET='test'
```

插件目录下 `plugin.toml` 的 `[settings]` 中包含以下内容：

```toml
[settings]
OAUTH2_FRONTEND_BINDING_REDIRECT_URI = 'http://localhost:8888/profile'
OAUTH2_FRONTEND_LOGIN_REDIRECT_URI = 'http://localhost:8888/oauth2/callback'
OAUTH2_GITHUB_REDIRECT_URI = 'http://127.0.0.1:8000/api/v1/oauth2/github/callback'
OAUTH2_GOOGLE_REDIRECT_URI = 'http://127.0.0.1:8000/api/v1/oauth2/google/callback'
OAUTH2_STATE_EXPIRE_SECONDS = 180
OAUTH2_STATE_REDIS_PREFIX = 'fba:oauth2:state'
```

在 `backend/core/conf.py` 中添加以下内容：

```python
##################################################
# [ Plugin ] oauth2
##################################################
# .env
OAUTH2_GITHUB_CLIENT_ID: str
OAUTH2_GITHUB_CLIENT_SECRET: str
OAUTH2_GOOGLE_CLIENT_ID: str
OAUTH2_GOOGLE_CLIENT_SECRET: str

# 基础配置（in plugin.toml）
OAUTH2_STATE_REDIS_PREFIX: str
OAUTH2_STATE_EXPIRE_SECONDS: int
OAUTH2_GITHUB_REDIRECT_URI: str
OAUTH2_GOOGLE_REDIRECT_URI: str
OAUTH2_FRONTEND_LOGIN_REDIRECT_URI: str
OAUTH2_FRONTEND_BINDING_REDIRECT_URI: str
```

## 第三方账号第一次登录：默认不自动建号（#226）

陌生的第三方账号（库里没有绑定、邮箱也对不上任何用户）**默认被拒绝**，提示「先用账号密码登录，再到个人中心绑定」。
1.0.x 及之前是无条件自动建号，并挂上「第一个启用的角色」（没有排序，挂到哪个取决于数据库行序）——
任何人用自己的 GitHub / Google 账号走一遍就成了系统用户。

确实要开放自助注册的部署，在 `backend/.env` 里显式打开，并指定新用户挂的角色编码：

```env
OAUTH2_AUTO_REGISTER=true
OAUTH2_AUTO_REGISTER_ROLE='STAFF'   # sys_role.code；找不到 / 已停用就拒绝登录，不会退回别的角色
```

## 企业账号登录（通用 OIDC，#528）

客户已经有自己的身份系统时，员工用公司账号直接登录本系统。本系统是 OIDC 的**登录方（RP）**，不搭、不运营 IdP。
**`OAUTH2_OIDC_ISSUER` 没配 = 关闭**（登录页不出按钮）。

请对方 IdP 的管理员登记一个客户端：

| 对方要的 | 填什么 |
|---|---|
| 协议 / 授权方式 | OIDC · 授权码（`authorization_code`），要刷新可以加 `refresh_token`（本系统不用） |
| 回调地址（redirect_uri） | `OAUTH2_OIDC_REDIRECT_URI`，默认 `http://127.0.0.1:8088/api/v1/oauth2/oidc/callback`，生产换成后端的公网地址，**和登记的一字不差** |
| scope | 至少 `openid`；昵称 / 邮箱多半要再加对方的 scope（标准是 `profile email`） |

拿到 client_id / secret 后写进 `backend/.env`：

```env
OAUTH2_OIDC_ISSUER='https://idp.example.com'      # 对方发现文档里的 issuer，一字不差（末尾的 / 也算）
OAUTH2_OIDC_CLIENT_ID='...'
OAUTH2_OIDC_CLIENT_SECRET='...'
OAUTH2_OIDC_SCOPES='["openid","profile","email"]'  # 按对方支持的写，请求了不认识的会 invalid_scope
OAUTH2_OIDC_DISPLAY_NAME='公司账号'                 # 登录页按钮上的名字，空 = 「企业账号」
# 可选：自动建号时用户名 / 昵称取哪个 claim（默认 preferred_username / name）
# OAUTH2_OIDC_USERNAME_CLAIM='preferred_username'
# OAUTH2_OIDC_NICKNAME_CLAIM='name'
# 对方不让调用户信息接口时关掉，只用 id_token 里的
# OAUTH2_OIDC_FETCH_USERINFO=false
```

端点、令牌端点的认证方式、支不支持 PKCE 都从对方的发现文档（`{issuer}/.well-known/openid-configuration`）读，不用配。

**怎么认人**：按「issuer + 对方的用户 ID（`sub`）」认。第一次登录对不上本地用户时同 GitHub / Google：
邮箱对方明确说验证过（`email_verified: true`）且和某个用户相同就关联到他，否则按 `OAUTH2_AUTO_REGISTER`（默认拒绝）。
更稳的做法是让用户先用账号密码登录，到个人中心「第三方账号」里绑定企业账号。**角色不从 IdP 来**，照旧由管理员分配。

**已知的限制**：
- 只支持配一个 IdP
- 登出只登出本系统，不通知 IdP（对方那边还是登录状态，下次点按钮直接进来）
- 对方停用了一个账号，本系统要等这个人下次用企业账号登录时才知道；已经登录着的会话照常到期
- 桌面端不显示这个按钮

**只认自定义 scope、不支持 PKCE 的 IdP**：`OAUTH2_OIDC_SCOPES` 按对方支持的写（比如 `["openid","userinfo"]`），PKCE 不用配 —— 对方发现文档里没声明 S256 就不发。

## 使用方式

1. 安装并启用插件后，在 GitHub、Google 开放平台分别创建 OAuth 应用
2. 将平台分配的 Client ID、Client Secret 配置到项目环境变量中
3. 确保平台回调地址与 `OAUTH2_GITHUB_REDIRECT_URI`、`OAUTH2_GOOGLE_REDIRECT_URI` 保持一致
4. 配置前端登录回跳地址与绑定回跳地址
5. 重启后端服务后，使用第三方登录、绑定和解绑能力

## 卸载说明

- 卸载插件后，建议同步移除相关环境变量、插件基础配置和 `backend/core/conf.py` 中的插件配置
- 如前端登录页或个人中心已集成第三方登录、绑定等能力，请同步清理对应集成

## 联系方式

- 原作者：`wu-clan`（上游 FBA 插件，本仓库沿用）
- 反馈方式：提交 Issue 或 PR
