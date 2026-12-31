# cloud/ — 总后台云端子工程

总后台（License / 订阅 / 邀请码 / 埋点）的云端数据底座与领域逻辑，对应
[总后台-P0-建库工单](../docs/seo/总后台-P0-建库工单-20261227.md)。
主客户端工具（core/app/MCP/打包）不在本目录，本工程**不触碰**那些代码。

## 目录

```
cloud/
├── db.py                       # 连接公共层：.env 加载、URL 归一化、app/migrator 双账号
├── flags.py                    # P0-6 sys_flags 读取层（TTL 缓存 + 默认值兜底）
├── billing/                    # P0-5 计费域：webhook.py（幂等登记+路由）/ state_machine.py（转移+License联动+审计）
├── license/                    # P1 License 域：crypto.py（Ed25519 JWT）/ service.py（签发/校验/吊销/宽限）
├── quota.py                    # P1 quota_daily 账本（UPSERT 入账 + snapshot，limit=null 表示不限）
├── ingest.py                   # P1 /v1/ingest 服务层（幂等写入 + consumption 实时入账）
├── invitations.py              # P1 邀请码（生成/核销开户/限领/整批吊销/归因）
├── api/app.py                  # P1 /v1 Flask 壳（每请求一连接；verify / ingest / me.quota / healthz）
├── admin/                      # P1 F.A.B. 后台（§6.1 骨架 + §6.1b converters + §6.2 roles RBAC）
├── alembic.ini / migrations/    # Alembic（env.py 优先 MIGRATION_DATABASE_URL）
│   └── versions/0001_schema_v1.py · 0002_plans_seed.py（trial/pro/agency）
├── sql/00~07*.sql              # 人读基准，与迁移保持一致；禁止手改库后不同步迁移
├── scripts/
│   ├── partition_maintenance.py    # P0-3 建次月分区 / DETACH 归档 csv.gz / 清 dedup
│   ├── aggregate_daily.py          # P0-4 重跑安全聚合 + 校验 + outcome T+3 重算
│   └── backup_restore_check.py     # P0-7 pg_dump + 恢复演练 + smoke
├── contract/v1-openapi.yaml    # /v1/* 契约 v3.1.0（已冻结）
├── tests/db/                    # 五个可重复运行的验证脚本（见下）
├── tests/api/e2e_license_quota.py  # P1 端到端实测（20/20）
├── tests/admin/smoke.py        # F.A.B. 后台冒烟（登录+列表+add 表单+数据抽查+写检查+RBAC，56/56）
├── .env.example                # 环境变量模板（.env 含明文口令，不入库）
└── requirements.txt
```

## 快速开始（本机 Windows）

```powershell
D:\pg\start-pg.bat                                              # 启动 PG
.venv\Scripts\python.exe -m pip install -r cloud\requirements.txt
Copy-Item cloud\.env.example cloud\.env                        # 首次：填口令
.venv\Scripts\alembic.exe -c cloud\alembic.ini upgrade head     # 迁移
```

本机无 Docker 时，用一键本地栈把 API + 后台 + 模拟 BI 全部点起来：

```powershell
# mock Superset(8088) + /v1 API(8070) + F.A.B. 后台(8099)
powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1
#   -Stop 停止 / -Status 查看（含 autostart registered=）/ -Migrate 启动前迁移
#   -Autostart 登记登录自启（HKCU Run: CloudLocalStack）/ -NoAutostart 移除
#   日志与 PID 在 cloud\logs\
# 客户端 Web（本栈不含）：另跑仓库根 app.py，http://127.0.0.1:5000
```

模拟 BI 的契约与限制见 [deploy/superset/README.md](deploy/superset/README.md) §2b。

## 验收命令（全部应退出码 0）

| 脚本 | 覆盖 |
|---|---|
| `tests\db\drift_check.py` | schema v1 漂移检测（表/索引/CHECK/函数/开关/版本链） |
| `tests\db\test_idempotent_ingest.py` | 并发 100 次同 event_id = 1 行；default 分区兜底 |
| `tests\db\test_partition_auto.py` | 跨月落分区、归档导出+行数校验、dedup 清理 |
| `tests\db\test_aggregate_daily.py` | 重跑一致、聚合值正确、T+3 重算 |
| `tests\db\test_state_machine.py` | webhook 重放幂等、License 不叠加、past_due/canceled 链路 |
| `tests\api\e2e_license_quota.py` | P1 端到端：verify（白名单/宽限/吊销/伪令牌）→ ingest 幂等 → 额度扣减 → 邀请码全链路（20/20） |
| `tests\dashboard\test_service.py` / `test_view.py` | §7.1 看板聚合口径 + 页面权限（ops/super 可见、finance 403） |
| `tests\storage\test_local.py` | §10.3 对象存储往返/防穿越/保留期清理（11/11） |
| `tests\scripts\test_health_report.py` | §10.4 巡检新鲜度/聚合差异/orphan_events/时钟漂移/计划任务/**登录自启**/webhook（20/20） |
| `tests\scripts\test_privacy_requests.py` | §10.5 导出/删除（2/2） |
| `tests\scripts\test_seed_internal.py` | §10.6 内部租户幂等与回退（1/1） |

```powershell
foreach ($t in 'drift_check','test_idempotent_ingest','test_partition_auto','test_aggregate_daily','test_state_machine') {
  .venv\Scripts\python.exe "cloud\tests\db\$t.py"
}
.venv\Scripts\python.exe cloud\tests\api\e2e_license_quota.py
```

F.A.B. 后台冒烟（需先启动 admin/run.py，见 `admin/README.md`）：

```powershell
.venv\Scripts\python.exe cloud\tests\admin\smoke.py
```

运维脚本：`partition_maintenance.py`（migrator 账号）、`aggregate_daily.py`（app 账号）、`backup_restore_check.py`（dump=app，恢复=临时库，演练库用 ADMIN_DATABASE_URL 建删）。

## 数据库账号（最小权限）

| 账号 | 用途 | 权限 |
|---|---|---|
| `postgres` | 运维/建库 | 超级用户（仅本地回环） |
| `cloud_migrator` | 迁移、分区维护、归档、演练恢复 | 库 owner（DDL） |
| `cloud_app` | 应用服务（ingest/license/portal/聚合） | 仅 DML + 序列 USAGE |

新库授权（default privileges 按库生效，新建库需重复）：

```sql
CREATE DATABASE <db> OWNER cloud_migrator;
GRANT USAGE ON SCHEMA public TO cloud_app;
ALTER DEFAULT PRIVILEGES FOR ROLE cloud_migrator IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO cloud_app;
ALTER DEFAULT PRIVILEGES FOR ROLE cloud_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO cloud_app;
```

## 当前状态（2026-12-29）

**批次 A（P1 授权闭环）已完成**：契约冻结 → License（Ed25519 JWT + 域名白名单 + 台账宽限）→ `/v1` API → quota_daily 账本 → ingest 幂等入账 → plans 种子 → 邀请码（生成/核销/防滥用/归因）→ e2e 20/20 全过（[e2e_license_quota.py](tests/api/e2e_license_quota.py)）。**批次 B 已完成**：§6.1b 类型转换器（UUID/INET/CITEXT/JSONB 进搜索与表单）+ §6.2 五角色 RBAC（权限矩阵幂等同步、LicenseKeyView 公钥导出、support 重置密码 action），admin smoke **54/54**（含 RBAC 越权 14/14）。**批次 C（客户端接入）已完成（2026-12-29）**：`config_store` 许可三键 + `telemetry.py`（license_state 缓存 / telemetry_queue 7 天离线队列 / emit·safe_emit·flush / licensed_task）+ `core.ensure_license` guard + run_pipeline/01/02/03/05 一行式接入 + `app.py` 的 status/refresh/activate 三端点与 Web 许可胶囊/横幅/激活模态 + desktop 启动预检 + watchdog 顺带 flush + MCP `_licensed` 装饰器（16 个消耗/写工具）。回归红线全绿：tests/smoke 7/7、client tests 24/24、admin smoke 54/54、e2e 20/20、MCP smoke OK；激活→flush→guard 全链路实测通过，吊销后正确拦截。

**批次 D（运营看板 v1 + 部署打包）已完成（2026-12-29）**：§7.1 运营看板（只读聚合 + 菜单/权限 + 模板）、§10.1 waitress 入口/Docker Compose/Caddy/Windows bat、§10.3 对象存储抽象与 `--upload`（先传后删 + 保留 30 天）、§10.4 health_report 九项巡检 + webhook、§10.5 合规文档 + privacy_requests 导出/删除、§10.6 内部租户预置与回退。回归红线全绿：smoke 7/7、client 24/24、db 5/5、e2e 20/20、admin smoke **54/54**（DB 抽查 4/4、写操作 1/1、RBAC 14/14）、dashboard service/view 全通过、storage 11/11、health 7/7、privacy 2/2、seed 1/1、MCP smoke OK；测试数据已归零。

**批次 E（订阅支付闭环 + 席位/租户/审计 + 自助门户）已完成（2026-12-29）**：§2.5 设备指纹限领（含 PG `now()` 时钟竞态修复）、§3.3 额度预警 `quota.warning`、§4 PaymentProvider/Paddle·Stripe adapter + `/v1/billing/webhook/<provider>` + dunning/对账 CLI + 退款/手动激活、§5.5 原地升级保留、§6.3 成员三角色 + §6.4 租户档案页/profile 平移 + §6.5 审计导出与全表写钩子、§8.1 `signup.enabled` + `POST /v1/signup`（共用 `open_account`）。回归红线全绿：api billing 11/11、signup 7/7、change_plan 3/3、members 2/2、tenants 3/3、device_limit 4/4、quota_alert 4/4；admin smoke **54/54**（列表 19、add 16、数据抽查 4、写操作 1、RBAC 14）；dashboard service/view、db 脚本、storage 11/11、health 7/7、privacy 2/2、seed 1/1 全过；库内合成数据归零。回归中修复后台首页 BuildError（TenantDetail/AuditExport 菜单 default_view 指向带参路由）。

已注册 Windows 任务计划四件套（`CloudPartitionMaintenance` 01:30 / `CloudAggregateDaily` 02:00 / `CloudBackupRestoreCheck` 03:00 / `CloudDomainCheck` 04:00，均 `Ready`；前三个为早期提权注册，动作无权重载，已由 `scripts/pg_ready.py` 在脚本入口兜底自动拉起 PG，见批次 O）；注册中修复 `register-tasks.ps1` 两处缺陷（`-Root` 默认解析错位、`New-ScheduledTaskAction -Argument` 内联反引号解析报错）。已知边界：compose 编排本机无 docker 未构建实测、域名占位；对象存储 S3 后端未对真实桶实测（boto3 可选依赖）；F.A.B. 无列级权限；同一邮箱不能重复核销不同邀请码（users.email 唯一约束）；Paddle/Stripe webhook 契约为自定沙盒格式，接入真实服务前需复核字段；自助注册已接邮箱验证（`signup.verify_email`）与 Google OAuth（需 `GOOGLE_OAUTH_CLIENT_ID`）；P3 已收口：§6.6 白标/私有部署完成；§6.7 Superset 集成件完成，并以 `deploy/superset/local/mock_server.py` + `deploy/windows/run-local-stack.ps1` 提供无 Docker 的本地模拟部署（真实服务仍需 Docker 联调）；§3.4 OpenMeter 维持不引入（出现按量计费再议）。

**批次 F（白标/私有部署 + Superset BI 嵌入）已完成（2026-12-30）**：§6.6 迁移 `0006_whitelabel` + `branding.py`（平台 flags + 租户覆盖合并、校验、审计）、`GET /v1/brand`、后台「白标品牌」视图、`deploy/private/`（env/README/whitelabel_apply CLI）；§6.7 `bi/guest_token.py`（HS256 guest JWT、密钥仅环境且 ≥32B）、`/bi/` 与 `/bi/embed/<dashboard>?tenant_id=` 承载页、`scripts/setup_bi_reader.py` 只读角色（本机实跑 SELECT 可用、写均拒绝、default privileges）、`deploy/superset/`（compose/config/env/ro_role/README）。回归：test_branding 5/5、test_bi_token 6/6；admin smoke **56/56**（列表 20、add 17、数据抽查 4、写操作 1、RBAC 14）；运行时登录实测 `/bi/` 与 embed 200、token 载荷正确。真实 Superset 需 Docker，本机未运行（已知边界）。

**批次 G（邮箱验证 + Google OAuth + 域名校验/平台品牌页）已完成（2026-12-30）**：迁移 `0007_signup_verify`（一次性激活 token）+ `notifications.py`（Log/SMTP 后端）+ `GET /v1/signup/verify?token=`；`oauth.py` 用 google-auth 验签 id_token（未配置 `GOOGLE_OAUTH_CLIENT_ID` 仍回 501）；`0008_add_verify_token` + `check_custom_domain`/`refresh_domain_status` + `scripts/check_custom_domain.py`（`_ffverify.<domain>` TXT）；后台 `/brand/` 平台品牌页（超管/ops 可编辑，support/finance 403）。回归：全量单元测试 **82/82**（新增 test_signup_verify 7、test_oauth 4、test_domain_verify 5）；admin smoke **60/60**（列表 20、add 17、数据 4、写 1、RBAC 18）。

**批次 H（域名批量校验任务 + 租户侧 BI 嵌入签发 API）已完成（2026-12-30）**：`check_custom_domain.py --all-pending` 批量回写未 verified 域名（退出码 0/2/3），`register-tasks.ps1` 增加 `CloudDomainCheck` 04:00（需管理员补注册一次）；共享模块 `bi/embed.py` + 租户端点 `GET /v1/bi/embed/<dashboard>`（License Bearer，RLS 绑定 License 租户，白名单校验，401/409/404/503）。实测真实 License 换回 guest_token iframe URL。回归：全量 **87/87**、smoke **60/60**。修复 `configured_dashboards` 对 jsonb 已解码对象重复 `json.loads` 导致清单恒空的隐藏缺陷。

**批次 I（本地模拟部署）已完成（2026-12-30）**：`deploy/superset/local/mock_server.py` 以同一 guest-token/rls 契约提供只读图表 mock（自动播种演示盘），`deploy/windows/run-local-stack.ps1` + `start-local-stack.bat` 一键起 mock/API/后台（健康检查、PID、日志、`-Stop/-Status/-Migrate`）；修正 run-api/run-admin.bat 根目录解析。实测端到端：License→iframe URL→mock 按租户渲染（无 token 401）。回归：全量单元 **94/94**（unittest 93 项含新增 mock 7）、admin smoke **60/60**。真实 Superset 仍需 Docker；CloudDomainCheck 注册与 CLI 路径修复见批次 J。

**批次 J（计划任务链路收尾）已完成（2026-12-31）**：四个任务全部 `Ready`——`CloudDomainCheck` 已注册并实测触发退出码 0；`register-tasks.ps1` 非管理员不再硬拒绝、既存则跳过，并修复 PS 5.1 param 阶段 `$PSScriptRoot`/`$MyInvocation.MyCommand.Path` 为空的问题；修复 `check_custom_domain.py` sys.path 层级（`parents[1]`→`parents[2]`，原写法被计划任务按文件路径调用必 `ModuleNotFoundError`、退出码 1），新增 CLI 回归 2/2；`test_state_machine` 补齐无外键 `events` 清理。回归：28 个脚本/模块全绿，unittest **96 项** + e2e 1 套，admin smoke **60/60**。（「标准用户可新建任务」的结论已被批次 K 复测修正。）

**批次 K（PG 登录自启兜底）已完成（2026-12-31）**：① `ensure-pg.ps1` 支持**不传 `-Script`**（仅确保 PG 就绪即退出 0）；② `register-tasks.ps1` 新增 `CloudPgAutostart`（`-SkipAutostart` 可关）：优先注册「登录触发」任务，无权创建时**自动回退 HKCU Run 键**（隐藏窗口跑 ensure-pg），登录即拉起 zip 版 PG；③ 权限复测：本机标准用户新建任务与 `schtasks /create` 均 Access denied，脚本改为「能建则建、建不了降级」，四个既有任务 `[跳过]` 保留原样（该结论已在批次 O 修正：普通自建任务可建，仅遗留任务/ONLOGON 受限）；④ 停库→模拟登录命令端到端实测：PG 自动拉起、退出码 0，本地栈三端点恢复。更彻底的常驻方案仍是把 PG 注册为系统服务（需管理员）。

**批次 L（计划任务结果巡检）已完成（2026-12-31）**：`health_report.py` 新增 `check_scheduled_tasks`——Windows 下读 `schtasks /v /fo CSV` 的 Last Result，默认巡检四项 Cloud\* 任务，任一非 0 即报 error（此前任务静默失败无告警出口）；非 Windows/schtasks 不可用跳过，`--no-task-check` 可关。单测 12/12（新增 3 例），本机实测 4 任务均读到 0；全量 26 个测试文件、unittest **101 项**全绿。

**P0-8 验收已完成（2026-12-31）**：按工单 §8 做正式实测跑批并落档 [docs/seo/总后台-P0-验收记录-20261231.md](../docs/seo/总后台-P0-验收记录-20261231.md)。db 层 5 脚本全过（drift_check PASS：17 表 / 13 索引 / 5 CHECK / 2 函数 / 4 开关；跑批前按 0001 迁移默认值补齐被测试清掉的 `billing.provider`/`signup.enabled` 种子）、API 13 模块 **73 项** + e2e 20/20、dashboard/storage/health/privacy/seed 全过、四计划任务 `LastResult=0`、PG 登录自启停库拉起闭环；admin smoke **60/60**（列表 20/20、add 17/17、数据抽查 4/4、写操作 1/1、RBAC 18/18）。专项试养：`seed_internal_tenant.py` 幂等预置 `fitfeverwear` 内部租户 + pro 订阅 + owner，后台 `/tenant-detail/`、`/brand/`、`/bi/` 可访问、BI iframe 由 mock 按该租户 rls 渲染。全量回归 26 个测试文件 exit 0、unittest **101 项**。验收后基线恢复：tenants/users 1/1、licenses/subscriptions 0/1、孤儿事件 0、admin 口令还原 match=True。

**批次 N（pool_pre_ping 可靠性修复）已完成（2026-12-31）**：验收中实测到「PG 重启后后台首个请求 500」（Flask-SQLAlchemy 池内死连接），`admin/app.py` 增 `SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True}`，新增 [test_app_config.py](tests/admin/test_app_config.py) 锁配置与池 `_pre_ping`。实测闭环：预热 `/login` → `pg_ctl stop/start` → 再请求 `/login` **200**；全量回归 **27 个测试文件 exit 0、unittest 102 项**；基线恢复 tenants/users 1/1、孤儿 dedup 清零。

**批次 O（计划任务 PG 就绪守卫 + 挂起修复 + 看板用例解耦）已完成（2026-12-31）**：三件套遗留任务是早期经提权注册的，当前标准用户 ACL 拒绝覆盖/删除（只能导出 XML 备份），故在 Python 侧加兜底——[pg_ready.py](scripts/pg_ready.py)（仅 Windows；`pg_isready` 探测 → 未运行 `pg_ctl start -w` 拉起复查；非 Windows/无二进制返回 False 不抛错），接入 `partition_maintenance`/`aggregate_daily`/`backup_restore_check`/`check_custom_domain` 入口。修复 `subprocess` 管道继承导致的守卫挂起（`pg_ctl start` 输出改 DEVNULL）。实测停库后守卫 5.1s 拉起、脚本 `--dry-run` 5.5s 自动拉起并 rc=0；新增 [test_pg_ready.py](tests/scripts/test_pg_ready.py) 5/5。另把 [dashboard/test_service.py](tests/dashboard/test_service.py) 改为基线增量断言，预置内部租户下不再误报。全量回归 **28 个测试文件 exit 0、unittest 107 项**；drift_check PASS、e2e 20/20；基线恢复 tenants/users 1/1、licenses/subs 0/1、各事件表 0、flags 齐全。

**批次 P（健康巡检时钟漂移检查）已完成（2026-12-31）**：闭合工单 §10.4 验收增量③。[health_report.py](scripts/health_report.py) 新增 `check_clock`——往返中点法估计本机与数据库时钟偏差，阈值默认 5s（`--clock-drift-seconds`），超时即 error，`--no-clock-check` 可关；本机实测偏差 18.1ms。新增单测 3 例（阈值内 / 慢 30s 报警 / 读不到时钟报错），`test_build_report_shape` 加入 `clock`。全量回归 **28 个测试文件 exit 0、unittest 110 项**；drift_check PASS、基线恢复 tenants/users 1/1、licenses/subs 0/1、各事件表 0、flags 齐全。

**批次 Q（本地栈登录自启 + Run 键破坏性缺陷修复）已完成（2026-12-31）**：把工单 §10.4 验收①「Windows 重启后服务自动恢复」从 PG 侧扩展到服务侧——[run-local-stack.ps1](deploy/windows/run-local-stack.ps1) 新增 `-Autostart`/`-NoAutostart`（写/删 HKCU Run 键 `CloudLocalStack`）与 `-Status` 的 `autostart registered=`，启动循环加幂等守卫（已在运行跳过、PID 不变）。排查中定位并修复破坏性缺陷：`New-Item -Path <已存在的 Run 键> -Force` 会**清空键内全部值**（实测抹掉既有 `CloudPgAutostart`，造成「`-Autostart` 成功但 `-Status` 恒 False」的假象），改为仅键不存在时创建；被误删的 `CloudPgAutostart` 已按 `register-tasks.ps1` 原格式恢复。实测闭环：`-Autostart` → **独立进程** `-Status` 读到 `registered=True`、`reg query` 双值并存 → `-NoAutostart` 查无该值 → 重新登记 True。本批仅改 PowerShell，Python 回归维持 28 个测试文件/110 项。

**批次 R（健康巡检登录自启检查）已完成（2026-12-31）**：批次 Q 暴露「Run 键被抹掉却无人知晓」——自启是「重启后自动恢复」的唯一用户级载体，却不在任何巡检里。[health_report.py](scripts/health_report.py) 新增第 12 项 `autostart`：Windows 下用 `winreg` 读 `HKCU\...\Run` 的 `CloudPgAutostart`/`CloudLocalStack`，任一缺失即 error（提示补登命令）；非 Windows / 不可读跳过（`ok=None`），`--no-autostart-check` 可关。新增单测 5 例（全在/缺失/不可读/非 Windows/真实注册表读取），本机实测两个自启项均读到。全量回归 **28 个测试文件 exit 0、unittest 115 项**（110+5）；drift_check 补种子后 PASS。（本机当前无聚合数据，`metrics` 项报 error 属空库预期语义。）

**批次 S（私有部署域名 DNS 自动校验）已完成（2026-12-31）**：私有部署此前需人工把 `domain_status` 置为 verified（README 明示「自动 DNS 校验未实现」）。[whitelabel_apply.py](scripts/whitelabel_apply.py) 新增 `--verify-domain`：写入租户 `custom_domain` 后立即做 `_ffverify.<domain>` TXT 持有校验并回写状态（审计 `tenant.domain`），退出码 verified=0 / pending=2 / failed=3；不带参数时保持 pending（向后兼容）。`dnspython` 补入 [requirements.txt](requirements.txt)。实测：真实 DNS 解析 `example.com` 返回 NXDOMAIN → rc=2；mock 命中 token → rc=0 且对外输出 `verified_custom_domain`。新增单测 2 例。全量回归 **28 个测试文件 exit 0、unittest 117 项**（115+2）；drift_check PASS。

**运维补强（2026-12-31）**：① `health_report.py` 新增 `orphan_events` 巡检（近 N 天窗口默认 3 天，`--no-orphan-check` / `orphan_window_days=None` 可关）——`events`/`ingest_dedup`/`daily_metrics` 为分区或无外键表，删租户不级联，遗留数据会污染聚合与看板口径；单测 **9/9**（含 orphan 检查两例）。② 清理历史遗留孤儿数据：2 条无租户 `subscription.renewed` 事件（batch E 手动实测残留，paddle:evt_paid_1）+ 对应 `ingest_dedup`/`daily_metrics`，并重算当日聚合归零；该残留此前令 `test_build_report_shape` 的 aggregate_diff 断言长期失败。③ 排查 Cloud\* 计划任务 2026-12-31 11:06 补跑全失败（Result=1）：根因是 PG 实例未启动（上次 12-30 22:30 关闭、11:33 才手动拉起），非脚本缺陷；11:43 重触发后三件套全部 Result=0。**PG 前置守卫已落地**：`deploy/windows/ensure-pg.ps1` 被 `register-tasks.ps1` 默认包装（`-NoEnsurePg` 可关）——先 `pg_isready`，未运行则 `pg_ctl start`，再执行目标任务；实测停库后 wrapper 自动拉起并成功执行（退出码 0）。既有三个旧任务动作直连 python；因 ACL 拒绝覆盖（见批次 O），改由 `scripts/pg_ready.py` 在脚本入口兜底（遗留任务无权重载时也会自动拉起 PG），彻底方案仍是把 PG 注册为系统服务自启。

## 下一步

> 全量功能盘点见 [docs/seo/总后台-功能实现清单.md](../docs/seo/总后台-功能实现清单.md)（含 P1~P3 勾选框与 DoD 状态）。

功能清单已全部勾选（批次 A→T）；剩余仅为**环境/授权门控项**，无代码欠账：

- ✅ 计划任务四件套均已注册；`CloudDomainCheck`（04:00）已实测触发退出码 0。
- ✅ 计划任务可靠性：`ensure-pg.ps1` 默认包装动作，停库场景实测自动拉起后执行成功；
  `CloudPgAutostart` 登录自启已装（HKCU Run 键，计划任务无权时的降级形态）。
- ✅ 既有三件套旧直连动作：ACL 拒绝覆盖（仅可导出 XML 备份），已改由 `scripts/pg_ready.py`
  在脚本入口兜底（停库实测脚本自动拉起 PG 并 rc=0）；更彻底是把 PG 注册为系统服务自启。
  注：本机标准用户可新建/删除/覆盖自己的普通任务，但不可覆盖这三个遗留任务、不可建 `ONLOGON`。
- 真实 Superset / compose 联调：本机无 Docker daemon，现以 `deploy/superset/local/mock_server.py`
  本地模拟顶替（见 §6.7 / 本地快速开始）；有 Docker 后按 `deploy/superset/` 复核 iframe。
- 外部凭据/资源：Paddle/Stripe、S3 桶、SMTP、公网自定义域名（当前占位/降级路径）。
- ✅ P3 观察项·developer 后台角色已开放（2026-12-31）：全业务只读 + `DashboardView` 运营看板，无写动作、无签名公钥页；RBAC 冒烟 25/25、总计 67/67（见 `admin/README.md`）。
- P3 观察项剩余：OpenMeter 重估、API/后台 nssm/AlwaysUp 服务化。
