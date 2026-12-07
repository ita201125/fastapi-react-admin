# workflow/service —— 审批运行时与拿回

> 这份文件是 [审批插件分册](../AGENTS.md) 的**子分册**，记录运行时的不变式与实测结论。
> 跨模块纪律在根分册；新增结论写进离代码最近的分册。

## 拿回：恢复的是「同意之前的实例变量」，不只是那条待办

能拿回 = 这张单**最近一次推进**（`_PROGRESS` 里的动作）是我的同意 / 加签，且之后新建的待办都还没人动。
同意时把「同意之前的 `variables`」和「这次新建了哪些待办」记在 `variables['undo']`。

🔴 **只重建那条待办不够，实例变量要一起恢复**：同意会消费东西（直达标记、加签组）。
实测：赵磊的同意用掉了「直达 n3」，不恢复变量的话拿回后再同意就不再直达 n3（断言 `current == n3` 红）。
`test_take_back_restores_the_resume_jump` 守着（变异：不恢复变量 → 红）。
⚠️ 第一版只有「拿回加签」那条测试，同样的突变下**照样绿**：加签组就算残留，赵磊再同意时他不是组员、
照常往下走，结果碰巧一样。守这条不变式要用「同意消费过状态」的场景。

「最近一次推进是我」和「新建的待办都还没人动」是**互为兜底的两道**：超时自动同意（系统动作）
加进来之后，`_PROGRESS` 里有 `timeout_approve`，两道都能挡住「下一步已经被超时处理了还想拿回」。
变异验证：只去掉一道，`test_no_take_back_after_the_next_step_timed_out` 照样绿；两道一起去掉才红。

### 🔴 或签拿回还要恢复本次取消的其他审批人待办（#306）

**症状**：A / B 或签，A 同意或「在我之后」加签，再拿回，只有 A 重新有待办，B 的待办没有回来。
**根因**：撤销快照只存新建待办和实例变量，没有记本次取消的同节点待办。
**修法**：两条取消路径把实际取消的待办 ID 记进 `undo.canceled`；拿回按历史行的办理人、姓名、`batch`、
`origin_assignee_id` 重建，并通过原有新待办通知和提交后刷新待办的机制通知所有恢复的办理人。
不要重新解析审批人规则，也不要扫描同节点所有 canceled 行——那会恢复转交前的人或之前轮次的历史待办。
旧撤销快照没有 `canceled` 字段时仍按原行为处理；本修复不推断历史上缺失的撤销快照。

**实测证据**（2026-11-13，独立 SQL Server 测试库与 Redis）：`test_take_back_restores_every_canceled_or_task`
覆盖普通同意 / 后加签 × 原办理人 / 已转交四种组合，每种连续拿回两次，随后由另一位审批人完成办理；
修复前四种组合都因缺少待办失败，修复后通过。另有 `test_take_back_after_sign_is_rejected_once_a_member_acts`
验证加签成员已转交时仍不许拿回。新增回归共 5 条通过。
整个审批插件测试集在同一临时 SQL Server 环境为 172 passed / 14 skipped。

## 🔴 「退回给我」只认开始节点，不认「办理人就是发起人」（#403）

**症状**：流程里有「发起人确认」节点（`kind='initiator'`）时，工作台显示「退回给我 1」、「待审批」少 1，列表里却没有一行 `back`。
**根因**：`query_service.todo` 的 `returned_total` 在 SQL 里按 `initiator_id == assignee_id` 数，前提是「审批人解析永远去掉发起人」——
而 `kind='initiator'` 正是那条唯一的例外（`engine/assignee.py`）。逐行的 `back` 按开始节点认，两边口径不一致。
**修法**：`_returned_total` 先按「办理人就是发起人」缩小到这个人自己发起的几张，再对快照里的开始节点 id。评审跟进改成按「版本 × 节点」`GROUP BY` 计数、每个版本只取一份快照（快照 = 发起时那个版本的 `model_json`）：这个计数不封顶，原来逐行把整份快照拉回 Python，「发起人确认」多的流程一个人手上几千条就是几千份大文本。⚠️ 「改派之后两边口径对不上」评审时怀疑过、实测不成立：开始节点上的待办能力信封里没有改派 / 转交（改派接口 409），它只可能在发起人手上。
**实测证据**（2026-11-21，PostgreSQL 私有库）：`test_dashboard_feeds.py::test_returned_total_skips_initiator_confirm_nodes`
旧代码红在 `assert 1 == 0`；修后 `test_dashboard_feeds.py` 13 条、整个审批插件 174 passed / 14 skipped。

## 🔴 预审的审核端是端口，结论落库前再过一遍白名单（#512）

「怎么审」收进 `ai_reviewer.py: Reviewer`（默认 `ai_review_service.LlmReviewer`，调一次 `LLM_*` 配置的模型），
其余都留在 `run_review`：读材料（含附件）、限时（`MODEL_TIMEOUT_SECONDS` 套在 `reviewer.review` 外面）、校验结论、落库、
自动同意、按人裁字段，都不随审核端变。换成外部审核引擎（#517）只改 `get_reviewer()`。

🔴 **审核端给的结论落库前过 `accept_outcome` 白名单再校验一遍，不管是谁给的。** LLM 审核端自己 `parse_output` 过，再过一次幂等；
换成外部引擎时这就是唯一的闸。变异「直接信审核端」时，`verdict='approve'` 这种不认识的值**被拿去自动同意了**（`pass:approved`）——
白名单挡的不只是「存进库的格式」，还是自动同意前面那道闸。审核端的名字（`Reviewer.model`）失败时也记，进审计。
等审核端之前先还连接（`_no_tx`）：原来预审占着一个连接等模型最多 240 秒。
🔴 **审核端报的名字和 token 数也不受信任**：名字截到列宽 128（`_reviewer_name`），token 数不是非负整数就不记（`_token_count`）；
`get_reviewer()` 放在 try 里。三处任一写坏，异常都出在「记结论 / 记失败」那个事务里，没人接得住，这一行停在 pending 等 10 分钟超时。

**实测证据**（2026-12-07，PG 私有库）：`tests/test_ai_reviewer_port.py` 10 条（假审核端走通预审 → 自动同意 · 四种不合格结论 ·
不存在的字段降级 · 抛异常带名字 · 超长名字和怪 token 数 · 构造就失败 · 等审核端时没开着事务）。变异各自红：跳过 `accept_outcome` → 5 条 ·
名字不截 / token 不校验 → 超长那条 · 去掉等待前的 `_no_tx` → 连接那条。审批插件 188 passed / 14 skipped。
