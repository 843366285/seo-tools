<#
本地模拟部署栈（无 Docker）：mock Superset(8088) + /v1 API(8070) + F.A.B. 后台(8099)。

用法：
  powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1
  powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1 -Stop
  powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1 -Status
  powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1 -Migrate   # 启动前 alembic upgrade head
  powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1 -Autostart    # 登记登录自启（HKCU Run 键，无需管理员）
  powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\run-local-stack.ps1 -NoAutostart   # 取消登录自启

访问入口（全部仅监听回环）：
  客户端 Web   http://127.0.0.1:5000      （本栈不含，需另跑仓库根 app.py）
  /v1 API      http://127.0.0.1:8070/v1/healthz
  管理后台     http://127.0.0.1:8099/
  本地 BI mock http://127.0.0.1:8088/healthz
#>
[CmdletBinding()]
param(
    [switch]$Stop,
    [switch]$Status,
    [switch]$Migrate,
    [switch]$Autostart,
    [switch]$NoAutostart,
    [int]$MockPort = 8088,
    [string]$Secret = "local-dev-superset-secret-key-0123456789abcdef"
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = (Resolve-Path (Join-Path $ScriptDir "..\..\..")).Path
$LogDir = Join-Path $Root "cloud\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# ---- 登录自启（HKCU Run 键；无管理员权限的等效手段） ---------------------------
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RunName = "CloudLocalStack"
# 注意：New-Item -Force 在键已存在时会连同其中所有值一起重建清空
# （2026-12-31 实测：既有的 CloudPgAutostart 与 CloudLocalStack 被抹掉），
# 必须仅在建键时调用，禁止对已有 Run 键使用 -Force。
if (-not (Test-Path $RunKey)) { New-Item -Path $RunKey | Out-Null }

function Test-Autostart {
    return [bool](Get-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue)
}

function Set-Autostart {
    $cmd = "powershell.exe -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    Set-ItemProperty -Path $RunKey -Name $RunName -Value $cmd
    Write-Host "已登记登录自启：$RunName -> $cmd"
}

function Remove-Autostart {
    Remove-ItemProperty -Path $RunKey -Name $RunName -ErrorAction SilentlyContinue
    Write-Host "已移除登录自启：$RunName"
}

# ---- 解释器解析：VIRTUAL_ENV > 仓库 .venv > PATH ---------------------------------
$Python = $null
$candidates = @()
if ($env:VIRTUAL_ENV) { $candidates += (Join-Path $env:VIRTUAL_ENV "Scripts\python.exe") }
$candidates += (Join-Path $Root ".venv\Scripts\python.exe")
foreach ($c in $candidates) {
    if ($c -and (Test-Path $c)) { $Python = $c; break }
}
if (-not $Python) {
    $Python = (Get-Command python -ErrorAction Stop).Source
}

$Parts = [ordered]@{
    "bi-mock" = @{ Args = @("-m", "cloud.deploy.superset.local.mock_server"); Url = "http://127.0.0.1:$MockPort/healthz" }
    "api"     = @{ Args = @("-m", "waitress", "--listen=127.0.0.1:8070", "--threads=8", "cloud.api.app:app"); Url = "http://127.0.0.1:8070/healthz" }
    "admin"   = @{ Args = @("-m", "waitress", "--listen=127.0.0.1:8099", "--threads=8", "cloud.admin.run:app"); Url = "http://127.0.0.1:8099/" }
}

function Get-Pid([string]$name) {
    $file = Join-Path $LogDir "$name.pid"
    if (-not (Test-Path $file)) { return $null }
    $pidValue = (Get-Content $file -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $pidValue) { return $null }
    try { return [int]$pidValue } catch { return $null }
}

function Test-Up([string]$url) {
    try {
        $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2
        return $r.StatusCode -lt 500
    } catch { return $false }
}

if ($NoAutostart) { Remove-Autostart; return }
if ($Autostart) { Set-Autostart; return }

if ($Status) {
    foreach ($name in $Parts.Keys) {
        $pidValue = Get-Pid $name
        $alive = $false
        if ($pidValue) { $alive = [bool](Get-Process -Id $pidValue -ErrorAction SilentlyContinue) }
        "{0,-8} pid={1,-6} alive={2}" -f $name, $(if ($pidValue) { $pidValue } else { "-" }), $alive
    }
    "autostart  registered={0}" -f (Test-Autostart)
    return
}

if ($Stop) {
    foreach ($name in $Parts.Keys) {
        $pidValue = Get-Pid $name
        if ($pidValue -and (Get-Process -Id $pidValue -ErrorAction SilentlyContinue)) {
            Stop-Process -Id $pidValue -Force -ErrorAction SilentlyContinue
            Write-Host "已停止 $name (pid=$pidValue)"
        } else {
            Write-Host "$name 未在运行"
        }
        Remove-Item (Join-Path $LogDir "$name.pid") -ErrorAction SilentlyContinue
    }
    return
}

# ---- 环境：mock 与后台共享同一密钥；SUPERSET_BASE_URL 指向 mock ------------------
$env:SUPERSET_SECRET_KEY = $Secret
$env:SUPERSET_BASE_URL = "http://127.0.0.1:$MockPort"

if ($Migrate) {
    Write-Host "迁移 -> alembic upgrade head"
    & $Python -m alembic -c cloud\alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw "alembic 迁移失败，退出码 $LASTEXITCODE" }
}

foreach ($name in $Parts.Keys) {
    $part = $Parts[$name]
    if (Test-Up $part.Url) {
        Write-Host "$name 已在运行（$($part.Url)），跳过"
        continue
    }
    $out = Join-Path $LogDir "$name.out.log"
    $err = Join-Path $LogDir "$name.err.log"
    $p = Start-Process -FilePath $Python `
        -ArgumentList $part.Args `
        -WorkingDirectory $Root `
        -RedirectStandardOutput $out `
        -RedirectStandardError $err `
        -WindowStyle Hidden -PassThru
    $p.Id | Set-Content (Join-Path $LogDir "$name.pid")
    Write-Host "启动 $name (pid=$($p.Id)) -> $out"
}

Write-Host "等待服务就绪..."
$deadline = (Get-Date).AddSeconds(30)
foreach ($name in $Parts.Keys) {
    $url = $Parts[$name].Url
    while ((Get-Date) -lt $deadline) {
        if (Test-Up $url) { break }
        Start-Sleep -Milliseconds 500
    }
    $state = if (Test-Up $url) { "OK" } else { "未就绪（看 $LogDir\$name.err.log）" }
    Write-Host ("{0,-8} {1}" -f $name, $state)
}

Write-Host ""
Write-Host "访问入口："
Write-Host "  客户端 Web   http://127.0.0.1:5000   （本栈不含，需另跑仓库根 app.py）"
Write-Host "  /v1 API      http://127.0.0.1:8070/v1/healthz"
Write-Host "  管理后台     http://127.0.0.1:8099/"
Write-Host "  本地 BI mock http://127.0.0.1:$MockPort/healthz"
Write-Host "停止：powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Stop"
