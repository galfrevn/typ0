#Requires -Version 5.1
<#
.SYNOPSIS
  Installs a locally built typ0.exe into %LOCALAPPDATA%\Programs\typ0.

.DESCRIPTION
  Windows counterpart of tools/install.sh for a from-source build: copies
  build\typ0.exe to the install prefix, adds that prefix to the *user*
  PATH if it is not already there, verifies the installed copy with
  `--version`, and prints how to uninstall.

  Unlike tools/install.sh this does not download a release: there is no
  Windows release asset yet (the POSIX release workflow publishes macOS
  and Linux binaries only), so this script installs the executable you
  built with tools\build.ps1. Run it again after rebuilding to update;
  it is idempotent.

.PARAMETER Source
  The executable to install. Default: build\typ0.exe (relative to the
  repository root). Run tools\build.ps1 first if it is missing.

.PARAMETER Prefix
  Install directory. Default: %LOCALAPPDATA%\Programs\typ0. A relative
  Prefix is resolved against the repository root.

.PARAMETER SkipPath
  Do not touch the user PATH. Useful to try the copy/verify steps without
  changing your environment, e.g. with a throwaway -Prefix.

.EXAMPLE
  pwsh -File tools\build.ps1
  pwsh -File tools\install.ps1
  pwsh -File tools\install.ps1 -Prefix C:\Users\you\AppData\Local\Temp\typ0-test -SkipPath
#>
[CmdletBinding()]
param(
    [string]$Source = 'build\typ0.exe',
    [string]$Prefix,
    [switch]$SkipPath
)

$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path

if (-not $Prefix) {
    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA is unset; pass -Prefix explicitly.' }
    $Prefix = Join-Path $env:LOCALAPPDATA 'Programs\typ0'
}
if (-not [System.IO.Path]::IsPathRooted($Prefix)) {
    $Prefix = Join-Path $RepoRoot $Prefix
}
if ([System.IO.Path]::IsPathRooted($Source)) {
    $sourcePath = $Source
} else {
    $sourcePath = Join-Path $RepoRoot $Source
}

if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) {
    throw "typ0-install: $sourcePath was not found. Build it first:`n  pwsh -File tools\build.ps1"
}

New-Item -ItemType Directory -Path $Prefix -Force | Out-Null
$dest = Join-Path $Prefix 'typ0.exe'
Copy-Item -LiteralPath $sourcePath -Destination $dest -Force
$size = (Get-Item -LiteralPath $dest).Length
Write-Host "Installed typ0 to $dest ($('{0:N0}' -f $size) bytes)"

if ($SkipPath) {
    Write-Host 'Skipping PATH update (-SkipPath).'
} else {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $entries = @()
    if ($userPath) { $entries = @($userPath -split ';' | Where-Object { $_ -ne '' }) }
    $normalizedPrefix = $Prefix.TrimEnd('\')
    $present = $false
    foreach ($entry in $entries) {
        if ($entry.Trim().TrimEnd('\') -ieq $normalizedPrefix) { $present = $true; break }
    }
    if ($present) {
        Write-Host "User PATH already contains $Prefix"
    } else {
        $newUserPath = (@($entries) + $Prefix) -join ';'
        [Environment]::SetEnvironmentVariable('Path', $newUserPath, 'User')
        Write-Host "Added $Prefix to the user PATH (open a new terminal to use it)"
    }
    # Also make it resolvable in this session.
    $sessionEntries = @($env:Path -split ';' | Where-Object { $_ -ne '' })
    $sessionPresent = $false
    foreach ($entry in $sessionEntries) {
        if ($entry.Trim().TrimEnd('\') -ieq $normalizedPrefix) { $sessionPresent = $true; break }
    }
    if (-not $sessionPresent) { $env:Path = "$Prefix;$env:Path" }
}

$version = & $dest --version
if ($LASTEXITCODE -ne 0) { throw "typ0-install: installed copy failed verification: $dest --version exited $LASTEXITCODE" }
Write-Host "Verified: $version"

Write-Host @"
To uninstall:
  Remove-Item -LiteralPath '$dest'
and, if you added it, remove '$Prefix' from the user PATH (Settings > Environment Variables,
or in PowerShell: [Environment]::SetEnvironmentVariable('Path', ..., 'User')).
"@
