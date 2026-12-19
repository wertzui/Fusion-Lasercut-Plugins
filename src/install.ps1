<#
.SYNOPSIS
    Installs the Fusion Lasercut Plugins into the Autodesk Fusion add-ins folder.

.DESCRIPTION
    Copies every plugin folder found next to this script (or only the selected ones)
    to %APPDATA%\Autodesk\Autodesk Fusion 360\API\AddIns.
    Runtime files (settings, caches, backups) are neither copied nor deleted, so
    your saved settings survive a re-install.

.PARAMETER Plugin
    Names of the plugins to install. Defaults to all plugins.

.EXAMPLE
    .\install.ps1

.EXAMPLE
    .\install.ps1 -Plugin BoxCreator, SlotCutter
#>
[CmdletBinding()]
param(
    [string[]] $Plugin
)

$ErrorActionPreference = 'Stop'

$destination = Join-Path $env:APPDATA 'Autodesk\Autodesk Fusion 360\API\AddIns'

# A plugin is a folder that contains a <FolderName>.manifest file.
$available = Get-ChildItem -Path $PSScriptRoot -Directory |
    Where-Object { Test-Path (Join-Path $_.FullName "$($_.Name).manifest") }

if ($Plugin) {
    $unknown = $Plugin | Where-Object { $_ -notin $available.Name }
    if ($unknown) {
        throw "Unknown plugin(s): $($unknown -join ', '). Available: $($available.Name -join ', ')"
    }
    $selected = $available | Where-Object { $_.Name -in $Plugin }
}
else {
    $selected = $available
}

New-Item -ItemType Directory -Path $destination -Force | Out-Null

foreach ($item in $selected) {
    $target = Join-Path $destination $item.Name

    # No /MIR: extra files in the target (e.g. saved user settings) are kept.
    robocopy $item.FullName $target /E /NJH /NJS /NDL /NP /XD __pycache__ /XF *.bak .state.json *Settings.json README.md | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "Copying $($item.Name) failed (robocopy exit code $LASTEXITCODE)."
    }

    Write-Host "Installed $($item.Name) to $target"
}

$global:LASTEXITCODE = 0
