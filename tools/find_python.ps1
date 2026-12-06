#Requires -Version 5.1
<#
.SYNOPSIS
    通用 Python 发现函数。start.ps1 / auto.ps1 共用。

.DESCRIPTION
    查找顺序：
      1. -PythonExe 参数
      2. 环境变量 CB_PYTHON
      3. PATH 上的 python（跳过 WindowsApps 的 0 字节商店存根）
      4. py 启动器（-3）
      5. 常见安装位置：LOCALAPPDATA\Programs\Python\*、ProgramFiles\Python*、
         Anaconda / Miniconda、C:\Python3xx

    返回 `Verify-PythonExe` 校验通过的第一个可执行文件路径。
#>

function Test-PythonExe {
    param([string]$Exe)

    if (-not $Exe) { return $null }
    if ($Exe -match '\\WindowsApps\\') { return $null }        # 应用商店 0 字节存根
    if (-not (Test-Path -LiteralPath $Exe)) { return $null }

    $fi = Get-Item -LiteralPath $Exe -ErrorAction SilentlyContinue
    if (-not $fi -or $fi.Length -eq 0) { return $null }

    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'                # 原生命令写 stderr 不该终止脚本
    try {
        $ver = & $Exe -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
        $code = $LASTEXITCODE
    } catch {
        $code = 1
        $ver = $null
    } finally {
        $ErrorActionPreference = $prev
    }

    if ($code -eq 0 -and $ver -and "$ver" -match '^\d+\.\d+$') { return "$ver".Trim() }
    return $null
}

function Find-CoursebotPython {
    param([string]$Explicit)

    $cands = New-Object System.Collections.Generic.List[string]
    if ($Explicit) { $cands.Add($Explicit) }
    if ($env:CB_PYTHON) { $cands.Add($env:CB_PYTHON) }

    $onPath = Get-Command python -ErrorAction SilentlyContinue
    if ($onPath -and $onPath.Source) { $cands.Add($onPath.Source) }

    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher -and $pyLauncher.Source) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'SilentlyContinue'
        try {
            $exe = & $pyLauncher.Source -3 -c "import sys;print(sys.executable)" 2>$null
            if ($exe) { $cands.Add("$exe".Trim()) }
        } catch {
        } finally {
            $ErrorActionPreference = $prev
        }
    }

    foreach ($base in @($env:LOCALAPPDATA, $env:ProgramFiles)) {
        if (-not $base) { continue }
        foreach ($pattern in @('Programs\Python', 'Python*')) {
            $dir = Join-Path $base $pattern
            Get-ChildItem -Path $dir -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending |
                ForEach-Object { $cands.Add((Join-Path $_.FullName 'python.exe')) }
        }
    }

    foreach ($p in @(
            'C:\ProgramData\Anaconda3\python.exe',
            'C:\ProgramData\Miniconda3\python.exe',
            (Join-Path $env:USERPROFILE 'anaconda3\python.exe'),
            (Join-Path $env:USERPROFILE 'miniconda3\python.exe'),
            'C:\Python313\python.exe',
            'C:\Python312\python.exe',
            'C:\Python311\python.exe')) {
        if ($p) { $cands.Add($p) }
    }

    foreach ($c in $cands) {
        $ver = Test-PythonExe -Exe $c
        if ($ver) {
            return [pscustomobject]@{ Path = $c; Version = $ver }
        }
    }
    throw '找不到可用的 Python（需要 3.9+）。安装后重试，或设置 $env:CB_PYTHON 指向 python.exe'
}
