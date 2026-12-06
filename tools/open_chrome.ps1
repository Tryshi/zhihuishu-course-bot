#Requires -Version 5.1
<#
.SYNOPSIS
    用一个独立的 Chrome 实例打开智慧树，并开启调试端口 9222。

.DESCRIPTION
    浏览器进程独立于任何 Python 脚本，脚本退出/出错都不会把它关掉。
    之后 probe.py 或 run.py 用 --cdp http://127.0.0.1:9222 附着上去即可。
    登录态存在 profiles\<ProfileName>\，与脚本 launch 模式共用同一份数据。

.EXAMPLE
    .\tools\open_chrome.ps1

.EXAMPLE
    .\tools\open_chrome.ps1 -Port 9222 -ProfileName zhihuishu -Url https://passport.zhihuishu.com/login

.EXAMPLE
    .\tools\open_chrome.ps1 -Kill      # 先关掉同 profile 的旧实例再重开
#>
[CmdletBinding()]
param(
    [int]$Port = 9222,
    [string]$ProfileName = 'zhihuishu',
    [string]$Url = 'https://passport.zhihuishu.com/login',
    [switch]$Kill
)

$ErrorActionPreference = 'Continue'

$scriptDir = $PSScriptRoot
if (-not $scriptDir) { $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path }
$root = Split-Path -Parent $scriptDir
$profilesRoot = Join-Path $root 'profiles'
$udd = Join-Path $profilesRoot $ProfileName

New-Item -ItemType Directory -Force -Path $udd | Out-Null

$chromeCands = @(
    (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe'),
    (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe')
) | Where-Object { $_ -and (Test-Path -LiteralPath $_) }

if (-not $chromeCands) {
    Write-Host '找不到 chrome.exe。装一个 Chrome，或用 .\start.ps1 -Install 装 chromium。' -ForegroundColor Red
    exit 2
}
$chrome = @($chromeCands)[0]

# 同 profile 的旧实例会抢占 user-data-dir，导致调试端口起不来
$old = Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction SilentlyContinue |
       Where-Object { $_.CommandLine -and $_.CommandLine.Contains($udd) }
if ($old) {
    if ($Kill) {
        $old | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 900
        Write-Host "[chrome] 已关闭同 profile 的旧实例 $(@($old).Count) 个" -ForegroundColor DarkGray
    } else {
        Write-Host '[chrome] 警告：已有一个同 profile 的 Chrome 在跑，调试端口可能起不来。' -ForegroundColor Yellow
        Write-Host '         加 -Kill 参数可强制重开。' -ForegroundColor Yellow
    }
}

$chromeArgs = @(
    "--remote-debugging-port=$Port",
    "--user-data-dir=$udd",
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-blink-features=AutomationControlled',
    '--start-maximized',
    $Url
)

Write-Host "[chrome] profile = $udd"
Write-Host "[chrome] debug   = http://127.0.0.1:$Port"
Start-Process -FilePath $chrome -ArgumentList $chromeArgs | Out-Null

$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $v = Invoke-RestMethod "http://127.0.0.1:$Port/json/version" -TimeoutSec 1
        Write-Host "[chrome] 就绪  $($v.Browser)" -ForegroundColor Green
        $ok = $true
        break
    } catch {
        Start-Sleep -Milliseconds 400
    }
}

if (-not $ok) {
    Write-Host '[chrome] 调试端口没起来。常见原因：已有 Chrome 占着同一个 user-data-dir。' -ForegroundColor Red
    Write-Host '         试：.\tools\open_chrome.ps1 -Kill' -ForegroundColor Yellow
    exit 3
}

Write-Host ''
Write-Host '接下来：' -ForegroundColor Cyan
Write-Host '  1. 在这个 Chrome 里扫码登录，并点进要刷的课程（到能看到视频播放器的页面）'
Write-Host "  2. 然后运行： python tools\probe.py --cdp http://127.0.0.1:$Port --auto"
