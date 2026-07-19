$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root "mcp_venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Requirements = Join-Path $PSScriptRoot "requirements.txt"

if (!(Test-Path $Python)) {
    Write-Host "创建虚拟环境: $Venv"
    py -m venv $Venv
}

$Deps = Get-Content $Requirements |
    Where-Object { $_.Trim() -and !$_.Trim().StartsWith("#") }

foreach ($Dep in $Deps) {
    $Parts = $Dep -split "==", 2
    if ($Parts.Count -eq 2) {
        $Name = $Parts[0]
        $Version = $Parts[1]
        $InstalledVersion = & $Python -c @"
import importlib.metadata as m, sys
try:
    print(m.version(sys.argv[1]))
except m.PackageNotFoundError:
    pass
"@ $Name
        if ($InstalledVersion -eq $Version) {
            Write-Host "  [跳过] $Name==$Version 已安装"
            continue
        }
    }
    Write-Host "  [安装] $Dep"
    & $Python -m pip install $Dep
}

Write-Host ""
Write-Host "glm_ocr_mcp 依赖安装完成"
Write-Host "启动命令: $Python $PSScriptRoot\server.py"
