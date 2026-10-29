$ErrorActionPreference = 'Stop'
$sourceRoot = Split-Path -Parent $PSScriptRoot
$installRoot = Split-Path -Parent $sourceRoot
$launcher = Join-Path $installRoot 'Start DSH Fluent.cmd'
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw 'PRIMARY_LAUNCHER_MISSING' }
$desktop = [Environment]::GetFolderPath('Desktop')
$shortcutPath = Join-Path $desktop 'DSH-Fluent.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $env:ComSpec
$shortcut.Arguments = '/c ""' + $launcher + '""'
$shortcut.WorkingDirectory = $installRoot
$shortcut.Description = 'DSH-Fluent - fresh session; existing tasks and Jobs preserved'
$shortcut.WindowStyle = 7
$shortcut.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"
$shortcut.Save()
Write-Output $shortcutPath
