# cloud/admin — 总管理后台（Flask-AppBuilder 集成 POC）

> 目标：用活跃开源项目（**不 fork 源码**）把"后台 UI + RBAC"这层通用工作量省掉，业务核心仍自研。
> 全量功能盘点见 [docs/seo/总后台-功能实现清单.md](../docs/seo/总后台-功能实现清单.md) §6。

## 快速开始（本机）

```powershell
# 1. 首次：建 ab_* 元数据表 + 平台管理员（走 cloud_migrator，仅需一次）
.venv\Scripts\python.exe -m cloud.admin.fab_init `
    --username admin --email ops@example.com --password <强口令>

# 2. 启动（仅监听回环；8080 在 Windows 属系统保留段，默认用 8099）
$env:ADMIN_PORT = "8099"
.venv\Scripts\python.exe -m cloud.admin.run
# 浏览器打开 http://127.0.0.1:8099 ，用第 1 步的账号登录

# 3. 冒烟自检（需服务在线）
$env:ADMIN_USER="admin"; $env:ADMIN_PASSWORD="<强口令>"
$env:SMOKE_DB_CHECK="1"; $env:SMOKE_WRITE_CHECK="1"; $env:SMOKE_RBAC_CHECK="1"
.venv\Scripts\python.exe cloud\tests\admin\smoke.py   # 期望 通过 67/67
```

## 现状（2026-12-28 POC 已验证）

- 登录、菜单分组、**13 张业务表列表页**全部 200（[tests/admin/smoke.py](../tests/admin/smoke.py)）；
- **类型转换器已补齐**（`converters.py`，§6.1b）：UUID/CITEXT 进搜索与表单、INET 等值过滤、JSONB 走 `JSONTextAreaField`；13 表 add/edit 白名单全开，add 表单 16/16、真实数据过滤+编辑 4/4、**POST 写入 JSONB→回读 list 往返** 通过 → smoke 40/40；
- **五角色 RBAC 已落地**（`roles.py` §6.2）：super_admin/ops/support/finance/developer 权限矩阵启动时幂等同步（只增不减）；`/license-key/` 仅超管导出验签公钥；support 可重置客户密码（一次性明文回显）；finance 完全不可见用量类视图；developer 为 P3 开放的**全业务只读 + 运营看板**角色（无任何写动作）。RBAC 越权用例 25/25，smoke 总计 **67/67**；
- 分组：运营数据 / 订阅与支付 / 授权与试用 / 系统；F.A.B. 自带的 User/Role/Permission/ViewMenu 视图可用；
- 数据接入方式：`modelviews.py` 从 PG **反射** schema v1（automap），schema 变更重启即跟随，零 ORM 手写；
- 身份双轨：`ab_user`（平台侧，F.A.B. AuthDB）与 `users`（客户侧租户成员）互不混淆。

## 设计决策

| 决策 | 理由 |
|---|---|
| 依赖集成，不 fork F.A.B. | 跟随上游持续迭代（pip 升级），避免分叉维护；BSD-3 许可干净 |
| `ab_*` 表不进 Alembic | 绑定 F.A.B. 版本结构会锁死升级；由 `fab_init.py` 用 migrator 建一次 |
| 应用运行连 `DATABASE_URL`（cloud_app，仅 DML） | 最小权限；后台不做 DDL |
| 默认端口 8099 | Windows 保留段含 8080–8083，8080 绑定报 WinError 10013 |
| 菜单分组 + 反射表 | 最快把既有 schema 变成可巡检界面，先验证"省工作量"是否成立 |

## 已知限制（P1 补）

1. **列级权限缺失**：F.A.B. 权限粒度是整视图×动作，无法只放行「重置密码」一列；support 的 users can_edit 覆盖 edit_columns 白名单内全部列（email/name/status）。
2. **developer 角色已开放（P3 收口）**：2026-12-31 起为全业务视图只读（`*` = can_list/can_show）+ `DashboardView` 只读看板；不含任何写动作、不含签名公钥页/BI 嵌入/品牌页。矩阵条目见 `roles.py` 的 `ROLE_MATRIX`/`SPECIAL_GRANTS`。
3. **后台写操作审计**：audit_logs 仅状态机/邀请码/License 侧在写，F.A.B. CRUD 未接审计信号（§6.5）。
4. **UI 颜值**：F.A.B. 自带模板偏传统。若白标/客户门户对视觉要求高，P3 再评估自建 React 前端（Refine/Ant Design Pro）+ 后台只做 API。

## 生产部署注意

- WSGI：`waitress-serve --host=127.0.0.1 --port=8099 cloud.admin.run:app`（勿用 Flask dev server）；
- 前置 Caddy/Nginx 反代 + HTTPS；`ADMIN_SECRET_KEY` 必须显式设置；
- 只监听回环/内网，暴露面由反代与防火墙控制。
