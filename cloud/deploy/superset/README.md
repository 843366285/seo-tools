# §6.7 Superset BI 嵌入集成（P3）

给总后台提供「BI 嵌入」：管理员在 `/bi/` 选仪表盘、按租户打开只读仪表盘。
安全口径：**Superset 数据源用 cloud_dev 只读角色 `bi_ro`**；行级隔离靠 guest
token 的 `rls` clause，不共享账号权限。

```mermaid
flowchart LR
  A[总后台 /bi/embed/&lt;dashboard&gt;] -->|guest JWT HS256| B[Superset 127.0.0.1:8088]
  B -->|bi_ro SELECT| C[(cloud_dev)]
  D[cloud/scripts/setup_bi_reader.py] -->|CREATE ROLE + GRANT SELECT| C
```

## 1. 准备只读角色（本机已实测）

```bash
# 需要可建角色的账号（admin 连接串）；口令经参数传入，不落文件
set -a; . ./cloud/.env; set +a   # bash 用法；Windows: $env:MIGRATION_DATABASE_URL=...
# ADMIN_DATABASE_URL 指向库若不是 cloud_dev，把它末段改成 /cloud_dev
.venv/Scripts/python.exe -m cloud.scripts.setup_bi_reader \
  --dsn "$ADMIN_DATABASE_URL" --password "<强口令≥12位>"
# dry-run 先看语句：加 --dry-run
```

脚本幂等：角色存在则改密并复核授权（`daily_metrics/quota_daily/events/tenants`
各 `SELECT`），并为 `cloud_migrator` 未来新建表设置 default privileges。
本机验证：以 `bi_ro` 登录后 `SELECT` 成功、`INSERT/UPDATE/DELETE` 均
`InsufficientPrivilege`。手工等价 SQL 见 [ro_role.sql](ro_role.sql)。

## 2. 起 Superset 栈

```bash
cp .env.example .env      # 填 SECRET_KEY（≥32 字节随机）与 METADATA_DB_PASSWORD
docker compose -f cloud/deploy/superset/docker-compose.yml up -d --build
```

首次可用官方 CLI 建管理员（生产建议单独执行、随后删容器）：
`docker compose exec superset superset fab create-admin ...`。

数据源连接串（Superset UI → Data → Connect database → PostgreSQL）：

```
postgresql+psycopg://bi_ro:<强口令>@<cloud_dev 主机>:5432/cloud_dev
```

数据集 SQL 必须带 `tenant_id` 过滤列（如 `SELECT * FROM daily_metrics WHERE tenant_id = ...`），
否则 rls clause 无处注入。

## 2b. 无 Docker 本地模拟（开发/演示）

本机没有 Docker daemon 时，可用 `local/mock_server.py` 起一个「够用的 Superset 替代」：
复用同一套 guest-token 契约与 `SUPERSET_SECRET_KEY`，按 rls 注入 tenant 过滤，
只执行白名单内的只读图表 SQL（事件数 / 指标日汇总 / 配额日用量），渲染离线 HTML。
它不是 Superset，仅用于把 §6.7 的嵌入链路真实点起来；生产仍走第 2 节 compose。

```powershell
# 一键栈（推荐）：mock(8088) + API(8070) + 后台(8099)，含健康检查/停止
powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1
#    -Stop 停止；-Status 查看；-Migrate 启动前先 alembic upgrade head
# 或直接：.venv\Scripts\python.exe -m cloud.deploy.superset.local.mock_server
```

首次启动若 `sys_flags superset.dashboards` 为空会自动写入演示仪表盘
`11111111-2222-3333-4444-555555555555` 与三张默认图表（`MOCK_NO_AUTO_SEED=true` 关闭）。
端到端用法：`/v1/bi/embed/<dashboard>`（License Bearer）换取 iframe URL，浏览器直接打开
即可看到按租户过滤的数据。单测 `cloud/tests/api/test_local_superset_mock.py` 7/7
（缺/错 token 401、资源不符 403、租户隔离、未知 kind 忽略、rls 子句校验、自动播种）。

## 3. 接入总后台

1. 总后台宿主环境设置 `SUPERSET_BASE_URL=http://127.0.0.1:8088` 与
   `SUPERSET_SECRET_KEY=<与 Superset 完全一致>`；密钥**只从环境读取**。
2. 可选登记仪表盘清单：`sys_flags` 键 `superset.dashboards` =
   `[{"id":"<uuid>","name":"内容产出"}]`（`/bi/` 首页列出链接）。
3. 后台菜单「运营数据 / BI 嵌入」→ 点仪表盘 → URL 加 `?tenant_id=<uuid>`
   即按租户过滤；签名含 `rls:[{"clause":"tenant_id = '<uuid>'"}]`，默认 TTL 600s。

## 4. 契约与校验

guest token（HS256，`cloud/bi/guest_token.py`）载荷：

```json
{"user":{"username":"bi-guest","first_name":"BI","last_name":"Guest","email":""},
 "resources":[{"type":"dashboard","id":"<uuid>"}],
 "rls":[{"clause":"tenant_id = '<uuid>'"}],
 "iat":..., "exp":...}
```

签发/验签单测 `cloud/tests/api/test_bi_token.py` 6/6（结构、RLS 顺序、篡改/
错密钥拒绝、非法 dashboard/tenant/rls、密钥长度）。

## 5. 边界（诚实声明）

- **本机未运行 Superset 全链路**：本机无 Docker daemon，以第 2b 节的本地 mock 顶替
  完成 API→guest token→仪表盘的端到端验证；真实 Superset 联调需在有 Docker 的环境
  按第 2 节执行后复核 iframe。mock 仅白名单只读查询，禁止当作生产 BI。
- iframe 传参 `?guest_token=` 适配 Superset v3/v4 的嵌入入口；若目标版本要求
  header/SDK 交换，在 `cloud/admin/bi_embed_view.py` 的拼接点替换即可。
- `bi_ro` 授权白名单随新表不会自动收敛——新表即使 default privileges 给了 SELECT，
  仍需人工确认字段敏感性（凭据列绝不入白名单）。
- 反代对外暴露时需限定来源；管理页本身已有 RBAC（超管/ops）。
