# ASCII source supports Windows PowerShell 5.1 on any system code page.
[CmdletBinding()]
param(
    [ValidateRange(1024,65535)][int]$Port = 18810,
    [switch]$NoBrowser,
    [switch]$NewWorkspace
)
$ErrorActionPreference = 'Stop'
$devRoot = Split-Path -Parent $PSScriptRoot
$pointerName = if ($Port -eq 18810) { 'latest-development.json' } else { 'latest-development-' + $Port + '.json' }
$latestPath = Join-Path $devRoot ('workspace\' + $pointerName)
$baseUrl = 'http://127.0.0.1:' + $Port
$latest = $null
if (Test-Path -LiteralPath $latestPath) {
    $latest = Get-Content -LiteralPath $latestPath -Raw -Encoding UTF8 | ConvertFrom-Json
}
function Read-LaunchAccess([string]$work) {
    $allowedRoot = [IO.Path]::GetFullPath((Join-Path $devRoot 'workspace\ui-v05')) + [IO.Path]::DirectorySeparatorChar
    $fullWork = [IO.Path]::GetFullPath($work)
    if (-not $fullWork.StartsWith($allowedRoot, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Workspace is outside the independent development directory.'
    }
    $adminPath = Join-Path $fullWork '.local-launch.json'
    $admin = Get-Content -LiteralPath $adminPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($admin.port -ne $Port) { throw 'Launcher port does not match this workspace.' }
    $headers = @{ Authorization = ('Bearer ' + $admin.admin) }
    $response = Invoke-RestMethod -Uri ($baseUrl + '/internal/ui-ticket') -Method Post -Headers $headers -TimeoutSec 5
    if (-not $response.ticket) { throw 'The local server did not issue an access ticket.' }
    return ($baseUrl + '/#access=' + $response.ticket)
}
$listener = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listener.Count -gt 0) {
    if ($NewWorkspace) { throw 'Port is occupied. The launcher will not stop an existing server.' }
    if (-not $latest -or $latest.port -ne $Port) { throw 'Port belongs to an unrecognized server; no process was stopped.' }
    $accessUrl = Read-LaunchAccess $latest.workspace
    if (-not $NoBrowser) { Start-Process $accessUrl }
    Write-Host ('READY (existing development workspace): ' + $baseUrl + '/')
    exit 0
}
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
$testWorkspace = Join-Path $devRoot ('workspace\ui-v05\user-' + $stamp)
if (-not $NewWorkspace -and $latest -and $latest.port -eq $Port -and (Test-Path -LiteralPath $latest.workspace)) {
    $testWorkspace = $latest.workspace
    $leasePath = Join-Path $testWorkspace 'agent\platform.lock'
    if (Test-Path -LiteralPath $leasePath) {
        $leaseProbe = $null
        try {
            $leaseProbe = [IO.File]::Open($leasePath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
            [void]$leaseProbe.ReadByte()
        } catch {
            throw 'The previous development process still owns this workspace. If it is shutting down, close its browser tab to release the event stream, wait for shutdown, then run this launcher again. No lock was deleted and no process was killed.'
        } finally {
            if ($leaseProbe) { $leaseProbe.Dispose() }
        }
    }
}
$testEvidence = Join-Path $devRoot ('evidence\ui-v05\launch-' + $stamp)
New-Item -ItemType Directory -Path $testEvidence -Force | Out-Null
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$pythonPath = 'D:\dsh-fluent\.venv\Scripts\python.exe'
$scriptPath = Join-Path $devRoot 'scripts\start_development.py'
$argsList = @('-B', ('"' + $scriptPath + '"'), '--port', $Port.ToString(), '--workspace', ('"' + $testWorkspace + '"'), '--evidence', ('"' + $testEvidence + '"'))
$started = Start-Process -FilePath $pythonPath -ArgumentList $argsList -WorkingDirectory $devRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $testEvidence 'launcher.stdout.log') -RedirectStandardError (Join-Path $testEvidence 'launcher.stderr.log')
for ($attempt = 0; $attempt -lt 240; $attempt++) {
    if ($started.HasExited) {
        $errorLog = Join-Path $testEvidence 'launcher.stderr.log'
        $detail = if (Test-Path -LiteralPath $errorLog) { Get-Content -LiteralPath $errorLog -Raw -Encoding UTF8 } else { '' }
        if ($detail -match 'P1_WORKSPACE_ALREADY_OWNED') { throw ('Workspace is still owned by the previous process; close its browser tab if shutting down, then retry. See ' + $errorLog) }
        if ($detail -match 'UI_CODE_CHANGED_USE_NEW_WORKSPACE') { throw ('Source changed. Use -NewWorkspace; old records are retained. See ' + $errorLog) }
        throw ('Development startup failed. See ' + $errorLog)
    }
    if (Test-Path -LiteralPath (Join-Path $testWorkspace 'launcher.json')) {
        try {
            $accessUrl = Read-LaunchAccess $testWorkspace
            if (-not $NoBrowser) { Start-Process $accessUrl }
            Write-Host ('READY: ' + $baseUrl + '/')
            Write-Host ('Workspace: ' + $testWorkspace)
            Write-Host ('Logs: ' + $testEvidence)
            Write-Host 'No Fluent session is started. R/D/E approvals remain separate.'
            exit 0
        } catch { $startupDiagnostic = $_.Exception.Message }
    }
    Start-Sleep -Milliseconds 500
}
throw ('Startup timeout: ' + $startupDiagnostic + '. See ' + (Join-Path $testEvidence 'launcher.stderr.log'))
