#Requires -Version 5.1
<#
.SYNOPSIS
    coursebot 启动器：自动定位 Python、切到工程目录、按参数执行。

.DESCRIPTION
    不用记任何路径。双击 coursebot.lnk，或者在 PowerShell 里 .\start.ps1。
    Python 查找顺序：-PythonExe 参数 → $env:CB_PYTHON → PATH 上的 python
    → py 启动器 → 常见安装目录（含 Anaconda / Miniconda）。

.EXAMPLE
    .\start.ps1
    自检 + 模拟全流程（默认行为）

.EXAMPLE
    .\start.ps1 -SelfTest
    只跑 28 项接线自检

.EXAMPLE
    .\start.ps1 -Simulate -Once
    模拟模式只跑一个任务

.EXAMPLE
    .\start.ps1 -Real
    真实模式（缺 config.yaml 会自动从模板生成）

.EXAMPLE
    .\start.ps1 -Install
    安装浏览器驱动：playwright + patchright + chrome
#>
[CmdletBinding()]
param(
    [switch]$SelfTest,
    [switch]$Simulate,
    [switch]$Real,
    [switch]$Install,
    [switch]$RecreateConfig,
    [switch]$Once,
    [switch]$Headless,
    [int]$MaxTasks = 0,
    [double]$Speed = 0,
    [string]$Config = 'config.yaml',
    [string]$PythonExe = '',
    [string]$Cdp = ''
)

$ErrorActionPreference = 'Continue'
# 独立进程的控制台默认是 GBK，会让 Python 的 UTF-8 输出变乱码
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
try { $OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
   # PS5.1 下原生命令写 stderr 不该直接终止脚本
$env:PYTHONIOENCODING = 'utf-8'
Set-Location -LiteralPath $PSScriptRoot

# ────────────────────────── Python 定位 ──────────────────────────
$findPy = Join-Path $PSScriptRoot 'tools\find_python.ps1'
if (Test-Path -LiteralPath $findPy) {
    . $findPy
} else {
    throw "缺少 $findPy，仓库不完整"
}

$py = Find-CoursebotPython -Explicit $PythonExe
Write-Host ''
Write-Host "  python   $($py.Path)" -ForegroundColor DarkGray
Write-Host "  版本     $($py.Version)" -ForegroundColor DarkGray
Write-Host "  工作目录 $PSScriptRoot" -ForegroundColor DarkGray
Write-Host ''

# ────────────────────────── 依赖安装 ──────────────────────────
if ($Install) {
    Write-Host '[install] pip install playwright patchright' -ForegroundColor Cyan
    & $py.Path -m pip install --upgrade playwright patchright
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host '[install] playwright install chrome' -ForegroundColor Cyan
    & $py.Path -m playwright install chrome
    exit $LASTEXITCODE
}

# ────────────────────────── 配置准备 ──────────────────────────
if ($Real -or $RecreateConfig) {
    if ($RecreateConfig -or -not (Test-Path -LiteralPath $Config)) {
        if (Test-Path -LiteralPath 'config.example.yaml') {
            Copy-Item -LiteralPath 'config.example.yaml' -Destination $Config -Force
            Write-Host "[init] 已从模板生成 $Config" -ForegroundColor Yellow
            Write-Host '       记得改 target_url / course_url / account_id / selectors' -ForegroundColor Yellow
        }
    }
}

# ────────────────────────── 执行模式 ──────────────────────────
$runSelf = $SelfTest
$runSim = $Simulate
if (-not $SelfTest -and -not $Simulate -and -not $Real) {
    $runSelf = $true
    $runSim = $true
}

$common = @()
if ($Once) { $common += '--once' }
if ($MaxTasks -gt 0) { $common += @('--max-tasks', "$MaxTasks") }
if ($Speed -gt 0) { $common += @('--speed', "$Speed") }

$fail = 0

if ($runSelf) {
    Write-Host '── 自检 ──────────────────────────────────' -ForegroundColor Cyan
    & $py.Path 'selftest.py'
    if ($LASTEXITCODE -ne 0) { $fail++ }
}

if ($runSim) {
    Write-Host '── 模拟模式 ──────────────────────────────' -ForegroundColor Cyan
    & $py.Path 'run.py' '--simulate' '--config' 'config.example.yaml' @common
    if ($LASTEXITCODE -ne 0) { $fail++ }
}

if ($Real) {
    Write-Host '── 真实模式 ──────────────────────────────' -ForegroundColor Cyan
    $realArgs = @('run.py', '--config', $Config) + $common
    if ($Headless) { $realArgs += '--headless' }
    if ($Cdp) { $realArgs += @('--cdp', $Cdp) }
    & $py.Path @realArgs
    if ($LASTEXITCODE -ne 0) { $fail++ }
}

# ────────────────────────── 收尾 ──────────────────────────
Write-Host ''
if ($fail -eq 0) {
    Write-Host '  全部完成，退出码 0' -ForegroundColor Green
    Write-Host "  产物：$PSScriptRoot\data\" -ForegroundColor DarkGray
} else {
    Write-Host "  $fail 个阶段返回非零，看上面对应输出" -ForegroundColor Red
}
exit $fail
