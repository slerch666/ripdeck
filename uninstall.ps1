<#
.SYNOPSIS
    Removes the RipDeck Start Menu shortcut and optionally removes the %LOCALAPPDATA%\RipDeck install.
.PARAMETER InstallDir
    Target installation directory. Defaults to "$env:LOCALAPPDATA\RipDeck".
.PARAMETER KeepConfig
    Preserve config.json, profiles.json, backups, and logs when removing InstallDir.
#>
[CmdletBinding()]
param(
    [Parameter()]
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'RipDeck'),

    [Parameter()]
    [switch]$KeepConfig
)

$ErrorActionPreference = 'Stop'

$startMenuPrograms = [Environment]::GetFolderPath('Programs')
$shortcutPath = Join-Path $startMenuPrograms 'RipDeck.lnk'
if (Test-Path $shortcutPath) {
    Remove-Item -Path $shortcutPath -Force
    Write-Host "Removed Start Menu shortcut: $shortcutPath" -ForegroundColor Green
}

if (Test-Path $InstallDir) {
    if ($KeepConfig) {
        Get-ChildItem -Path $InstallDir -Force | Where-Object {
            $_.Name -notin @('config.json', 'profiles.json', 'backups', 'logs')
        } | Remove-Item -Recurse -Force
        Write-Host "Removed RipDeck app files in $InstallDir (kept config, profiles, backups, and logs)." -ForegroundColor Yellow
    }
    else {
        Remove-Item -Path $InstallDir -Recurse -Force
        Write-Host "Removed $InstallDir" -ForegroundColor Green
    }
}
else {
    Write-Host "Install directory not found: $InstallDir" -ForegroundColor Yellow
}
