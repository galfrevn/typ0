# Scope installation to the current user, including when piped to Invoke-Expression.
& {
    $ErrorActionPreference = 'Stop'
    if ($env:OS -ne 'Windows_NT') { throw 'Run this installer in Windows PowerShell or PowerShell on Windows.' }
    $name = '%NAME%'
    if ($name.StartsWith('%')) {
        $source = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../src/main.blood')
        $name = [regex]::Match($source, '(?m)^pub const NAME: str = "([^"]+)"').Groups[1].Value
    }
    if ($name -notmatch '^[a-z0-9_-]+$') { throw 'Invalid executable name' }
    $arch = switch ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()) {
        'X64' { 'x64' }
        'Arm64' { 'arm64' }
        default { throw 'Windows x64 or ARM64 required' }
    }
    $asset = "$name-windows-$arch.exe"
    $curl = Join-Path $env:SystemRoot 'System32/curl.exe'
    $base = [Environment]::GetEnvironmentVariable($name.ToUpperInvariant() + '_RELEASE_URL')
    $protocol = '=https'
    if ($base -match '^http://(127\.0\.0\.1|localhost)(:\d+)?/') { $protocol = '=http,https' }
    $flags = @('-q', '-fsSL', '--proto', $protocol, '--proto-redir', $protocol, '--tlsv1.2',
               '--connect-timeout', '30', '--max-time', '300', '--retry', '3')
    if (!$base) {
        $releases = "https://github.com/galfrevn/$name/releases"
        $latest = & $curl @flags -I -o NUL -w '%{url_effective}' "$releases/latest"
        if ($LASTEXITCODE -or $latest -notmatch "^$([regex]::Escape($releases))/tag/(v[\w.+-]+)$") {
            throw 'Could not resolve the latest release'
        }
        $base = "$releases/download/$($Matches[1])"
    }
    $base = $base.TrimEnd('/')
    $bin = Join-Path $HOME '.local/bin'
    $dest = Join-Path $bin "$name.exe"
    $stage = Join-Path $bin ([IO.Path]::GetRandomFileName())
    New-Item -ItemType Directory -Path $stage | Out-Null
    try {
        $file = Join-Path $stage $asset
        $lines = & $curl @flags --max-filesize 65536 "$base/SHA256SUMS"
        if ($LASTEXITCODE) { throw 'Could not download SHA256SUMS' }
        $records = @($lines | Where-Object { $_ -cmatch "^[a-fA-F0-9]{64}\s+$([regex]::Escape($asset))$" })
        if ($records.Count -ne 1) { throw "No unique checksum for $asset" }
        & $curl @flags --max-filesize 307199 -o $file "$base/$asset"
        if ($LASTEXITCODE) { throw "Could not download $asset" }
        $size = (Get-Item -LiteralPath $file).Length
        if (!$size -or $size -ge 307200) { throw "Invalid executable size for $asset" }
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $records[0].Substring(0,64)) {
            throw "Checksum mismatch for $asset"
        }
        if ([IO.File]::Exists($dest)) { [IO.File]::Replace($file, $dest, (Join-Path $stage "previous.exe")) }
        else { [IO.File]::Move($file, $dest) }
    } finally {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
    Write-Output "Installed $name to $dest"
    if (($env:Path -split ';') -notcontains $bin) { Write-Output "Add $bin to your user PATH to run $name by name." }
}
