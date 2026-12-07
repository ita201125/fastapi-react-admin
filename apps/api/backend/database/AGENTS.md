# apps/api/backend/database —— 引擎与连接

> 这份文件是 [`apps/api` 分册](../../AGENTS.md) 的**子分册**，Claude Code 读到本目录下的
> 文件时才把它加载进上下文（惰性加载）。跨模块的硬纪律只在根 `CLAUDE.md` 里有一份；
> **新增结论请追加到离代码最近的那一份**。

## 🔴 SQL Server：新连接上的第一条查询偶发 `ODBC SQL type -155`（#442）

**症状**：CI 的 `pytest · SQL Server` 偶发红一条和改动无关的用例（第一次见是审批并发用例
`test_cosign_last_two_approve_at_once`），报错 `('ODBC SQL type -155 is not yet supported.', 'HY106')`。
-155 是 `DATETIMEOFFSET`，本仓库所有时间列在 SQL Server 上都是它。生产上同样会发生：
连接池**新建**连接（启动、扩容、`pool_recycle` 到期、断线重连）后的第一条读时间列的查询，偶发 500。

**根因**：SQLAlchemy 的 mssql 方言在 `on_connect` 里调 `add_output_converter(-155, …)`。走 aioodbc 时
SQLAlchemy 的 aioodbc 适配层（`AsyncAdapt_aioodbc_connection.add_output_converter`）直接转给 aioodbc、**没有 `await_`**，而 aioodbc 的实现是
把注册丢进线程池、返回一个 future —— 没人等它。第一条查询也进线程池，两件事谁先跑没有保证。
并发用例同时开两条新连接、CI 机器又忙，最容易撞上。

**修法**：`register_mssql_datetimeoffset(engine)` 挂在 `connect` 事件上，**同步**对底层 pyodbc 连接
（`dbapi_connection._connection._conn`）注册同一个转换器。此时连接上还没有任何查询，同步调用是安全的；
方言那一步晚到也只是把同一个转换器再设一遍。`create_database_async_engine` 和 `alembic/env.py`
（它自己建引擎，不走前者）两处都要挂 —— **新增「不走 `create_database_async_engine` 自己建异步引擎」的地方，同样要挂。**

**实测证据**（2026-11-23，本地 SQL Server 2022 + aioodbc）：
- 最小复现：把 aioodbc 线程池里的注册人为拖慢 0.3 秒，新连接的第一条 `SELECT CAST(SYSDATETIMEOFFSET() AS DATETIMEOFFSET)`
  稳定报出同一句 -155；套上这个函数之后同样条件下读出带时区的 datetime
- `backend/tests/test_mssql_datetimeoffset.py` 2 条（把方言那一步换成永不完成的 future，竞态变成必然）：
  修前两条都红在 -155，修后都过；还核对了微秒截断和负偏移（`-03:30`）的分钟

## 🔴 SQL Server：并发写同一张关联表报 1205 死锁（#455）

RCSI 关着时读也加共享锁，一条要扫全表的查询会排在别的事务**没提交**的行后面；两个事务都这样就成环。
关联表按父列删 / 查要有索引，按一批键取行在 mssql 上要 `FORCESEEK`（小表上优化器宁可扫描）。
详见 [`app/admin` 分册](../app/admin/AGENTS.md)「删用户 × 用户导入提交互相死锁」。

## 🔴 数据库**自己**取的「当前时间」按数据库服务器的时区给，和应用口径对不上（时区体检 2026-12-07）

**症状**：全新初始化的库里，种子行的 `created_time` 整体偏几小时，不报错。MySQL（官方镜像，会话时区 UTC）早 8 小时；
SQL Server 装在东八区的机器上（Windows 主机很常见）快 8 小时。PostgreSQL 不受影响。

**根因**：种子 SQL 让数据库自己取时间 —— MySQL `now()`、SQL Server `GETDATE()`。两者返回的都是**数据库服务器所在时区的墙上时间、不带偏移**：
- MySQL 的 `DATETIME` 不存偏移，`TimeZone` 读回来一律按应用时区（`DATETIME_TIMEZONE`）解释；`now()` 却是按 MySQL 会话时区给的，默认跟系统走（官方镜像是 UTC）
- SQL Server 把不带偏移的 `GETDATE()` 隐式转成 `datetimeoffset` 时一律打上 `+00:00`；主机是 UTC 时恰好对，东八区主机上就快 8 小时

**修法**：
- MySQL：`db.py: register_mysql_session_time_zone` 在每条新连接上 `SET time_zone = '<应用时区此刻的偏移>'`，应用引擎和 alembic 都挂。
  用数字偏移不用时区名（官方镜像没装时区表，`SET time_zone='Asia/Shanghai'` 直接报错）。有夏令时的应用时区，切换后旧连接最多再用到 `pool_recycle`（1 小时）
- SQL Server：种子一律 `SYSDATETIMEOFFSET()`（带偏移），不用 `GETDATE()` / `CURRENT_TIMESTAMP`。**新写种子 / 原生 SQL 照这个来**
- 已经初始化好的库不追修：只差种子行的创建时间，不值得为它写数据迁移（`seed_manifest.json` 按「只改写法」更新）

**实测证据**（2026-12-07，`TimeZone` 列 + 临时容器，三库各写一行 `now()` / `GETDATE()` 读回来跟真实时间比）：
- 修前：MySQL 8.4（会话时区 UTC）差 **-8.0 小时**（应用时区上海）/ **+5.0 小时**（应用时区纽约）；SQL Server 2022 `TZ=Asia/Shanghai` 容器里
  `CAST(GETDATE() AS datetimeoffset)` = `10:01:30Z`，真实 `02:01:30Z`；`SYSDATETIMEOFFSET()` = `02:01:30Z`
- 修后：MySQL 两种应用时区都差 0.0 小时，新连接 `SELECT @@session.time_zone` = `+08:00`；PostgreSQL / SQL Server 照旧 0
- 单测 `tests/test_timezone_dst.py::test_mysql_session_time_zone_is_the_app_offset_at_connect_time`（上海 / 纽约冬夏 / 加尔各答 `+05:30`）

## ⚠️ MySQL 上别在有数据之后改 `DATETIME_TIMEZONE`（时区体检 2026-12-07）

`DATETIME` 不存偏移，读回来按**当前的** `DATETIME_TIMEZONE` 解释 —— 改了配置，所有历史时间整体平移，不报错。
实测：上海写入的 `2026-07-01T04:00Z`，配置改成纽约后读回来变了 **12 小时**；PostgreSQL / SQL Server 存的是带偏移的时刻，改配置读回来不变。
要换时区先把数据按新旧偏移换算一遍再改配置。

另：MySQL 读回来的值现在定成**那一刻的固定偏移**（`common/model.py: TimeZone.process_result_value`），不再带 ZoneInfo ——
同一个 ZoneInfo 的两个 datetime 加减按墙上时间算，审批超时 `created_time + 24h` 跨秋季回拨实际是 25 小时
（`test_mysql_read_back_adds_and_compares_by_instant`：撤回修复红在 `1 day, 1:00:00`）。秋季回拨那一小时的第二次仍读成第一次，那是 `DATETIME` 本身的限制。
