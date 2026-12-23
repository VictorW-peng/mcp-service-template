#Requires -Version 5.1
param()
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('template-win-' + [Guid]::NewGuid().ToString('N') + ' ' + [char]0x6D4B + [char]0x8BD5)
$null = New-Item -ItemType Directory -Path (Join-Path $fixture 'scripts/windows') -Force
$utf8 = New-Object Text.UTF8Encoding($false)
$count = 0
function Check([bool]$Condition, [string]$Message) {
    if (-not $Condition) { throw $Message }; $script:count++
}
function Must-Fail([scriptblock]$Operation) {
    $failed = $false
    try { & $Operation | Out-Null } catch { $failed = $true }
    Check $failed 'Expected operation to fail closed.'
}
try {
    foreach ($name in @('common.ps1', 'worker.ps1', 'process-job.cs')) {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination (Join-Path $fixture "scripts/windows/$name")
    }
    $service = @'
param([int]$Port)
$child = Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -ArgumentList '-NoProfile -Command Start-Sleep -Seconds 600' -WindowStyle Hidden -PassThru
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'child.pid'), [string]$child.Id)
$listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $Port)
$listener.Start()
while ($true) {
    $client = $listener.AcceptTcpClient()
    $stream = $client.GetStream()
    $buffer = New-Object byte[] 4096
    $null = $stream.Read($buffer, 0, $buffer.Length)
    $response = [Text.Encoding]::ASCII.GetBytes("HTTP/1.1 200 OK`r`nContent-Length: 2`r`nConnection: close`r`n`r`nOK")
    $stream.Write($response, 0, $response.Length)
    $client.Close()
}
'@
    [IO.File]::WriteAllText((Join-Path $fixture 'service.ps1'), $service, $utf8)
    . (Join-Path $fixture 'scripts/windows/common.ps1')
    $lock = Enter-ControlLock; $lock.Dispose()
    foreach ($record in @('.runtime/legacy.pid', '.runtime/windows/service.next.json')) {
        $path = Join-Path $fixture $record
        Write-Utf8 $path 'unknown'
        Must-Fail { Assert-Stopped }
        Remove-Item -LiteralPath $path
    }
    $probe = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0)
    $probe.Start(); $port = $probe.LocalEndpoint.Port; $probe.Stop()
    $shell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
    Start-OwnedService $shell @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $fixture 'service.ps1'), [string]$port) '127.0.0.1' $port -ProjectName 'stock'
    $original = Get-Content -Encoding UTF8 -LiteralPath $StatePath -Raw
    $state = Read-State
    Check ([bool](Get-OwnedProcess $state)) 'Managed worker missing.'
    Check ($state.projectName -eq 'stock') 'Project identity missing.'
    Must-Fail { Start-OwnedService $shell @('-NoProfile') '127.0.0.1' $port -ProjectName 'renamed' }
    $state.PSObject.Properties.Remove('projectName')
    Write-Utf8 $StatePath ($state | ConvertTo-Json)
    Check ([bool](Get-OwnedProcess (Read-State))) 'Legacy record no longer recognized.'
    Write-Utf8 $StatePath $original
    Start-OwnedService $shell @('-NoProfile') '127.0.0.1' $port -ProjectName 'stock'
    Check ((Get-Content -Encoding UTF8 -LiteralPath $StatePath -Raw) -eq $original) 'Repeated start changed identity.'
    Must-Fail { Start-OwnedService $shell @('-NoProfile') '127.0.0.1' $port -ProjectName 'stock' -Environment 'test' }
    $descendantId = [int](Get-Content -Encoding UTF8 -LiteralPath (Join-Path $fixture 'child.pid'))
    Check ([bool](Get-Process -Id $descendantId -ErrorAction SilentlyContinue)) 'Owned descendant missing.'
    $null = New-Item -ItemType Directory -Path (Join-Path $fixture 'dist')
    $null = New-Item -ItemType Directory -Path (Join-Path $fixture '.pytest_cache')
    Must-Fail { Remove-Outputs @('.pytest_cache') }
    $state.created = '1'; Write-Utf8 $StatePath ($state | ConvertTo-Json)
    Must-Fail { Stop-OwnedService }
    Check ([bool](Get-Process -Id $descendantId -ErrorAction SilentlyContinue)) 'Identity mismatch stopped a process.'
    Write-Utf8 $StatePath $original
    Stop-OwnedService
    Check (-not (Get-Process -Id $descendantId -ErrorAction SilentlyContinue)) 'Owned descendant survived stop.'
    Check (-not (Test-Path -LiteralPath $StatePath)) 'Stop retained active record.'
    Stop-OwnedService
    $state.processId = 2147483000; Write-Utf8 $StatePath ($state | ConvertTo-Json)
    Stop-OwnedService
    Check (-not (Test-Path -LiteralPath $StatePath)) 'Stale record not removed.'
    $self = Get-CimInstance Win32_Process -Filter "ProcessId = $PID"
    $state.processId = $PID; $state.created = $self.CreationDate.ToUniversalTime().Ticks.ToString(); $state.executable = $self.ExecutablePath
    Write-Utf8 $StatePath ($state | ConvertTo-Json)
    Must-Fail { Stop-OwnedService }
    Remove-Item -LiteralPath $StatePath
    Write-Utf8 (Join-Path $fixture '.env.local') 'KEEP=1'
    $null = New-Item -ItemType Directory -Path (Join-Path $fixture '.venv')
    $external = Join-Path $fixture 'retained'; $null = New-Item -ItemType Directory -Path $external
    Write-Utf8 (Join-Path $external 'marker') 'keep'
    $junction = Join-Path $fixture '.pytest_cache/link'
    $null = New-Item -ItemType Junction -Path $junction -Target $external
    Must-Fail { Remove-Outputs @('.pytest_cache') }
    Check (Test-Path -LiteralPath (Join-Path $external 'marker')) 'Cleanup traversed a junction.'
    [IO.Directory]::Delete($junction)
    . (Join-Path $source 'project.ps1')
    Invoke-ProjectAction 'clean' ''
    Check (Test-Path -LiteralPath (Join-Path $fixture 'dist')) 'Cleanup deleted delivery.'
    Check (-not (Test-Path -LiteralPath (Join-Path $fixture '.pytest_cache'))) 'Cleanup retained cache.'
    Check (Test-Path -LiteralPath (Join-Path $fixture '.env.local')) 'Cleanup deleted configuration.'
    Check (Test-Path -LiteralPath (Join-Path $fixture '.venv')) 'Cleanup deleted the environment.'
    Must-Fail { Remove-Outputs @('../outside') }
    $blocker = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $port)
    $blocker.Start()
    try { Must-Fail { Start-OwnedService $shell @('-NoProfile') '127.0.0.1' $port -ProjectName 'stock' } }
    finally { $blocker.Stop() }
    $env:TEMPLATE_WINDOWS_TEST = 'before'
    function Invoke-ProjectAction { $env:TEMPLATE_WINDOWS_TEST = 'changed'; throw 'expected failure' }
    $directoryBefore = (Get-Location).Path
    Must-Fail { Invoke-WindowsAction 'verify' }
    Check ($env:TEMPLATE_WINDOWS_TEST -eq 'before') 'Caller environment was not restored.'
    Check ((Get-Location).Path -eq $directoryBefore) 'Caller directory was not restored.'
    Remove-Item Env:TEMPLATE_WINDOWS_TEST
    Write-Output "Windows lifecycle/cleanup contracts: $count passed."
} finally {
    if (Test-Path -LiteralPath (Join-Path $fixture '.runtime/windows/service.json')) {
        # Restore only our known identity before cleanup; never guess another PID.
        if (Get-Variable original -ErrorAction SilentlyContinue) {
            [IO.File]::WriteAllText((Join-Path $fixture '.runtime/windows/service.json'), $original, $utf8)
            try { Stop-OwnedService } catch { Write-Warning 'Fixture process could not be stopped; fixture retained.' }
        }
    }
    $resolved = [IO.Path]::GetFullPath($fixture)
    if ($resolved.StartsWith([IO.Path]::GetFullPath([IO.Path]::GetTempPath()), [StringComparison]::OrdinalIgnoreCase) -and
        -not (Test-Path -LiteralPath (Join-Path $fixture '.runtime/windows/service.json'))) {
        # The fixture tree was created by this test; remove any known junction before recursive cleanup.
        $link = Join-Path $fixture '.pytest_cache/link'
        if (Test-Path -LiteralPath $link) { [IO.Directory]::Delete($link) }
        Remove-Item -LiteralPath $fixture -Recurse -Force
    }
}
