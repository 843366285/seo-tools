<#
.SYNOPSIS
    计划任务前置守卫：确保本机 PostgreSQL 就绪后再执行被调度的脚本。

.DESCRIPTION
    本机 PG 是 zip 发行版手动实例（D:\pg），机器重启后不会自启，历史上导致
    Cloud* 计划任务补跑 Result=1（脚本本身没坏）。此守卫先 pg_isready，
    未运行则用 pg_ctl start 拉起，再执行目标任务并透传其退出码。

    也可不传 -Script：此时只确保 PG 就绪后退出 0（供「登录自启」任务 CloudPgAutostart 用）。

    由 register-tasks.ps1 默认包装调用，也可单独运行：

.EXAMPLE
    powershell -NoProfile -ExecutionPolicy Bypass -File ensure-pg.ps1 `
        -Script cloud\scripts\aggregate_daily.py -ExtraArgs "--recheck-days 3"

.NOTES
    - PgBin/PgData 可用环境变量 PG_BIN / PGDATA 覆盖；ExtraArgs 按空白切分
      （现有任务参数无空格值，足够）；不要在此脚本里写业务逻辑。
#>
[CmdletBinding()]
param(
    [string]$Script = "",
    [string]$ExtraArgs = "",
    [string]$Python = "",
    [string]$PgBin = "",
    [string]$PgData = ""
)

$ErrorActionPreference = 'Stop'

$scriptPath = $PSCommandPath
if (-not $scriptPath) { $scriptPath = $MyInvocation.MyCommand.Path }
# 文件在 <repo>\cloud\deploy\windows\：先取所在目录再上溯三级才是仓库根
$scriptDir = Split-Path -Parent $scriptPath
$Root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $scriptDir))

if (-not $PgBin) {
    $PgBin = [Environment]::GetEnvironmentVariable('PG_BIN')
    if (-not $PgBin) { $PgBin = 'D:\pg\pgsql\pgsql\bin' }
}
if (-not $PgData) {
    $PgData = [Environment]::GetEnvironmentVariable('PGDATA')
    if (-not $PgData) { $PgData = 'D:\pg\data' }
}

$isready = Join-Path $PgBin 'pg_isready.exe'
$pgctl = Join-Path $PgBin 'pg_ctl.exe'
$log = Join-Path $Root 'cloud\logs\pg-start.log'

function Test-PgReady {
    & $isready -h 127.0.0.1 -p 5432 -t 3 *> $null
    return ($LASTEXITCODE -eq 0)
}

if (-not (Test-PgReady)) {
    if (-not (Test-Path $pgctl)) { throw "找不到 pg_ctl.exe：$pgctl" }
    Write-Host '[ensure-pg] PostgreSQL 未运行，执行 pg_ctl start ...'
    & $pgctl start -D $PgData -l $log
    if ($LASTEXITCODE -ne 0) { throw "pg_ctl start 退出码 $LASTEXITCODE（日志 $log）" }
    $deadline = (Get-Date).AddSeconds(30)
    while (-not (Test-PgReady)) {
        if ((Get-Date) -gt $deadline) { throw 'PostgreSQL 启动超时（30s）' }
        Start-Sleep -Seconds 1
    }
}
if (-not $Script) {
    # 无目标任务：仅确保 PG 就绪即退出（供「登录自启」任务 CloudPgAutostart 使用）
    Write-Host '[ensure-pg] PostgreSQL 已就绪（无目标任务，退出 0）'
    exit 0
}
if (-not $Python) { $Python = Join-Path $Root '.venv\Scripts\python.exe' }
if (-not (Test-Path $Python)) { throw "找不到 Python：$Python" }
Write-Host '[ensure-pg] PostgreSQL 就绪，执行任务'
$extra = @()
if ($ExtraArgs.Trim()) { $extra = $ExtraArgs.Trim() -split '\s+' }
& $Python (Join-Path $Root $Script) @extra
exit $LASTEXITCODE
