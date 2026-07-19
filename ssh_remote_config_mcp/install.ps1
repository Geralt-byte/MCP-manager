$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root "mcp_venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$Requirements = Join-Path $PSScriptRoot "requirements.txt"

if (!(Test-Path $Python)) {
    py -m venv $Venv
}

$Deps = Get-Content $Requirements |
    Where-Object { $_.Trim() -and !$_.Trim().StartsWith("#") }

foreach ($Dep in $Deps) {
    $Parts = $Dep -split "==", 2
    if ($Parts.Count -eq 2) {
        $Name = $Parts[0]
        $Version = $Parts[1]
        $InstalledVersion = & $Python -c "import importlib.metadata as m, sys; name=sys.argv[1];`ntry: print(m.version(name))`nexcept m.PackageNotFoundError: pass" $Name
        if ($InstalledVersion -eq $Version) {
            continue
        }
    }
    & $Python -m pip install $Dep
}

Write-Host "Installed ssh_remote_config_mcp"
Write-Host "Command: $Python $PSScriptRoot\server.py"
