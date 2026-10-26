# Launch the selected primary instance; preserve existing process identity checks.
[CmdletBinding()]
param([ValidateSet(18838)][int]$Port = 18838, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$devRoot = Split-Path -Parent $PSScriptRoot
$runRoot = Split-Path -Parent $devRoot
$assets = Get-Content -LiteralPath (Join-Path $runRoot 'runtime-assets.json') -Raw | ConvertFrom-Json
$launchArgs = @('-I', '-B', '-X', 'utf8', (Join-Path $PSScriptRoot 'launch_primary.py'))
if ($NoBrowser) { $launchArgs += '--no-browser' }
& $assets.platform_python @launchArgs
exit $LASTEXITCODE
