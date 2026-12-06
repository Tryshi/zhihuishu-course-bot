#Requires -Version 5.1
<#
.SYNOPSIS
    无人值守守护：检查浏览器 → 跑一轮刷课 → 按退出码决定等待还是停止。

.DESCRIPTION
    它自己判断四件事：
      1. 调试端口 9222 活着吗？没活就用 open_chrome.ps1 拉起来
      2. 跑 run.py 刷一轮（节律/配额/会话时长都由 config 里的 scheduler 控制）
      3. 退出码非 0 时区分原因：登录过期 / 风控熔断 / 连续失败，分别处理
      4. 日志追加到 logs\auto-YYYYMMDD.log

    完全不依赖任何外部 Agent —— 所有判断都在代码里。

.EXAMPLE
    .\auto.ps1                      # 单轮：检查 + 刷一轮就退出
    .\auto.ps1 -Loop                # 常驻：一直循环，直到配额用完或需要人工
    .\auto.ps1 -Loop -SleepMinutes 45
    .\auto.ps1 -DryRun              # 只检查环境，不刷课

.EXAMPLE
    # 每天 9:00 由计划任务拉起（自己注册，需管理员）
    schtasks /create /tn "coursebot" /sc daily /st 09:00 /tr "powershell -NoProfile -ExecutionPolicy Bypass -File \"$PWD\auto.ps1\" -Loop"
#>
[CmdletBinding()]
param(
    [string]$Config = 'configs\zhihuishu.yaml',
    [string]$Cdp = 'http://127.0.0.1:9222',
    [string]$ProfileName = 'zhihuishu',
    [switch]$Loop,
    [int]$SleepMinutes = 60,
    [int]$MaxRounds = 12,
    [int]$MaxRetries = 3,
    [switch]$DryRun,
    [switch]$WaitLogin,
    [string]$PythonExe = ''
)

$ErrorActionPreference = 'Continue'
# 独立进程的控制台默认是 GBK，会让 Python 的 UTF-8 输出变乱码
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
try { $OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$env:PYTHONIOENCODING = 'utf-8'

$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
Set-Location -LiteralPath $root

$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$logFile = Join-Path $logDir ("auto-{0}.log" -f (Get-Date -Format 'yyyyMMdd'))

function Log([string]$msg, [string]$color = 'Gray') {
    $line = "[{0}] {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg
    Write-Host $line -ForegroundColor $color
    Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
}

# ── Python ────────────────────────────────────────────────────────
$findPy = Join-Path $root 'tools\find_python.ps1'
if (Test-Path -LiteralPath $findPy) {
    . $findPy
} else {
    throw "缺少 $findPy，仓库不完整"
}

# ── 浏览器 ────────────────────────────────────────────────────────
function Test-Cdp {
    try {
        $v = Invoke-RestMethod "$Cdp/json/version" -TimeoutSec 2
        return [pscustomobject]@{ Ok = $true; Browser = $v.Browser }
    } catch {
        return [pscustomobject]@{ Ok = $false; Browser = '' }
    }
}

function Ensure-Browser {
    $st = Test-Cdp
    if ($st.Ok) {
        Log "浏览器在线：$($st.Browser)" 'DarkGray'
        return $true
    }
    Log '调试端口没响应，正在拉起 Chrome…' 'Yellow'
    $openScript = Join-Path $root 'tools\open_chrome.ps1'
    if (-not (Test-Path $openScript)) {
        Log "缺少 $openScript" 'Red'
        return $false
    }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $openScript -Port ([int]($Cdp -replace '\D', '')) -ProfileName $ProfileName | Out-Null
    Start-Sleep -Seconds 3
    $st = Test-Cdp
    if ($st.Ok) {
        Log "浏览器已就绪：$($st.Browser)" 'Green'
        return $true
    }
    Log '拉起失败（可能同 profile 的旧实例占着）' 'Red'
    return $false
}

# ── 主流程 ────────────────────────────────────────────────────────
$pyInfo = Find-CoursebotPython -Explicit $PythonExe
$py = $pyInfo.Path
Log "python = $py ($($pyInfo.Version))"
Log "config = $Config    cdp = $Cdp"

if (-not (Test-Path -LiteralPath $Config)) {
    Log "配置不存在：$Config" 'Red'
    exit 2
}

if ($DryRun) {
    $st = Test-Cdp
    Log ("DryRun: 端口 {0}" -f $(if ($st.Ok) { 'OK' } else { 'DOWN' }))
    & $py -c "from coursebot.config import Config; c=Config.load(r'$Config'); print('config ok, pending placeholders:', c.pending_placeholders())"
    exit 0
}

$round = 0
$retry = 0

while ($true) {
    $round++
    Log "──── 第 $round 轮 ────" 'Cyan'

    if (-not (Ensure-Browser)) {
        Log '浏览器不可用，结束' 'Red'
        exit 3
    }

    # 登录态检查：过期就在这里等你扫码，而不是整个流程失败退出
    if ($WaitLogin) {
        & $py 'tools\doctor.py' '--cdp' $Cdp '--config' $Config *> $null
        if ($LASTEXITCODE -ne 0) {
            Log '需要登录：请在浏览器窗口里扫码（最多等 30 分钟）' 'Yellow'
            & $py 'tools\bootstrap.py' '--cdp' $Cdp '--profile' $ProfileName `
                  '--login-timeout' '1800' '--player-timeout' '1800' 2>&1 |
                Where-Object { $_ -match '\[boot\]' } |
                ForEach-Object { Log "  $_" 'DarkGray' }
            if ($LASTEXITCODE -ne 0) {
                Log '登录等待超时，结束' 'Red'
                exit 4
            }
            Log '登录完成，继续' 'Green'
        }
    }

    & $py 'run.py' '--config' $Config '--cdp' $Cdp '--no-jitter' 2>&1 |
        ForEach-Object { Write-Host $_; Add-Content -LiteralPath $logFile -Value $_ -Encoding UTF8 }
    $rc = $LASTEXITCODE
    Log "run.py 退出码 = $rc"

    switch ($rc) {
        0 {
            $retry = 0
            Log '本轮结束（完成 / 配额用尽 / 时段结束）' 'Green'
        }
        4 {
            Log '需要重新登录：请在浏览器里扫码，然后重跑本脚本' 'Yellow'
            exit 4
        }
        5 {
            Log '风控命中（guard 熔断），已停机。该 profile 可能被标记，建议换时间/换账号' 'Red'
            exit 5
        }
        6 {
            Log '连续失败超阈值，多半是页面结构变了：重跑 tools\probe.py 校准选择器' 'Red'
            exit 6
        }
        default {
            $retry++
            Log "非预期退出码 $rc（第 $retry 次）" 'Yellow'
            if ($retry -ge $MaxRetries) {
                Log '重试次数用尽，结束' 'Red'
                exit $rc
            }
        }
    }

    if (-not $Loop) { break }
    if ($round -ge $MaxRounds) {
        Log "达到最大轮数 $MaxRounds，结束" 'DarkGray'
        break
    }

    Log "等待 $SleepMinutes 分钟后进入下一轮" 'DarkGray'
    Start-Sleep -Seconds ($SleepMinutes * 60)
}

Log '全部结束' 'Cyan'
exit 0
