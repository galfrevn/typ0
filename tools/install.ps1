#Requires -Version 5.1
<#
.SYNOPSIS
  Installs a locally built typ0.exe into %LOCALAPPDATA%\Programs\typ0.

.DESCRIPTION
  Windows counterpart of tools/install.sh for a from-source build: copies
  build\typ0.exe to the install prefix, verifies the installed copy with
  `--version`, and only then adds that prefix to the *user* PATH if it is
  not already there. It prints how to uninstall at the end, including on
  failure paths.

  Unlike tools/install.sh this does not download a release: there is no
  Windows release asset yet (the POSIX release workflow publishes macOS
  and Linux binaries only), so this script installs the executable you
  built with tools\build.ps1. Run it again after rebuilding to update;
  it is idempotent.

  Existing PATH entries are preserved as-is, including empty entries
  (which mean "current directory" to some tools). The duplicate check
  normalizes entries before comparing (case-insensitive): surrounding
  whitespace and one pair of surrounding single/double quotes are
  stripped, %VAR%-style variables are expanded, '/' is treated as '\',
  trailing '\' or '/' is trimmed, and dot segments in rooted entries
  ('...\typ0\.', '...\foo\..\typ0') are canonicalized away. So an existing
  %LOCALAPPDATA%\Programs\typ0, a quoted entry, or a trailing-slash /
  forward-slash form of the prefix is recognized and not appended again.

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

function Expand-PercentEnvironmentVariables {
    param([string]$Value)
    if ([string]::IsNullOrEmpty($Value) -or $Value.IndexOf('%') -lt 0) { return $Value }
    $result = $Value
    $seen = @{}
    foreach ($match in [regex]::Matches($Value, '%([^%]+)%')) {
        $token = $match.Value
        if ($seen.ContainsKey($token)) { continue }
        $seen[$token] = $true
        $name = $match.Groups[1].Value
        $expanded = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ($null -eq $expanded) { $expanded = [Environment]::GetEnvironmentVariable($name, 'User') }
        if ($null -eq $expanded) { $expanded = [Environment]::GetEnvironmentVariable($name, 'Machine') }
        if ($null -ne $expanded) { $result = $result.Replace($token, $expanded) }
    }
    return $result
}

function Normalize-PathEntry {
    param([string]$Entry)
    if ([string]::IsNullOrEmpty($Entry)) { return '' }
    $normalized = $Entry.Trim()
    if ($normalized.Length -ge 2) {
        $first = $normalized.Substring(0, 1)
        $last = $normalized.Substring($normalized.Length - 1, 1)
        if (($first -eq '"' -or $first -eq "'") -and $last -eq $first) {
            $normalized = $normalized.Substring(1, $normalized.Length - 2).Trim()
        }
    }
    $normalized = Expand-PercentEnvironmentVariables $normalized
    $normalized = $normalized.Trim()
    $normalized = $normalized -replace '/', '\'
    # Canonicalize dot segments ('.\', '..\') so a rooted entry such as
    # 'C:\...\Programs\.\typ0' or 'C:\...\Programs\foo\..\typ0' dedup-matches
    # the plain prefix. Only rooted entries: GetFullPath would root a
    # relative entry against the current directory, which is not what a
    # PATH entry means. On any error keep the uncanonicalized form.
    if ([System.IO.Path]::IsPathRooted($normalized)) {
        try {
            $normalized = [System.IO.Path]::GetFullPath($normalized)
        } catch {
            # Fall back to $normalized unchanged above.
        }
    }
    $normalized = $normalized.TrimEnd([char[]]@('\', '/'))
    # TrimEnd turns a drive root ('C:\') into 'C:'; restore the separator.
    if ($normalized -match '^[A-Za-z]:$') { $normalized += '\' }
    return $normalized
}

$RepoRoot = $null
$dest = $null
# Best-effort destination for the uninstall hint in `finally`, computed
# before the main try so a failure while resolving LOCALAPPDATA, the
# repository root, or -Prefix still prints the hint when a destination is
# known. This copy must not throw; the authoritative resolution inside the
# try below recomputes $dest and does throw.
try {
    $RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
    $destPrefix = $Prefix
    if (-not $destPrefix -and $env:LOCALAPPDATA) { $destPrefix = Join-Path $env:LOCALAPPDATA 'Programs\typ0' }
    if ($destPrefix -and -not [System.IO.Path]::IsPathRooted($destPrefix)) { $destPrefix = Join-Path $RepoRoot $destPrefix }
    if ($destPrefix) { $dest = Join-Path $destPrefix 'typ0.exe' }
} catch {
    $dest = $null
}

try {
    if (-not $RepoRoot) { $RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path }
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
    $dest = Join-Path $Prefix 'typ0.exe'
    if (-not (Test-Path -LiteralPath $sourcePath -PathType Leaf)) {
        throw "typ0-install: $sourcePath was not found. Build it first:`n  pwsh -File tools\build.ps1"
    }

    New-Item -ItemType Directory -Path $Prefix -Force | Out-Null
    Copy-Item -LiteralPath $sourcePath -Destination $dest -Force
    $size = (Get-Item -LiteralPath $dest).Length
    Write-Host "Installed typ0 to $dest ($('{0:N0}' -f $size) bytes)"

    # Verify the copy BEFORE mutating the user PATH, so a bad copy never
    # leaves PATH pointing at a broken executable.
    $version = & $dest --version
    if ($LASTEXITCODE -ne 0) { throw "typ0-install: installed copy failed verification: $dest --version exited $LASTEXITCODE" }
    Write-Host "Verified: $version"

    if ($SkipPath) {
        Write-Host 'Skipping PATH update (-SkipPath).'
    } else {
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        # Preserve empty entries: -split keeps them (a;;b -> 'a','','b'),
        # and re-joining with ';' restores them exactly.
        $entries = @()
        if ($null -ne $userPath) { $entries = @($userPath -split ';') }
        $normalizedPrefix = Normalize-PathEntry $Prefix
        $present = $false
        foreach ($entry in $entries) {
            if ((Normalize-PathEntry $entry) -ieq $normalizedPrefix) { $present = $true; break }
        }
        if ($present) {
            $resultingUserPath = $userPath
            Write-Host "User PATH already contains $Prefix"
        } else {
            $resultingUserPath = (@($entries) + $Prefix) -join ';'
        }
        # Warn before writing, on the length already computed above: choice
        # is warn-then-proceed, so an over-long PATH is still written (the
        # user asked for the install) but never silently.
        if ($null -ne $resultingUserPath -and $resultingUserPath.Length -gt 32767) {
            Write-Warning "The resulting user PATH is $($resultingUserPath.Length) characters, over the 32767-character limit; Windows may truncate it, but it will still be written. Consider removing unused entries."
        }
        if (-not $present) {
            [Environment]::SetEnvironmentVariable('Path', $resultingUserPath, 'User')
            Write-Host "Added $Prefix to the user PATH (open a new terminal to use it)"
        }
        # Also make it resolvable in this session.
        $sessionPath = $env:Path
        $sessionEntries = @()
        if ($null -ne $sessionPath) { $sessionEntries = @($sessionPath -split ';') }
        $sessionPresent = $false
        foreach ($entry in $sessionEntries) {
            if ((Normalize-PathEntry $entry) -ieq $normalizedPrefix) { $sessionPresent = $true; break }
        }
        if (-not $sessionPresent) {
            if ($sessionPath) { $env:Path = "$Prefix;$sessionPath" } else { $env:Path = $Prefix }
        }
    }
} finally {
    if ($dest) {
        $hintPrefix = Split-Path -Path $dest -Parent
        Write-Host @"
To uninstall:
  Remove-Item -LiteralPath '$dest'
and, if you added it, remove '$hintPrefix' from the user PATH (Settings > Environment Variables,
or in PowerShell: [Environment]::SetEnvironmentVariable('Path', ..., 'User')).
"@
    }
}
