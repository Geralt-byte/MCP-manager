$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root "mcp_venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Requirements = Join-Path $PSScriptRoot "requirements.txt"

if (!(Test-Path $Python)) {
    Write-Host "mcp_venv not found; nothing to uninstall"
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

Get-ChildItem $Root -Directory |
    Where-Object { $_.FullName -ne $PSScriptRoot -and $_.Name -ne "mcp_venv" } |
    ForEach-Object { $Other += Read-Requirements (Join-Path $_.FullName "requirements.txt") }

foreach ($Dep in $Own) {
    if ($Other -notcontains $Dep) {
        & $Python -m pip uninstall -y $Dep
    }
}

Write-Host "Uninstalled dependencies unique to ssh_remote_config_mcp"
