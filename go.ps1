#Requires -Version 5.1
<#
.SYNOPSIS
    一键入口：装依赖 → 开浏览器 → 等你登录 → 体检 → 试跑一节 →（可选）无人值守。

.DESCRIPTION
    给「不想看文档、只想能用」的人。全程只需要在浏览器里扫一次码。

      1. 找 Python
      2. 缺依赖就装（playwright / patchright / chrome）
      3. 浏览器没开就开（独立进程，脚本退出不影响）
      4. 等你登录 + 进入课程播放页
      5. 体检（目录 / 播放器 / 验证码）
      6. 试跑一节，确认真的能播完
      7. -Loop 则接着无人值守

.EXAMPLE
    .\go.ps1
    走完第 1-6 步就停，适合第一次用

.EXAMPLE
    .\go.ps1 -Loop
    走完自动进入无人值守

.EXAMPLE
    .\go.ps1 -Check
    只做检查（第 1-5 步），不播放任何视频

.EXAMPLE
    .\go.ps1 -Shortcut
    在桌面放一个快捷方式，以后双击即可
#>
[CmdletBinding()]
param(
    [string]$Config = 'configs\zhihuishu.yaml',
    [string]$ProfileName = 'zhihuishu',
    [string]$Cdp = 'http://127.0.0.1:9222',
    [string]$PythonExe = '',
    [switch]$Check,
    [switch]$Loop,
    [switch]$Shortcut,
    [switch]$SkipInstall
)

$ErrorActionPreference = 'Continue'
# 独立进程的控制台默认是 GBK，会让 Python 的 UTF-8 输出变乱码
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
try { $OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$env:PYTHONIOENCODING = 'utf-8'

$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
Set-Location -LiteralPath $root

function Step([int]$n, [string]$title) {
    Write-Host ''
    Write-Host "── [$n/7] $title " -ForegroundColor Cyan -NoNewline
    Write-Host ("─" * [Math]::Max(0, 46 - $title.Length)) -ForegroundColor DarkGray
}
function Say([string]$msg, [string]$color = 'Gray') { Write-Host "   $msg" -ForegroundColor $color }
function Die([string]$msg, [string]$hint = '') {
    Say $msg 'Red'
    if ($hint) { Say "→ $hint" 'Yellow' }
    exit 1
}

Write-Host ''
Write-Host '  coursebot  一键启动' -ForegroundColor White
Write-Host '  ─────────────────────────────' -ForegroundColor DarkGray

# ── 1. Python ─────────────────────────────────────────────────────
Step 1 '定位 Python'
$findPy = Join-Path $root 'tools\find_python.ps1'
if (-not (Test-Path $findPy)) { Die '仓库不完整：缺少 tools\find_python.ps1' }
. $findPy
try {
    $pyInfo = Find-CoursebotPython -Explicit $PythonExe
} catch {
    Die $_.Exception.Message '装个 Python 3.9+ 再来，或用 -PythonExe 指定路径'
}
$py = $pyInfo.Path
Say "$py  (v$($pyInfo.Version))" 'DarkGray'

# ── 2. 依赖 ───────────────────────────────────────────────────────
Step 2 '检查浏览器驱动'
$hasPw = $false
& $py -c "import playwright" 2>$null
if ($LASTEXITCODE -eq 0) { $hasPw = $true }

if ($hasPw) {
    Say 'playwright 已安装' 'DarkGray'
} elseif ($SkipInstall) {
    Die '缺少 playwright，但指定了 -SkipInstall'
} else {
    Say '首次运行，正在安装浏览器驱动（约 300MB，可能要几分钟）…' 'Yellow'
    & $py -m pip install --upgrade playwright patchright
    if ($LASTEXITCODE -ne 0) { Die 'pip 安装失败' '检查网络，或手动执行: python -m pip install playwright patchright' }
    & $py -m playwright install chrome
    if ($LASTEXITCODE -ne 0) { Die 'playwright install chrome 失败' '手动执行: python -m playwright install chrome' }
    Say '安装完成' 'Green'
}

# ── 3. 浏览器 ─────────────────────────────────────────────────────
Step 3 '准备浏览器'
function Test-Cdp([string]$endpoint) {
    try { $v = Invoke-RestMethod "$endpoint/json/version" -TimeoutSec 2; return $v.Browser } catch { return $null }
}
$browser = Test-Cdp $Cdp
if ($browser) {
    Say "已就绪：$browser" 'DarkGray'
} else {
    Say '正在启动独立 Chrome…'
    $open = Join-Path $root 'tools\open_chrome.ps1'
    if (-not (Test-Path $open)) { Die '缺少 tools\open_chrome.ps1' }
    $port = 9222
    if ($Cdp -match '(\d+)') { $port = [int]$Matches[1] }
    & powershell -NoProfile -ExecutionPolicy Bypass -File $open -Port $port -ProfileName $ProfileName | Out-Null
    Start-Sleep -Seconds 2
    $browser = Test-Cdp $Cdp
    if (-not $browser) { Die 'Chrome 启动失败' '常见原因：已有同 profile 的 Chrome 在跑。执行 .\tools\open_chrome.ps1 -Kill' }
    Say "已就绪：$browser" 'Green'
}

# ── 4. 登录 + 进入课程 ────────────────────────────────────────────
Step 4 '等你登录并进入课程'
Say '浏览器里如果还没登录：扫码登录' 'Yellow'
Say '登录后点进要刷的课，展开章节目录，点开第一节视频' 'Yellow'
Say '（我在等你，做完自动继续，不需要回来按键）' 'DarkGray'
& $py 'tools\bootstrap.py' '--cdp' $Cdp '--profile' $ProfileName '--login-timeout' '1800' '--player-timeout' '1800' 2>&1 |
    Where-Object { $_ -match '\[boot\]' } |
    ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
if ($LASTEXITCODE -ne 0) {
    Die '没等到播放页' '确认课程页里有视频；或者手动点开第一节再重跑本脚本'
}

# ── 5. 体检 ───────────────────────────────────────────────────────
Step 5 '体检'
& $py 'tools\doctor.py' '--cdp' $Cdp '--config' $Config
if ($LASTEXITCODE -ne 0) {
    Say ''
    Say '体检没过。按上面的 → 提示处理，然后重跑 .\go.ps1' 'Yellow'
    Say '如果提示「没找到目录行」，多半是平台改版了，重抓一次选择器：' 'Yellow'
    Say '   python tools\probe.py --cdp ' + $Cdp + ' --auto' 'DarkGray'
    exit 4
}

if ($Check) {
    Say ''
    Say '体检通过（-Check 模式，未播放）' 'Green'
    exit 0
}

# ── 6. 试跑一节 ───────────────────────────────────────────────────
Step 6 '试跑一节（验证真的能播完）'
& $py 'run.py' '--config' $Config '--cdp' $Cdp '--once' '--no-jitter' 2>&1 |
    ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
if ($LASTEXITCODE -ne 0) {
    Die '试跑失败' '看 data\<账号>\events.jsonl 里最后一条 task_failed 的原因'
}
Say '这一节跑通了' 'Green'

# ── 7. 继续 ───────────────────────────────────────────────────────
Step 7 '接下来'
if ($Loop) {
    Say '进入无人值守（Ctrl+C 可中断）' 'Cyan'
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'auto.ps1') -Config $Config -Cdp $Cdp -ProfileName $ProfileName -Loop -WaitLogin
} else {
    Say '想继续刷，二选一：' 'White'
    Say '   持续跑：  .\auto.ps1 -Loop' 'Gray'
    Say '   只跑一轮：.\auto.ps1' 'Gray'
    Say '' 
    Say '想以后双击就能用：.\go.ps1 -Shortcut' 'DarkGray'
}

if ($Shortcut) {
    $sh = New-Object -ComObject WScript.Shell
    $target = Join-Path ([Environment]::GetFolderPath('Desktop')) 'coursebot.lnk'
    $lnk = $sh.CreateShortcut($target)
    $lnk.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -NoExit -File `"$root\go.ps1`""
    $lnk.WorkingDirectory = $root
    $lnk.IconLocation = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe,0"
    $lnk.Description = 'coursebot 一键启动'
    $lnk.Save()
    Say ''
    Say "桌面快捷方式已创建：$target" 'Green'
}
