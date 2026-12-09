# plugin/ai —— AI 助手（网页对话：可插拔 agent 引擎；#514 删除）

> 应用级插件（`[app] router = ["v1"]`），接口在 `/api/v1/ai/*`。设计与选型见 issue #104。
>
> 这份文件是 [`apps/api` 分册](../../../AGENTS.md) 的**子分册**，Claude Code 读到本目录下的
> 文件时才把它加载进上下文（惰性加载）。跨模块的硬纪律只在根 `CLAUDE.md` 里有一份；
> **新增结论请追加到离代码最近的那一份**。

## 三层可插拔，一层焊死

| 层 | 接缝 | 换它要改什么 |
|---|---|---|
| **引擎**（谁驱动对话） | `core/ports.py: AgentRuntimePort` | 一个适配器文件 + `AI_AGENT_ENGINE` 一个值 |
| **入口**（用户从哪进来） | `core/events.py` 的事件协议 | 加一个入口，不动引擎和工具 |
| **工具集**（AI 能做什么） | `core/registry.py: @ai_tool` | 加一个文件，下游项目不改插件源码 |

🔴 **`core/dispatcher.py`（#513 起在 `plugin/mcp`）是唯一不可插拔的那层**：权限码过滤 / 数据范围继承 /
二次确认 / 审计落库全在这里。引擎（进程内循环、将来的 Node sidecar…）对系统来说
都是**不受信任的建议者**，它只能提议调用某个工具。

🔴 **「不受信任」是结构，不是约定：引擎手上没有可执行体。** 端口 `run(tools=...)`
收的是 `ToolSchema`（name / description / parameters / mutating，纯数据），
不是带 `handler` 的 `ToolSpec`。原来收的是后者，pydantic-ai spike 实测过那个洞：
适配器里写一句 `Tool(spec.handler)`，框架直接执行，权限 / 确认 / 审计全跳过，
**不报任何错**。守卫 `tests/test_ai_engine_security.py::TestEnginesNeverHoldExecutables`
（端口类型 · schema 无可调用字段 · `engines/` 里不许出现 `.handler` / `.visible_tools` /
import `core.registry`），**做过变异检验**（三种绕过各打红一条）。
写新引擎时要执行工具，唯一的路是 `tool_dispatcher.dispatch(ToolCallRequest(...), ctx)`。

安全逻辑一旦下沉进引擎适配器，就会变成"每接一个引擎写一遍"——而那正是
[`common/security` 分册](../../common/security/AGENTS.md) 里反复出现的失败模式
（两套相似但独立的东西必然漂移），且漂移的表现是静默越权。

## 工具层、MCP 网关、写操作确认 → [`plugin/mcp` 分册](../mcp/AGENTS.md)

#513 拆出去了：dispatcher 的几道闸（权限码与 `rbac_verify` 同步 · 数据范围锚定 · 审计）· 确认令牌 · 写工具的预演规则 ·
MCP 网关与凭据 · 插件自带的工具都在那一份。这里只剩网页对话（引擎 · SSE · 模型密钥 · 落库），#514 整个删掉。

## 🔴 SSE：四个会静默坏的地方

- **不能用注入进来的 `CurrentSession`。** FastAPI 的 yield 依赖在 `StreamingResponse`
  开始发送**之前**就被收尾了，拿它在生成器里用会在流到一半时撞 "session is closed"——
  而前几帧已经正常发出去了，表现成"AI 说到一半突然断"。`chat_service` 自己开会话，
  代价是它绕过了依赖注入，所以**必须**登记进 `backend/conftest.py` 的
  `_PATCHED_SESSION_MODULES`（不登记就是跑测试往开发库写对话记录）
- **帧结尾必须是两个换行**（`data: {...}\n\n`）。少一个浏览器一直等下一行，整条流卡住不出字
- **工具调用的分片要按 `index` 累积**（`llm/client.py: accumulate_tool_calls`）。
  OpenAI 把一次调用拆成多个 delta 发，`id` 只在第一片里、`arguments` 是**被切碎的字符串**。
  每片当成一次独立调用的话，表现是"模型调用了 20 次工具、每次参数都是残缺 JSON"，
  而错误会被当成"模型参数填错了"，永远查不到流式解析这一层。守卫：
  `tests/test_ai_security.py::TestStreamParsing`
- **会话流锁的值是这条流自己的令牌，进行中续期，释放时比对了再删**（#395）。原来值恒为 `'1'`、300 秒过期、无条件 `DELETE`：
  慢模型过了 5 分钟，同一会话能进第二条流，第一条收尾时删掉第二条的锁。修前 `tests/test_ai_key_and_lock.py` 那条锁被删成 `None`。
  ⚠️ 续期要有总上限（`STREAM_LOCK_MAX_SECONDS`，不设则卡死的流让会话一直「回复中」）。准备阶段兜底要 `db.rollback()`：查询失败后 PG 事务已 aborted，
  接着落用户消息就 `InFailedSQLTransactionError` 冲出生成器（真 PG 实测；测试是假会话模拟）。密钥解不开时的断流见 [`llm` 子分册](llm/AGENTS.md)

## 🔴 内网网关的两条约束（来自 sop2ppt 的实测）

`llm/client.py` 里那两个参数不是可选项：

| 参数 | 不设的表现 |
|---|---|
| `verify=False`（供应商配置里的 `verify_ssl`） | 内网自签证书 Python 的 certifi 验不过，报 `SSLCertVerificationError`，**看起来像网关挂了** |
| `trust_env=False` | 企业代理到不了内网网关，请求被代理吞掉，表现是**超时**——而网关本身是好的 |

`base_url` **刻意不强制要求带 `/v1`**（不是所有网关都用这个版本段，硬卡会把合法配置拒掉）。
漏写的后果（404）由 `_explain_http_error` 在出错那一刻解释清楚。报错里不带上游响应体和地址（#317）见 [`llm` 子分册](llm/AGENTS.md)。

## 密钥

- `AESCipher`（`utils/encrypt.py`）加密落库，密钥取 `AI_ENCRYPT_SECRET_KEY`
- 🔴 **没配密钥就拒绝保存，不静默存明文**——"存了但没加密"在界面上和"存了且加密了"
  完全一样，等发现时密钥已经在库里躺了很久
- 🔴 **响应 schema 里既没有明文也没有密文**，只有掩码。密文一旦出现在响应里，
  它就和明文一样值钱了（密文 + 一次代码泄露 = 明文）。守卫：`TestSecretsNeverLeak`
- 它在 `plugin.toml` 里的默认值是 `""`，真值放 `.env`（`.env` 优先级高于 plugin.toml）。
  这样**不会因为没配就启动不了**，而 fail-closed 的检查仍然在

## 种子菜单刻意没有 `sys_role_menu` 授权行

超管本来就拿得到全部菜单（`menu_service.get_sidebar` 对 `is_superuser` 走
`get_sidebar(db, None)`），不需要授权行；而哪些非超管角色该有 AI 入口是**每套部署
自己的产品决定**——基础种子里的 `STAFF` 是"只看仪表盘和个人中心"的角色，
给它一个能枚举系统数据的对话入口不该是开箱默认值。

⚠️ 第一版误把 `2048601269345583104` 当成超管角色授权了，那个 ID 其实是 **STAFF**。
改种子里的角色授权前，**先去 `backend/sql/*/init_snowflake_test_data.sql` 确认那个 ID 是谁**。

## 权限码里不能有连字符

`test_permission_codes.py` 的种子扫描正则是 `'([a-z0-9_]+(?::[a-z0-9_]+)+)'`——
`ai:tool-log:list` 这种带连字符的码**扫不到**，于是"后端声明了但种子里没有"那条
断言会红，而报错完全不提是连字符的问题。现在用的是 `ai:log:list`。

## 两个引擎：`native` / `pydantic_ai`

`AI_AGENT_ENGINE` 切换，两者走同一个 dispatcher。`pydantic_ai` 把工具以 `ExternalToolset`
交给框架（框架**执行不了**它们），模型提议的调用经 `HandleDeferredToolCalls` 交回
`tool_dispatcher.dispatch`；`confirm_required` 不回填结果，框架冒泡结束这一轮。
四个实测坑和对应处理写在 `engines/pydantic_ai_engine.py` 开头那张表里。

**实测证据**（`tests/test_ai_pydantic_engine.py`，框架自带的 `FunctionModel`，不连网关）：
11 条，其中「同一段对话两个引擎的事件序列一致」两条。**变异检验**：四个坑各撤掉一处
处理，对应测试各自转红；在新引擎里写一句 `get_tool(...).handler(...)`，
`TestEnginesNeverHoldExecutables` 当场红并指出行号。
真实网关（Qwen3-VL，内网）上两个引擎各跑「查健康 + 部门」「在总部下新建部门」：
工具调用序列逐条相同，新建都停在确认卡片上。

⚠️ `AgentRunResult.usage` 在 2.57 从方法改成了属性。Python 下限是 3.10 时那边只装得到 2.54，适配器两种都接过；
#294 把 Python 下限提到 3.11，`pyproject` 的 pydantic-ai 下限跟着提到 2.57、只按属性读。

## 网页对话按人限流（`AI_CHAT_RATE_PER_MINUTE`，默认每分钟 20 句）

原来只要有 `ai:chat:use` 就能无限循环地发，每一句都是一次或几次（工具轮）计费的模型请求。现在 `/ai/chat/stream` 前面挂一道按人
（用户 ID，不按 IP）的限流，额度在请求时读（同 MCP 的 `_throttle`）。确认接口不限：它不调模型，执行的是人已经确认的那一件事。

- 🔴 **超了要在开始流之前回 429**：SSE 的状态码在第一个字节发出时就定死了，流里再报只能是一个 error 事件
- 🔴 **`Retry-After` 要进 `CORS_EXPOSE_HEADERS`**：开发期（8888 → 8088）和桌面端（`app://local`）都是跨源，不列在里面的话
  前端读到的是 `null`，只能说一个猜的秒数。E2E 第一版就是这样：假接口给 42，页面上写的是 60
- 前端把 429 说成「发得太快了，请 N 秒后再发」，不说「请求失败（HTTP 429）」—— 后者读起来像系统坏了

**实测证据**：`tests/test_ai_chat_limit.py`（额度 3，连发 4 次：3 × 200、1 × 429，且 429 暴露了 `Retry-After`）；
变异：去掉限流 → 第 4 次是 200；`Retry-After` 不进暴露列表 → 红。E2E `ai-chat-limit.spec.ts`：去掉前端的 429 分支 → 红。

## 🔴 一轮里界面上出现过的东西都要落库，读的那侧也不能滤掉（2026-11-06 本地真跑）

| 症状（实测，浏览器 + 假模型） | 根因 | 修法 |
|---|---|---|
| 确认卡片一闪就没，写操作一个都确认不了 | 模型调写工具时不说话，`if text:` 才落库；前端流结束后重拉历史 | `tool_calls` 列存整轮：轨迹（无 `kind`）· `kind: confirm` · `kind: error`（`chat_service._persist_turn`） |
| 落库修好了卡片照样没 | `conversation_service.get_messages` 用 `and m.content` 滤掉了没正文的消息 | 改成 `m.content or m.tool_calls` |
| 「达到 5 轮上限」刷新后变成一句没有下文的提问 | 同第一行 | 同第一行 |
| 流到第 9 段刷新，回来只剩用户那句话 | 客户端断开时 Starlette 取消生成器，抛 `CancelledError`（不是 `Exception`），写在 try 后面的落库不跑 | 落库挪进 `finally` 并 `anyio.CancelScope(shield=True)` |
| 用户点了确认，下一轮模型还说「还没建」/ 再提议一遍 | 确认结果不写回会话；`_build_history` 只带正文 | `_settle_confirm` 把 `outcome` 写回卡片；历史里给模型附「（系统记录：… —— 用户已确认，执行成功）」 |

- 🔴 **第二行是只测了一半的教训**：单测验的是「交给落库的是什么」，浏览器里才发现读出来是空的。改「存什么」时，同时测「读回来是什么」
- 确认失败时 `ToolResultEvent.detail` 带原因：确认那条路上没有模型来转述结果，卡片得自己说清楚
- 工具参数先按 `ToolSchema.parameters` 查必填 / 多余项（`_argument_problem`）；pydantic 报错走全站的 `localize_validation_errors`。
  原来回给用户的是 `_preview_create() missing 2 required positional arguments` 和带 `errors.pydantic.dev` 链接的英文

**实测证据**：`tests/test_ai_turn_persistence.py`。变异：只在有正文时落库 → 2 条红；落库不在 `finally` → 断开那条红；
历史不附确认记录 → 2 条红；读接口退回 `and m.content` → 1 条红。浏览器全流程：卡片在 → 刷新还在 → 确认 → 刷新显示「已执行」→
流到一半刷新半截回答还在 → 假模型收到的下一轮历史里有「用户已确认，执行成功」。
