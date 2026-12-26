# Run commands in a fresh Windows AppContainer for a dedicated checkout.
# Requires Windows PowerShell 5.1 or PowerShell 7 on Windows.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Agent,
    [Parameter(Mandatory)][string]$Project,
    [string[]]$Arguments = @()
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Requires Windows' }
if ($Arguments -contains '--sandbox' -or $Arguments -contains '--mcp') { throw 'Conflicting sandbox arguments' }
$exe = Get-Item -LiteralPath $Agent
$root = Get-Item -LiteralPath $Project -Force
if ($exe -isnot [IO.FileInfo] -or $exe.Extension -ne '.exe') { throw 'Expected a native agent executable' }
if ($root -isnot [IO.DirectoryInfo] -or !$root.Parent -or $root.FullName -notmatch '^[A-Za-z]:\\') {
    throw 'Specify a dedicated local checkout'
}
$drive = [IO.DriveInfo]::new($root.Root.FullName)
if ($drive.DriveType -ne 'Fixed' -or $drive.DriveFormat -ne 'NTFS') { throw 'Use a local NTFS volume' }

$prefix = $root.FullName.TrimEnd('\') + '\'
$reserved = @($env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramData,
    $env:APPDATA, $env:LOCALAPPDATA, $env:USERPROFILE, $exe.FullName, $PSCommandPath)
foreach ($path in $reserved) {
    if (!$path) { continue }
    $dir = $path.TrimEnd('\') + '\'
    if ($dir.StartsWith($prefix, 'OrdinalIgnoreCase') -or
        ($path -ne $env:USERPROFILE -and $prefix.StartsWith($dir, 'OrdinalIgnoreCase'))) {
        throw 'Choose a dedicated checkout away from the system, launcher and executable'
    }
}
for ($dir = $root; $dir; $dir = $dir.Parent) {
    if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Linked directory: $dir" }
}
# Check each level before descending, including hidden entries.
$dirs = [Collections.Generic.Stack[IO.DirectoryInfo]]::new()
$dirs.Push($root)
while ($dirs.Count) {
    foreach ($entry in $dirs.Pop().EnumerateFileSystemInfos()) {
        if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint -or $entry.LinkType) {
            throw "Use a checkout without links: $($entry.FullName)"
        }
        if ($entry -is [IO.DirectoryInfo]) { $dirs.Push($entry) }
    }
}

if (!('CommandProfile' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class CommandProfile {
    [DllImport("userenv.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
    public static extern int CreateAppContainerProfile(string name, string display, string description,
        IntPtr capabilities, int count, out IntPtr sid);
    [DllImport("userenv.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
    public static extern int DeleteAppContainerProfile(string name);
    [DllImport("advapi32.dll")]
    public static extern IntPtr FreeSid(IntPtr sid);
}
'@
}
$name = 'Local.Cli.' + [Guid]::NewGuid().ToString('N')
$pointer = [IntPtr]::Zero
$hr = [CommandProfile]::CreateAppContainerProfile($name, $name, $name, [IntPtr]::Zero, 0, [ref]$pointer)
[Runtime.InteropServices.Marshal]::ThrowExceptionForHR($hr)
try {
    $sid = [Security.Principal.SecurityIdentifier]::new($pointer)
    $acl = Get-Acl -LiteralPath $root.FullName
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid, 'ReadAndExecute, Write', 'Allow'))
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid, 'Modify', 'ContainerInherit, ObjectInherit', 'InheritOnly', 'Allow'))
    try {
        Set-Acl -LiteralPath $root.FullName -AclObject $acl
        $argv = @('--sandbox', $sid.Value)
        if ($Arguments.Count -gt 0 -and $Arguments[0] -ceq 'ask') {
            $argv = @('ask') + $argv
            $Arguments = @($Arguments | Select-Object -Skip 1)
        }
        $argv += $Arguments
        Push-Location -LiteralPath $root.FullName
        try {
            & $exe.FullName @argv
            $code = $LASTEXITCODE
        } finally { Pop-Location }
    } finally {
        # Remove only this session's grant. Keep changes made to other ACL entries.
        $acl = Get-Acl -LiteralPath $root.FullName
        $acl.PurgeAccessRules($sid)
        Set-Acl -LiteralPath $root.FullName -AclObject $acl
    }
} finally {
    [void][CommandProfile]::FreeSid($pointer)
    [Runtime.InteropServices.Marshal]::ThrowExceptionForHR([CommandProfile]::DeleteAppContainerProfile($name))
}
exit $code
