# 总后台部署打包（清单 §10.1）

两种形态，同一套代码与契约：

| 形态 | 组成 | 适用 |
|---|---|---|
| **容器** | `Dockerfile` + `docker-compose.yml` + `Caddyfile`（pg + migrate + init + api + admin + caddy） | 任意 Linux 云主机 / WSL2，云中立 |
| **Windows 裸机** | `windows\run-api.bat`、`run-admin.bat`（waitress-serve，仅回环）+ `register-tasks.ps1`（任务计划三件套） | Windows Server / 单机 |

生产入口统一走 waitress（依赖已在 `cloud/requirements.txt`）：

```powershell
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8070 cloud.api.app:app    # /v1 API
.venv\Scripts\waitress-serve.exe --listen=127.0.0.1:8099 cloud.admin.run:app  # F.A.B. 后台
```

> 只监听回环；对外暴露一律经反代（Caddy / nginx / 云 LB）并开 HTTPS。

## 容器形态：首次上线步骤

```bash
cd cloud/deploy
cp ../.env.example .env            # 填 POSTGRES_* / APP_* / MIGRATOR_* / ADMIN_* / LICENSE_SIGNING_KEY
docker compose up -d db
docker compose run --rm migrate    # Alembic 建表（migrator 账号）
docker compose run --rm init       # ab_* 元数据 + 平台管理员（首次一次即可）
docker compose up -d api admin caddy
```

校验：`curl https://<API_HOST>/healthz` → `{"ok": true}`；浏览器开 `<ADMIN_HOST>` 登录后台。
最小权限账号（cloud_app 仅 DML / cloud_migrator DDL）的建号 SQL 见 `../README.md#数据库账号最小权限`。

回滚：`docker compose down` 后旧镜像 tag 直接重新部署；数据库回滚用 `../backups/` 的 dump
（`backup_restore_check.py` 产出）或对象存储上的历史备份（§10.3 接入后）。

## Windows 裸机形态：注册任务计划（权限随环境，脚本自动降级）

```powershell
# 预览（不实际注册）
powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\register-tasks.ps1 -WhatIf
# 正式注册（错峰：分区维护 01:30 → 聚合 02:00 → 备份 03:00 → 域名 04:00）
powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\register-tasks.ps1
#    -NoEnsurePg      关闭「先拉起 PG 再执行」的包装（默认开启，见下）
#    -SkipAutostart   不装 PG 登录自启（默认安装，见下）
```

> 该脚本会写入 `CloudPartitionMaintenance` / `CloudAggregateDaily` /
> `CloudBackupRestoreCheck` / `CloudDomainCheck`（04:00，批量校验未 verified 的自定义域名并回写状态）
> 四个每日任务，外加 `CloudPgAutostart` 登录自启项。
> **权限口径（2026-12-31 复测修正）**：任务计划权限按**单个任务的 ACL**而定，不能一刀切——
> 本机标准用户实测**可以**新建/删除/覆盖自己创建的普通 daily/once 任务；但**不能**覆盖或删除
> 早期经提权注册的遗留任务（三件套），也**不能**创建 `ONLOGON` 触发任务。脚本因此不假设统一权限：
> `-Force` 刷新 + 失败告警并保留原任务；建不了打印警告后继续。
> 由于三件套旧动作无权重载，另在 **Python 侧加 `scripts/pg_ready.py` 就绪守卫**兜底
> （仅 Windows：`pg_isready`→未运行 `pg_ctl start -w`→复查；非 Windows/无二进制返回 False 不抛错），
> 已接入 `partition_maintenance`/`aggregate_daily`/`backup_restore_check`/`check_custom_domain`
> 入口——停库实测守卫 5.1s 拉起、脚本 `--dry-run` 5.5s 自动拉起并 rc=0。
>
> **PG 前置守卫**：每日任务默认经 `ensure-pg.ps1` 包装（`-NoEnsurePg` 关），先 `pg_isready`、
> 未运行则 `pg_ctl start` 再执行任务——本机 zip 版 PG 不自启，曾在机器重启后导致补跑 Result=1。
> 实测停库状态下 wrapper 自动拉起并成功执行（退出码 0）。
>
> **PG 登录自启（批次 K）**：`CloudPgAutostart` 优先注册为「登录触发」计划任务；
> 当前用户无权创建任务时自动**回退 HKCU Run 键**
> （`HKCU:\Software\Microsoft\Windows\CurrentVersion\Run` → `CloudPgAutostart`），
> 登录即以隐藏窗口执行 `ensure-pg.ps1`（无 `-Script` = 只确保 PG 就绪后退出 0），
> 等效于用户级自启。停库→模拟登录命令实测：PG 自动拉起、退出码 0。
> 更彻底的常驻方案仍是把 PG 注册为系统服务（需管理员）。

## 对象存储与巡检（§10.3 / §10.4）

归档与备份落本地卷（`cloud/archive/`、`cloud/backups/`）之外，可同步上传对象存储：

```powershell
# 先传后删：归档上传成功才 DROP 分区；上传失败保留本地文件与表
cloud\scripts\partition_maintenance.py --upload
cloud\scripts\backup_restore_check.py --upload            # dump 同步到 backups/<文件名>
# 本地副本保留期（默认 30 天；0=不清理）；对象存储侧用桶生命周期策略
cloud\scripts\partition_maintenance.py --archive-keep-days 30
cloud\scripts\backup_restore_check.py --backup-keep-days 30
```

后端由 `STORAGE_BACKEND` 选择：`local`（默认，根目录 `STORAGE_LOCAL_ROOT`）或 `s3`
（`STORAGE_S3_ENDPOINT/BUCKET/PREFIX` + 标准 `AWS_*` 凭证；boto3 为可选依赖
`cloud/storage/requirements.txt`）。

巡检（失败项决定退出码，可推 IM）：

```powershell
cloud\scripts\health_report.py --api-base http://127.0.0.1:8070                 # 十二项检查（含时钟漂移/登录自启）
cloud\scripts\health_report.py --deep --webhook https://ops.example.com/hook  # +聚合差异重算并推送
```

## 已知边界

- S3 后端未对真实桶实测（本机无 docker/无桶）；接口已按 boto3 标准客户端封装，
  切换时只需环境变量。
- 容器编排未在本机实测构建（当前开发机无 Docker 守护进程）；配置文件已按
  compose 规范编写，首次上云前建议在目标环境 `docker compose config` 校验。
- Caddy 域名（`API_HOST`/`ADMIN_HOST`）部署前必须替换为真实域名。
