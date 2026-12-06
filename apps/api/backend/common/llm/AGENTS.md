# common/llm —— 调模型网关的客户端，和失败时给人看的那句话

> 这份文件是 [公共层分册](../AGENTS.md) 的**子分册**。客户端原来在 `plugin/ai/llm/`，#511 搬到公共层：审批的 AI 功能
> 是业务调一次模型，不该依赖 AI 插件。`plugin/ai/llm/client.py` 留了一层转发，AI 插件删掉（#514）时一起删。
> 内网网关的 `verify_ssl` / `trust_env` 两条约束写在 `client.py` 的模块注释里。下面 #395 / #498 两节讲的是 AI 插件的「模型供应商」，那部分随 #514 删掉。
> 跨模块纪律在根分册；新增结论写进离代码最近的分册。


## 业务调模型走 `LLM_*` 配置，不经过 AI 插件（#511）

`config.py: configured_client()` 按 `LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL`（必填）和
`LLM_TIMEOUT` / `LLM_VERIFY_SSL` / `LLM_USE_PROXY` / `LLM_MAX_RETRIES`（可选）现建一个客户端，每次现读 `settings`、不缓存。
审批的预审 / 填单 / 设计器生成都从这里取（`plugin/workflow/service/ai_assist.py: build_client`、`ai_review_service._build_client`）。

- 🔴 **七项都要带进客户端**。漏一个的表现不像漏配置：漏 `verify_ssl` 是「内网证书验不过」，漏 `use_proxy` 是纯超时，
  漏 `max_retries` 是网关抖一下就报错 —— 三种看起来都像「网关挂了」
- **没配全抛 `LlmNotConfiguredError`，调用方翻成「管理员还没有配置模型」**（硬纪律 9）。缺了哪几项只进日志：
  那句话会回给每一个点「AI 填单」的普通员工
- 超时 1–600、重试 0–5，越界也当没配好（同原来的供应商表单）：超时 0 时每次当场超时，看起来像网关挂了
- 字段必须在 `conf.py` 里声明（不能只写 `plugin.toml`），否则容器环境变量覆盖不了

**实测证据**（2026-12-06，PostgreSQL 私有测试库）：`tests/test_llm_config.py` 13 条（含超时 / 重试次数越界）+
`test_ai_fill.py::test_no_model_configured_says_so_instead_of_hiding` + `test_ai_review.py::test_no_model_configured_fails_visibly`；
审批插件 + AI 插件 + i18n 共 390 条过。变异：`configured_client` 漏传 `max_retries` → 第一条红。

## 🔴 报错里不带上游响应体和网关地址（#317）

**症状**：`base_url` 只校验协议头，能指向任意内网地址。「测试连接」把非 200 的响应体前 200 字回给调用者 =
半盲 SSRF（能探内网服务、读到它的报错内容）；对话里「连不上模型网关（{base_url}）」经错误帧发给每一个有
`ai:chat:use` 的**普通用户**。
**根因**：不止 issue 里点名的 `client.py` 一处 —— 两个引擎都把 `str(e)` 当错误帧（pydantic-ai 的 `ModelHTTPError`
的 `str` 里就带着响应体），`chat_service` 拼 `对话出错：{e}`，审批的 AI 填单 / 设计器兜底也是 `str(e)`。
**修法**：`client.py: user_facing_error(e)` 一处翻译 —— 自己抛的 `ServerError` 原样（`_explain_http_error` 只按状态码说人话、
400 给出常见原因）· 带 `status_code` 的按状态码 · 超时 / 连接错误各一句 · 认不出的只说异常类型。
🔴 **顺着异常链（`__cause__` / `__context__`）按类型认**，不看最外层的类名：pydantic-ai 把 openai 的 `APIConnectionError` /
`APITimeoutError` 包成 `ModelAPIError` 再 `raise … from e`，只看最外层的话同一次断网 pydantic_ai 引擎说「ModelAPIError」、native 说「连不上」
（评审抓的；第一版按类名子串猜，两个都没猜中）。全文和地址只进服务端日志。
上面五处都改走它（审批插件经 `ai_assist.explain_failure`，#511 起直接用公共层，不再 lazy import AI 插件）。

⚠️ **没做目标地址校验**（issue 的第二条建议）：自建模型网关在内网是合理部署，一刀切挡私网会把它们全挡掉；要做得是可配置的白名单，
单独做。现在剩下的是**盲**探测：状态码那句话（401 / 404 / 400 / 其他）和耗时仍然能区分「端口开着、是个 HTTP 服务」，
前提是有 `ai:provider:add/edit`。

**实测证据**（2026-11-16，PostgreSQL 私有测试库）：`tests/test_ai_provider_errors.py` 6 条 —— 本机起一个真 socket「内网服务」，
回 400 / 500 / 502 + 带秘密的响应体，经真实「测试连接」接口：状态码在、秘密和 `127.0.0.1` 都不在；端口空着时只回固定那句；
`ModelHTTPError` 的 `str` 本来带着响应体（断言了前置）、翻译后不带。`test_ai_pydantic_engine.py` 那条「模型报错是可见的一帧」改成断言
不出原文。AI 插件 + 审批的 AI 填单 / 设计器共 180 条全过。变异：状态码分支拼上响应体 → 4 条红；连不上那句拼上地址 → 1 条红；
只看最外层不顺着异常链 → `ModelAPIError` 那条红。
⚠️ 「测试接口改回 `str(e)`」**没打红，是等价变异**：`stream_chat` 抛的都是已经清洗过的 `ServerError`，`str` 就是那句话 ——
这一层的防线在 `client.py`，不在测试接口。

## 🔴 模型密钥解不开：给一句说得清的报错，不是断流（#395）

**症状**：`AI_ENCRYPT_SECRET_KEY` 换过 / 多副本不一致 / 长度不对时，对话发出去只看到前端兜底的「连接中途断开」，
用户那句话也没了；「测试连接」是一个无说明的 500。原因只在服务端日志里（硬纪律 9）。
**根因**：`AESCipher.decrypt()` 抛裸 `ValueError`（padding 错）或 `UnicodeDecodeError`，`chat_service.stream()` 只接
`BaseExceptionError` —— 200 头已经发出，生成器抛异常；长度不对的密钥 `AESCipher(key)` 照样建得出来，到加解密那一刻才抛。
**修法**：`provider_service._cipher` 校验 16 / 24 / 32 字节，`_decrypt_api_key` 把解密异常翻成说明原因的 `ServerError`
（同 `config/secret.py`）；`chat_service._prepare` 把准备阶段的任何失败变成一帧 `error`，**并和用户那句话一起落库** ——
只发帧的话，流一结束前端重拉历史就把它冲掉（读 `use-chat-session.ts` 推断的，`no_provider` 原来也是这样；**没在浏览器里看过**）。「测试连接」解不开时回 `ok: false` + 那句原因。
**实测证据**（2026-11-21）：`tests/test_ai_key_and_lock.py`，修前：换密钥 / 长度不对两种 `build_client` 抛裸 `ValueError`
（`Invalid padding bytes` · `Invalid key size (40) for AES`）、对话流抛异常而不是 `error` 帧、「测试连接」在 TestClient 里冒出
`ValueError`；修后全绿，AI 插件 179 条全过。非十六进制的密钥修前就是业务错误（那条参数修前也绿）。

## 🔴 供应商的「失败重试次数」原来存了不用（#498）

**症状**：界面上能改、能进审计，网关偶发 503 / 连接抖动时照样一次就报错。
**根因**：native 客户端没读这个字段；pydantic-ai 引擎给 SDK 写死了 `max_retries=0`。
**修法**：`build_client` 带上 `max_retries`。native 的 `stream_chat` 只在**还没吐出内容之前**重试（连接失败 / 超时 / 网络错误 / 对端断连 / 408 · 409 · 429 · 5xx，
同 openai SDK 的判据；间隔固定 1、2、4… 秒、最多 8 秒，不认 `Retry-After`），流开始后不重来（会重复输出）；pydantic-ai 引擎直接交给 SDK 的 `max_retries`。
「测试连接」固定不重试（要当次真实结果和延迟）。外层套 `aclosing`：调用方提前关流时 HTTP 连接当场收尾，不等 GC。
⚠️ 超时也重试：配 N 次最坏要等 (N+1) × 超时，默认 1。
**实测证据**（2026-12-05）：`tests/test_ai_llm_retry.py` 12 条（MockTransport，不连网关）。变异：native 不重试 → 3 条红；吐过字也重试 → 1 条红；pydantic 写死 0 → 1 条红；去掉 aclosing → 1 条红；只认原来两种异常 → 2 条红。
