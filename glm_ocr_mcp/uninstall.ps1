$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root "mcp_venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Requirements = Join-Path $PSScriptRoot "requirements.txt"

if (!(Test-Path $Python)) {
    Write-Host "mcp_venv 不存在，无需卸载"
    exit 0
}

function Read-Requirements($Path) {
    if (!(Test-Path $Path)) { return @() }
    Get-Content $Path |
        Where-Object { $_.Trim() -and !$_.Trim().StartsWith("#") } |
        ForEach-Object { $_.Trim() }
}

$Own = @(Read-Requirements $Requirements)
$Other = @()

# 收集所有兄弟项目的依赖，排除自身和 mcp_venv
Get-ChildItem $Root -Directory |
    Where-Object { $_.FullName -ne $PSScriptRoot -and $_.Name -ne "mcp_venv" } |
    ForEach-Object { $Other += Read-Requirements (Join-Path $_.FullName "requirements.txt") }

$Removed = 0
foreach ($Dep in $Own) {
    if ($Other -notcontains $Dep) {
        Write-Host "  [卸载] $Dep"
        & $Python -m pip uninstall -y $Dep
        $Removed++
    } else {
        Write-Host "  [保留] $Dep（被其他项目使用）"
    }
}

Write-Host ""
if ($Removed -gt 0) {
    Write-Host "已卸载 $Removed 个 glm_ocr_mcp 独有依赖"
} else {
    Write-Host "没有需要卸载的独有依赖"
}
