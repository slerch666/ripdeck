<#
.SYNOPSIS
    Installs or updates RipDeck in %LOCALAPPDATA%\RipDeck and creates a Start Menu shortcut.
.DESCRIPTION
    Copies RipDeck application files into the target directory without overwriting existing
    config.json, profiles.json, backups, logs, or staging data. Creates/updates a Python
    virtual environment and registers a Start Menu shortcut launching pythonw.exe (no console).
    Compatible with Windows PowerShell 5.1 and PowerShell 7+.
.PARAMETER InstallDir
    Target installation directory. Defaults to "$env:LOCALAPPDATA\RipDeck".
.PARAMETER SkipPip
    Skip running pip install -r requirements.txt if .venv already exists.
#>
[CmdletBinding()]
param(
    [Parameter()]
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'RipDeck'),

    [Parameter()]
    [switch]$SkipPip
)

$ErrorActionPreference = 'Stop'
$SourceDir = $PSScriptRoot

function Find-PythonExe {
    $candidates = @(
        @{ Exe = 'py'; Args = @('-3.12', '-c', 'import sys; print(sys.executable)') },
        @{ Exe = 'py'; Args = @('-3', '-c', 'import sys; print(sys.executable)') },
        @{ Exe = 'python'; Args = @('-c', 'import sys; print(sys.executable)') }
    )
    foreach ($cand in $candidates) {
        $cmd = Get-Command $cand.Exe -ErrorAction SilentlyContinue
        if ($cmd) {
            try {
                $resolved = & $cand.Exe @($cand.Args) 2>$null
                if ($LASTEXITCODE -eq 0 -and $resolved -and (Test-Path $resolved.Trim())) {
                    return $resolved.Trim()
                }
            }
            catch {
                continue
            }
        }
    }
    throw 'Python 3.12+ was not found on PATH. Install Python 3.12+ (e.g. winget install Python.Python.3.12) and re-run install.ps1.'
}

Write-Host "Installing RipDeck to: $InstallDir" -ForegroundColor Cyan
New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null

# Copy application code & assets (never overwrite user's persisted config/profiles/backups/logs)
$appFiles = Get-ChildItem -Path $SourceDir -File | Where-Object {
    $_.Extension -eq '.py' -or $_.Name -in @('requirements.txt', 'Run.bat', 'README.md')
}
foreach ($f in $appFiles) {
    Copy-Item -Path $f.FullName -Destination (Join-Path $InstallDir $f.Name) -Force
}

$assetsSrc = Join-Path $SourceDir 'assets'
if (Test-Path $assetsSrc) {
    $assetsDst = Join-Path $InstallDir 'assets'
    New-Item -ItemType Directory -Path $assetsDst -Force | Out-Null
    Copy-Item -Path (Join-Path $assetsSrc '*') -Destination $assetsDst -Recurse -Force
}

# Seed config.json / profiles.json on first install only if not already present in InstallDir
foreach ($cfgFile in @('config.json', 'profiles.json')) {
    $srcCfg = Join-Path $SourceDir $cfgFile
    $dstCfg = Join-Path $InstallDir $cfgFile
    if ((Test-Path $srcCfg) -and -not (Test-Path $dstCfg)) {
        Copy-Item -Path $srcCfg -Destination $dstCfg
        Write-Host "Copied existing $cfgFile into $InstallDir" -ForegroundColor Green
    }
}

# Create/update .venv
$venvDir = Join-Path $InstallDir '.venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'
$venvPythonW = Join-Path $venvDir 'Scripts\pythonw.exe'

if (-not (Test-Path $venvPython)) {
    $sysPython = Find-PythonExe
    Write-Host "Creating virtual environment using $sysPython ..." -ForegroundColor Cyan
    & $sysPython -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create virtual environment at $venvDir"
    }
}

if (-not $SkipPip) {
    Write-Host 'Installing / updating Python dependencies...' -ForegroundColor Cyan
    & $venvPython -m pip install --upgrade pip --quiet
    & $venvPython -m pip install -r (Join-Path $InstallDir 'requirements.txt')
    if ($LASTEXITCODE -ne 0) {
        throw 'pip install failed.'
    }
}

if (-not (Test-Path $venvPythonW)) {
    $venvPythonW = $venvPython
}

# Create Start Menu shortcut only
$startMenuPrograms = [Environment]::GetFolderPath('Programs')
$shortcutPath = Join-Path $startMenuPrograms 'RipDeck.lnk'
$wsh = New-Object -ComObject WScript.Shell
$shortcut = $wsh.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $venvPythonW
$shortcut.Arguments = ('"{0}"' -f (Join-Path $InstallDir 'main.py'))
$shortcut.WorkingDirectory = $InstallDir
$shortcut.Description = 'RipDeck — Multi-Drive Blu-ray/DVD Rip, Remux & Compression Pipeline'
$shortcut.Save()

Write-Host "Installed! Start Menu shortcut created at: $shortcutPath" -ForegroundColor Green
