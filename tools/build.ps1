#Requires -Version 5.1
<#
.SYNOPSIS
  Builds typ0.exe on Windows with a plain Blood build.

.DESCRIPTION
  PowerShell equivalent of the plain path in tools/build.sh: find Blood,
  run `blood check`, then
  `blood build --release --opt z --lto full -o <Output>`.

  There is no Windows packer yet: tools/build.sh packs a self-extracting
  binary for macOS and Linux (ELF/Mach-O), and no PE packer exists. The
  output here is therefore the unpacked .exe that Blood produces. It is
  larger than the packed POSIX binaries and has no Windows sandbox; see
  README.md ("Windows (plain build)").

  Blood is located, in order:
    1. the -Blood parameter, if given;
    2. the BLOOD environment variable (a path to blood.exe, or a name
       resolvable on PATH);
    3. `blood` on PATH;
    4. %LOCALAPPDATA%\Programs\Blood\bin\blood.exe;
    5. %USERPROFILE%\.blood\bin\blood.exe (the layout tools/build.sh uses
       on POSIX, $HOME/.blood/bin).

  The toolchain version pinned in package.blood is 0.0.23. A different
  Blood version only warns; a missing Blood is an error.

  Execution policy: if Windows blocks .ps1 scripts, run this script with
    pwsh -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1
  -ExecutionPolicy Bypass there is process-scoped: it applies only to
  that pwsh process and does not change your user or machine policy.

.PARAMETER Output
  Where to write the executable. Default: build\typ0.exe (relative to the
  repository root). The parent directory is created if needed.

.PARAMETER Blood
  Explicit path to (or name of) blood.exe, overriding the search above.

.EXAMPLE
  pwsh -File tools\build.ps1
  pwsh -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1
  pwsh -File tools\build.ps1 -Output build\typ0-w4.exe
#>
[CmdletBinding()]
param(
    [string]$Output = 'build\typ0.exe',
    [string]$Blood
)

$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path

function Resolve-BloodCandidate {
    param([string]$Candidate)
    if ([string]::IsNullOrWhiteSpace($Candidate)) { return $null }
    if (Test-Path -LiteralPath $Candidate -PathType Leaf) {
        return (Resolve-Path -LiteralPath $Candidate).Path
    }
    $cmd = Get-Command $Candidate -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source) { return $cmd.Source }
    return $null
}

function Find-Blood {
    param([string]$Requested)

    # 1. Explicit -Blood parameter: must resolve, or fail loudly.
    if ($Requested) {
        $found = Resolve-BloodCandidate $Requested
        if (-not $found) { throw "Blood requested with -Blood '$Requested' was not found." }
        return $found
    }

    # 2. BLOOD environment override (tools/build.sh does not use one; this
    #    is the Windows counterpart for users who keep Blood off PATH).
    if ($env:BLOOD) {
        $found = Resolve-BloodCandidate $env:BLOOD
        if ($found) { return $found }
        Write-Warning "BLOOD is set to '$env:BLOOD' but was not found; falling back to PATH and the standard install locations."
    }

    # 3. PATH.
    $found = Resolve-BloodCandidate 'blood'
    if ($found) { return $found }

    # 4/5. Standard install locations.
    $candidates = @()
    if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA 'Programs\Blood\bin\blood.exe') }
    if ($env:USERPROFILE)  { $candidates += (Join-Path $env:USERPROFILE '.blood\bin\blood.exe') }
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    return $null
}

function Invoke-Blood {
    param(
        [string]$BloodExe,
        [string[]]$Arguments
    )
    & $BloodExe @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "blood $($Arguments -join ' ') failed with exit code $LASTEXITCODE."
    }
}

Push-Location $RepoRoot
try {
    $bloodExe = Find-Blood $Blood
    if (-not $bloodExe) {
        throw @(
            'typ0 build: blood.exe was not found.',
            'Install Blood 0.0.23 (the toolchain pinned in package.blood), for example the Windows build:',
            '  https://github.com/anomalyco/blood/releases/download/v0.0.23/blood-0.0.23-windows-x86_64.zip',
            'Unzip it so blood.exe is at %LOCALAPPDATA%\Programs\Blood\bin\blood.exe, or put its folder on PATH,',
            'or set BLOOD to the full path of blood.exe. See https://blood-lang.org',
            'If script execution is blocked, run this build as: pwsh -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 (process-scoped; it does not change your user or machine execution policy).'
        ) -join "`n"
    }

    $bloodVersion = & $bloodExe --version
    if ($LASTEXITCODE -ne 0) { throw "blood --version failed with exit code $LASTEXITCODE." }
    if ([string]::IsNullOrWhiteSpace("$bloodVersion")) { throw 'blood --version produced no output.' }
    Write-Host "blood: $bloodExe"
    Write-Host "blood: $bloodVersion"

    $packageFile = Join-Path $RepoRoot 'package.blood'
    if (Test-Path -LiteralPath $packageFile) {
        $toolchainMatch = Select-String -LiteralPath $packageFile -Pattern 'toolchain:\s*"([^"]+)"' | Select-Object -First 1
        $toolchain = $null
        if ($null -ne $toolchainMatch -and $null -ne $toolchainMatch.Matches -and $toolchainMatch.Matches.Count -ge 1 -and $toolchainMatch.Matches[0].Groups.Count -ge 2 -and $toolchainMatch.Matches[0].Groups[1].Success) {
            $toolchain = $toolchainMatch.Matches[0].Groups[1].Value
        }
        if (-not [string]::IsNullOrWhiteSpace($toolchain) -and ("$bloodVersion" -notlike "*$toolchain*")) {
            Write-Warning "package.blood pins toolchain $toolchain, but this Blood reports: $bloodVersion"
        }
    }

    Invoke-Blood $bloodExe @('check')

    if ([System.IO.Path]::IsPathRooted($Output)) {
        $outPath = $Output
    } else {
        $outPath = Join-Path $RepoRoot $Output
    }
    $outDir = Split-Path -Parent $outPath
    if ($outDir -and -not (Test-Path -LiteralPath $outDir)) {
        New-Item -ItemType Directory -Path $outDir -Force | Out-Null
    }

    Invoke-Blood $bloodExe @('build', '--release', '--opt', 'z', '--lto', 'full', '-o', $outPath)

    if (-not (Test-Path -LiteralPath $outPath -PathType Leaf)) {
        throw "blood build reported success but did not produce $outPath"
    }

    $exeVersion = & $outPath --version
    if ($LASTEXITCODE -ne 0) { throw "$outPath --version failed with exit code $LASTEXITCODE." }
    $size = (Get-Item -LiteralPath $outPath).Length
    Write-Host "built: $outPath ($('{0:N0}' -f $size) bytes)"
    Write-Host "built: $exeVersion"
    Write-Host 'Rebuild any time with: pwsh -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 (process-scoped; -ExecutionPolicy Bypass applies only to that pwsh process).'
} finally {
    Pop-Location
}
