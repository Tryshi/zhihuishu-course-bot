#Requires -Version 5.1
<#
.SYNOPSIS
    实时监视：每几秒刷新一次的刷课状态面板。

.DESCRIPTION
    显示：守护进程 PID / 运行状态 / 今日进度 / 当前小节进度 / 最近事件。
    按 Ctrl + C 退出（只退出监视，不影响正在刷课的程序）。

.EXAMPLE
    .\tools\watch.ps1
    .\tools\watch.ps1 -Interval 3
#>
[CmdletBinding()]
param(
    [int]$Interval = 5,
    [switch]$Once
)

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$root = Split-Path -Parent $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
Set-Location -LiteralPath $root
$env:PYTHONIOENCODING = 'utf-8'

$findPy = Join-Path $root 'tools\find_python.ps1'
if (Test-Path $findPy) { . $findPy }
try { $py = (Find-CoursebotPython).Path } catch { $py = 'python' }

function Show-Processes {
    $auto = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" -ErrorAction SilentlyContinue |
              Where-Object { $_.CommandLine -and $_.CommandLine -match '-File .*auto\.ps1' })
    $run = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
             Where-Object { $_.CommandLine -and $_.CommandLine -like '*run.py*' })
    $chrome = @(Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" -ErrorAction SilentlyContinue |
                Where-Object { $_.CommandLine -and $_.CommandLine -like '*coursebot-auto\profiles*' })

    $a = if ($auto.Count -gt 0) { "● 守护 PID $($auto[0].ProcessId)" } else { "✗ 未运行" }
    $r = if ($run.Count -gt 0) { "● 刷课 PID $($run[0].ProcessId)" } else { "✗ 未运行" }
    $c = if ($chrome.Count -gt 0) { "● 浏览器 $($chrome.Count) 个进程" } else { "✗ 未启动" }
    Write-Host ("  进程        {0,-22}{1,-22}{2}" -f $a, $r, $c) -ForegroundColor DarkGray
    return $(if ($run.Count -gt 0) { [int]$run[0].ProcessId } else { 0 })
}

while ($true) {
    if (-not $Once) { Clear-Host }
    $runPid = Show-Processes
    & $py 'tools\status.py' "--run-pid=$runPid"
    if ($Once) { break }
    Write-Host "  (每 $Interval 秒刷新；Ctrl + C 只退出监视，不影响刷课)" -ForegroundColor DarkGray
    Start-Sleep -Seconds $Interval
}
