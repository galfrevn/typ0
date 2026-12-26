# Use a remote installation from Windows PowerShell with OpenSSH.
param(
    [Parameter(Mandatory, Position=0)]
    [ValidatePattern('^[^\s-]\S*$')]
    [string]$Target,
    [string]$Directory = '.',
    [string]$RemoteBin,
    [string[]]$AgentArgs = @()
)
$ErrorActionPreference = 'Stop'

function ConvertTo-RemoteArgument([string]$Value) {
    if ($Value.Contains([char]0)) { throw 'Invalid argument' }
    # Windows PowerShell strips literal double quotes in native arguments.
    $quote = '''$(printf ''\042'')'''
    return "'" + $Value.Replace("'", "'\''").Replace('"', $quote) + "'"
}

if ($Directory.StartsWith('-')) { throw 'Use ./ before a directory starting with -' }
if ($RemoteBin) {
    $program = ConvertTo-RemoteArgument $RemoteBin
} else {
    $source = Join-Path $PSScriptRoot '..\..\src\main.blood'
    $line = Select-String -Path $source -Pattern '^pub const NAME: str = "([a-zA-Z0-9_.-]+)"$'
    if (-not $line) { throw 'Specify -RemoteBin with the path on the server' }
    $program = '~/.local/bin/' + $line.Matches[0].Groups[1].Value
}
$command = 'CDPATH= cd ' + (ConvertTo-RemoteArgument $Directory) + ' && exec ' + $program
foreach ($item in $AgentArgs) { $command += ' ' + (ConvertTo-RemoteArgument $item) }
$tty = if ([Console]::IsInputRedirected -or [Console]::IsOutputRedirected) { '-T' } else { '-t' }
& ssh.exe -a -x -o ClearAllForwardings=yes $tty '--' $Target $command
exit $LASTEXITCODE
