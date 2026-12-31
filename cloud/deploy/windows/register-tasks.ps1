<#
.SYNOPSIS
    注册总后台任务计划（§10.2 Windows 变体）：分区维护 / 每日聚合 / 备份演练 /
    域名校验四项 + PG 登录自启一项；另可选注册 API 与后台两个常驻服务任务。

.DESCRIPTION
    - 默认会尝试注册；**非管理员时会以当前用户身份注册**（仅该用户登录时运行），
      打印黄色警告。若需「无论登录与否都运行」的 SYSTEM 任务，仍需管理员提权。
    - 任务动作默认经 ensure-pg.ps1 包装：先 pg_isready，未运行则 pg_ctl start，
      避免机器重启后 PG 未自启导致补跑全部 Result=1（可用 -NoEnsurePg 关闭）。
    - CloudPgAutostart：登录触发（-SkipAutostart 可关），调 ensure-pg.ps1 且不带
      -Script——只把 zip 版 PG 拉起来即退出，补齐「任务仅登录时运行」形态下的自启缺口。
    - 服务账号：建议专用账号运行（环境变量从 cloud\.env 读取，脚本内已 cd 到仓库根）。
    - 默认时间：分区维护 01:30、聚合 02:00、备份 03:00（错峰）。
    - 日志：cloud\logs\<任务名>.log（需先建目录）。
    - 告警：见 cloud\scripts\health_report.py（§10.4），可用 -Webhook 配到 IM。

.EXAMPLE
    # 预览（不实际注册；仍需管理员检查语法）
    powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\register-tasks.ps1 -WhatIf
    # 正式注册（管理员 PowerShell）
    powershell -ExecutionPolicy Bypass -File cloud\deploy\windows\register-tasks.ps1
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Root = "",
    [string]$Python = "",
    [string]$LogDir = "",
    [switch]$NoEnsurePg = $false,
    [switch]$SkipAutostart = $false
)

# windows → deploy → cloud → 仓库根；在脚本体内解析（Windows PowerShell 5.1 的
# param 默认值阶段 $PSScriptRoot/$MyInvocation.MyCommand.Path 均为空，会报 Split-Path 空参）。
if (-not $Root) {
    $scriptPath = $PSCommandPath
    if (-not $scriptPath) { $scriptPath = $MyInvocation.MyCommand.Path }
    $Root = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $scriptPath))
}
if (-not $Python) { $Python = Join-Path $Root ".venv\Scripts\python.exe" }
if (-not $LogDir) { $LogDir = Join-Path $Root "cloud\logs" }
$ScriptDir = Split-Path -Parent $PSCommandPath
if (-not $ScriptDir) { $ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path }
$Wrapper = Join-Path $ScriptDir 'ensure-pg.ps1'

$ErrorActionPreference = 'Stop'
$admin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()
         ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    # 本机实测（2026-12-31 复测）：当前标准用户既可新建也可覆盖「当前用户身份、
    # 仅登录时运行」的任务；仍提示与 SYSTEM/常驻任务的差异。
    Write-Host '[提示] 非管理员运行：任务将以当前用户身份注册，仅在该用户登录时触发；' -ForegroundColor Yellow
    Write-Host '       如需「无论登录与否都运行」的 SYSTEM/常驻任务，请在管理员 PowerShell 执行。' -ForegroundColor Yellow
}
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

function Add-Task([string]$Name, [string]$Script, [string]$ExtraArgs, [string]$At) {
    # 覆盖语义：既存任务也用 -Force 刷新为 ensure-pg 包装动作（2026-12-31 实测当前
    # 用户可覆盖）；若目标机 ACL 拒绝写入，则告警并保留原任务，不阻断其余任务。
    $exists = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if (($NoEnsurePg -eq $false) -and (Test-Path $Wrapper)) {
        # 包装动作：powershell -> ensure-pg.ps1 -> python 目标任务
        $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $arg = "-NoProfile -ExecutionPolicy Bypass -File `"$Wrapper`" `-Script `"$Script`" `-ExtraArgs `"$ExtraArgs`""
        $action = New-ScheduledTaskAction -Execute $psExe -Argument $arg `
            -WorkingDirectory $Root
    } else {
        # 参数整体加引号：脚本路径含空格时仍作为单个参数传递（原内联反引号写法解析错误）
        $arg = "`"$Root\$Script`" $ExtraArgs".Trim()
        $action = New-ScheduledTaskAction -Execute $Python -Argument $arg `
            -WorkingDirectory $Root
    }
    $trig    = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 5)
    if ($PSCmdlet.ShouldProcess($Name, '注册任务计划')) {
        try {
            Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trig `
                -Settings $settings -Force -ErrorAction Stop | Out-Null
            if ($exists) {
                Write-Host "[OK] $Name 已更新（$At，$Script，ensure-pg 包装）"
            } else {
                Write-Host "[OK] $Name 已注册（$At，$Script）"
            }
        } catch {
            if ($exists) {
                Write-Host "[跳过] $Name 已存在且无权覆盖（$($_.Exception.Message)），保留原任务" -ForegroundColor Yellow
            } else {
                throw
            }
        }
    } else {
        Write-Host "[WhatIf] 将注册 $Name（$At，$Script）"
    }
}

# 三件套（运维链路，调度时间错峰保证先后）
Add-Task 'CloudPartitionMaintenance' 'cloud\scripts\partition_maintenance.py' ''       '01:30'
Add-Task 'CloudAggregateDaily'       'cloud\scripts\aggregate_daily.py' '--recheck-days 3' '02:00'
Add-Task 'CloudBackupRestoreCheck'   'cloud\scripts\backup_restore_check.py' ''  '03:00'

# §6.6 域名校验：扫描所有未 verified 的自定义域名并回写状态（审计 actor=scheduled-domain-check）
Add-Task 'CloudDomainCheck'          'cloud\scripts\check_custom_domain.py' '--all-pending' '04:00'

# PG 登录自启：本机 zip 版 PG 不自启，任务又只在登录时运行——登录即拉起。
# 优先注册「登录触发」计划任务；若创建被拒（ACL 因环境而异），自动回退到 HKCU Run 键
# （当前用户可写，等效于用户级登录自启）。
function Install-PgAutostartRunKey {
    $runPath = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
    $val = 'powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "' + $Wrapper + '"'
    Set-ItemProperty -Path $runPath -Name 'CloudPgAutostart' -Value $val -Type String
    Write-Host '[OK] CloudPgAutostart 已写入 HKCU Run 键（登录自启，ensure-pg 守卫）'
}

function Add-LogonTask([string]$Name) {
    $exists = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($exists -and -not $admin) {
        Write-Host "[跳过] $Name 已存在；非管理员不能覆盖，保留原任务"
        return
    }
    $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $arg = "-NoProfile -ExecutionPolicy Bypass -File `"$Wrapper`" -Script `"`""
    $action = New-ScheduledTaskAction -Execute $psExe -Argument $arg -WorkingDirectory $Root
    $trig = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    try {
        if ($PSCmdlet.ShouldProcess($Name, '注册任务计划')) {
            Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trig `
                -Settings $settings -Description '确保 zip 版 PostgreSQL 就绪（ensure-pg.ps1 无目标任务模式）' -Force | Out-Null
            Write-Host "[OK] $Name 已注册（登录触发，ensure-pg 守卫）"
        } else {
            Write-Host "[WhatIf] 将注册 $Name（登录触发，ensure-pg 守卫）"
        }
    } catch {
        if ($admin) { throw }
        Write-Host '[警告] 计划任务创建被拒（当前用户无权创建任务），回退 HKCU Run 键 ...' -ForegroundColor Yellow
        if ($PSCmdlet.ShouldProcess('CloudPgAutostart', '写入 HKCU Run 键')) {
            Install-PgAutostartRunKey
        } else {
            Write-Host '[WhatIf] 将写入 CloudPgAutostart 到 HKCU Run 键'
        }
    }
}
if (-not $SkipAutostart) { Add-LogonTask 'CloudPgAutostart' }

Write-Host ''
Write-Host '提示：API/后台常驻服务建议用 nssm 或 AlwaysUp 包装 run-api.bat / run-admin.bat；'
Write-Host '      任务计划也可注册（-Action 指向 .bat），但崩溃自启能力弱于服务管理器。'
