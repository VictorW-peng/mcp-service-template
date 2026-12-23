# Internal helpers. Each program carries its own copy so templates remain independent.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Use the Linux entrypoints on this operating system.' }
$script:Root = [IO.Path]::GetFullPath((Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))
$script:Runtime = Join-Path $script:Root '.runtime/windows'
$script:StatePath = Join-Path $script:Runtime 'service.json'
$script:Utf8 = New-Object Text.UTF8Encoding($false)
$script:VerifyOptions = @()
$script:RefreshLock = $false

function Assert-SafePath([string]$Path) {
    $full = [IO.Path]::GetFullPath($Path)
    if (-not $full.StartsWith($script:Root + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Path must remain inside this program directory.'
    }
    $current = $full
    while ($current) {
        if (Test-Path -LiteralPath $current) {
            if ((Get-Item -LiteralPath $current -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'Refusing a symbolic link or directory junction.'
            }
        }
        if ($current -eq $script:Root) { break }
        $current = Split-Path -Parent $current
    }
    return $full
}

function Write-Utf8([string]$Path, [string]$Content) {
    $null = Assert-SafePath $Path
    [IO.File]::WriteAllText($Path, $Content, $script:Utf8)
}

function Enter-ControlLock {
    $null = Assert-SafePath $script:Runtime
    $null = [IO.Directory]::CreateDirectory($script:Runtime)
    $path = Assert-SafePath (Join-Path $script:Runtime 'control.lock')
    try { return [IO.File]::Open($path, 'OpenOrCreate', 'ReadWrite', 'None') }
    catch { throw 'Another operation is in progress, or the runtime directory is not writable.' }
}

function Require-Tool([string]$Name) {
    $tool = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $tool) { throw "Required tool is missing: $Name. Install the documented project baseline first." }
    return $tool.Source
}

function ConvertTo-NativeArgument([string]$Value) {
    # Windows PowerShell 5.1 drops embedded quotes through its native binder.
    # Use the same CommandLineToArgvW escaping on 5.1 and 7, without a shell.
    return '"' + [regex]::Replace([regex]::Replace($Value, '(\\*)"', '$1$1\"'), '(\\+)$', '$1$1') + '"'
}

function Invoke-Tool([string]$File, [string[]]$Arguments, [switch]$Capture, [switch]$ExitCode) {
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $File
    $info.Arguments = (@($Arguments | ForEach-Object { ConvertTo-NativeArgument $_ }) -join ' ')
    $info.WorkingDirectory = $script:Root
    $info.UseShellExecute = $false; $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true
    $process = New-Object Diagnostics.Process
    $process.StartInfo = $info
    try {
        $null = $process.Start()
        $outputTask = $process.StandardOutput.ReadToEndAsync()
        $errorTask = $process.StandardError.ReadToEndAsync()
        $process.WaitForExit()
        $output = $outputTask.GetAwaiter().GetResult(); $errorText = $errorTask.GetAwaiter().GetResult()
        if (-not $Capture -or $process.ExitCode -ne 0) {
            if ($output) { Write-Host $output.TrimEnd() }
            if ($errorText) { Write-Host $errorText.TrimEnd() }
        }
        if ($ExitCode) { return $process.ExitCode }
        if ($process.ExitCode -ne 0) { throw "External tool failed (exit $($process.ExitCode))." }
        if ($Capture) { return $output.TrimEnd() }
    } finally { $process.Dispose() }
}

function Get-Digest([string[]]$Names) {
    $text = ($Names | ForEach-Object { (Get-FileHash -LiteralPath (Join-Path $script:Root $_) -Algorithm SHA256).Hash }) -join "`n"
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($script:Utf8.GetBytes($text)))).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

function Import-DataEnv([string]$Path, [switch]$Required) {
    # Dotenv values are data. Never execute the contents as PowerShell or Bash.
    if (-not (Test-Path -LiteralPath $Path)) {
        if ($Required) { throw 'Required configuration file is missing; prepare the documented local configuration.' }
        return
    }
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if ($line -match '^\s*(#|$)') { continue }
        if ($line -notmatch '^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$') { throw 'Invalid configuration assignment.' }
        $key = $Matches[1]; $value = $Matches[2].Trim()
        if ($value.Length -ge 2 -and (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'")))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        if ($value.Contains('$(') -or $value.Contains('`') -or $value.Contains('${')) {
            throw 'Shell expressions are unsupported in Windows configuration; use literal values or process environment variables.'
        }
        if ($null -eq [Environment]::GetEnvironmentVariable($key, 'Process')) {
            [Environment]::SetEnvironmentVariable($key, $value, 'Process')
        }
    }
}

function Read-State {
    $null = Assert-SafePath $script:StatePath
    if (-not (Test-Path -LiteralPath $script:StatePath)) { return $null }
    try {
        $state = Get-Content -Encoding UTF8 -LiteralPath $script:StatePath -Raw | ConvertFrom-Json
        if ($state.root -ne $script:Root -or $state.token -notmatch '^[a-f0-9]{32}$' -or
            [string]$state.processId -notmatch '^[1-9][0-9]*$' -or [string]$state.created -notmatch '^[0-9]+$') { throw 'invalid' }
        return $state
    } catch { throw 'Invalid process identity record; no process was changed. Preserve it for diagnosis.' }
}

function Get-OwnedProcess($State) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($State.processId)" -ErrorAction Stop
    if (-not $process) { return $null }
    # WMI can return a partially populated instance while the process is exiting.
    if (-not $process.CreationDate -or -not $process.CommandLine) {
        if (-not (Get-Process -Id $State.processId -ErrorAction SilentlyContinue)) { return $null }
        throw 'Process identity is temporarily unavailable; no process was changed. Retry stop.'
    }
    $worker = Join-Path $PSScriptRoot 'worker.ps1'
    if ($process.CreationDate.ToUniversalTime().Ticks.ToString() -ne [string]$State.created -or
        $process.CommandLine.IndexOf($worker, [StringComparison]::OrdinalIgnoreCase) -lt 0 -or
        $process.CommandLine.IndexOf([string]$State.token, [StringComparison]::Ordinal) -lt 0 -or
        $process.ExecutablePath -ne $State.executable) {
        throw 'Process identity mismatch; no process was changed.'
    }
    return $process
}

function Assert-NoConflictingRecord {
    # Linux and legacy Windows entrypoints have separate records. Do not mutate their state.
    $records = @('.runtime/*.pid', '.runtime/*.pid.next', '.runtime/windows/service.next.json') |
        ForEach-Object { Join-Path $script:Root $_ }
    if ($records | Where-Object { Test-Path -Path $_ -PathType Leaf }) {
        throw 'A Linux or legacy service record exists; stop it using its original entrypoint first.'
    }
}

function Assert-Stopped {
    if (Test-Path -LiteralPath $script:StatePath) { throw 'Windows process record exists; run .\service.ps1 stop first.' }
    Assert-NoConflictingRecord
}

function Get-ShutdownBudgets($State) {
    $seconds = 15.0
    if ($null -ne $State -and $State.PSObject.Properties.Name -contains 'shutdownSeconds') {
        $raw = [string]$State.shutdownSeconds
        try {
            $seconds = [double]::Parse($raw, [Globalization.CultureInfo]::InvariantCulture)
        } catch { throw 'Invalid shutdown budget in process record; no process was changed.' }
        if ([double]::IsNaN($seconds) -or [double]::IsInfinity($seconds) -or $seconds -le 0) {
            throw 'Invalid shutdown budget in process record; no process was changed.'
        }
    }
    $grace = [int][Math]::Ceiling($seconds)
    # ASGI drain allowance + shared business shutdown budget + exit margin.
    $innerMs = [int][Math]::Ceiling(($grace + $seconds + 5) * 1000)
    # Also cover bounded termination, reaping and polling by the controller.
    $outerSeconds = [int][Math]::Ceiling($grace + $seconds + 15)
    return @{ GraceSeconds = $grace; InnerWaitMs = $innerMs; OuterWaitSeconds = $outerSeconds }
}

function Stop-OwnedService {
    $state = Read-State
    if (-not $state) { Write-Output 'Windows service is stopped.'; return }
    $budgets = Get-ShutdownBudgets $state
    $process = Get-OwnedProcess $state
    if ($process) {
        Write-Utf8 (Join-Path $script:Runtime ($state.token + '.stop')) 'stop'
        $deadline = [DateTime]::UtcNow.AddSeconds($budgets.OuterWaitSeconds)
        do {
            Start-Sleep -Milliseconds 200
            $process = Get-OwnedProcess $state
        } while ($process -and [DateTime]::UtcNow -lt $deadline)
        if ($process) { throw "Stop timed out after $($budgets.OuterWaitSeconds) seconds; identity record and logs retained. No unrelated process was terminated." }
    }
    Remove-Item -LiteralPath $script:StatePath -Force
    foreach ($suffix in @('.stop', '.json')) {
        $path = Assert-SafePath (Join-Path $script:Runtime ($state.token + $suffix))
        if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
    }
    Write-Output 'Windows service stopped; logs retained.'
}

function Test-ServiceReady([string]$HealthUrl) {
    $request = [Net.HttpWebRequest]::Create($HealthUrl)
    $request.Proxy = $null
    $request.Timeout = 1000
    $request.AllowAutoRedirect = $false
    try {
        $response = $request.GetResponse()
        try { return $response.StatusCode -eq 200 }
        finally { $response.Close() }
    } catch [Net.WebException] {
        if ($_.Exception.Response) { $_.Exception.Response.Close() }
        return $false
    }
}

function Get-ServiceProcessId($State, [uri]$HealthUrl) {
    # The venv launcher may run the listening interpreter as its own child.
    $listeners = Get-NetTCPConnection -State Listen -LocalPort $HealthUrl.Port -ErrorAction SilentlyContinue
    $children = Get-CimInstance Win32_Process -Filter "ParentProcessId = $($State.processId) AND Name = 'python.exe'"
    foreach ($listener in $listeners) {
        $owner = $listener.OwningProcess
        foreach ($child in $children) {
            if ($child.ProcessId -eq $owner) { return $owner }
            if (Get-CimInstance Win32_Process -Filter "ProcessId = $owner AND ParentProcessId = $($child.ProcessId)") {
                return $owner
            }
        }
    }
}

function Show-ServiceReadiness($State, [string]$HealthUrl, [switch]$Ready) {
    $serverId = Get-ServiceProcessId $State $HealthUrl
    if (-not $serverId) { $serverId = $State.processId }
    $description = "PID $serverId, $($State.environment), $HealthUrl"
    if (-not $Ready -and -not (Test-ServiceReady $HealthUrl)) { throw "Service running but not ready: $description" }
    Write-Output "MCP service ready: $description"
}

function Show-ServiceStatus {
    Assert-NoConflictingRecord
    $state = Read-State
    if (-not $state) { Write-Output 'Windows service is not running.'; exit 3 }
    if (-not (Get-OwnedProcess $state)) { throw 'Stale process record. Run .\service.ps1 stop.' }
    if (-not $state.PSObject.Properties['listener'] -or
        $state.listener -cnotmatch '^\S+ (http://[^\s/?#@]+:[0-9]+(?:/[A-Za-z0-9_-]+)+)$') {
        throw 'Invalid listener record. Use .\service.ps1 restart.'
    }
    $healthUrl = $Matches[1]
    if (Test-ServiceReady $healthUrl) { Show-ServiceReadiness $state $healthUrl -Ready }
    else { throw "Service running but not ready: $healthUrl" }
}

function Show-ServiceLogs {
    $path = Assert-SafePath (Join-Path $script:Runtime 'service.log')
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "No service log: $path" }
    Get-Content -Encoding UTF8 -LiteralPath $path -Tail 100 -Wait
}

function Start-OwnedService([string]$File, [string[]]$Arguments, [string]$ListenHost, [int]$Port, [string]$HealthPath = '', [string]$Environment = 'local', [string]$ProjectName = '', [double]$ShutdownSeconds = 15) {
    $targetHost = $ListenHost
    if ($targetHost -in @('0.0.0.0', '::')) { $targetHost = '127.0.0.1' }
    if ($targetHost.Contains(':')) { $targetHost = "[$targetHost]" }
    $url = "http://${targetHost}:$Port$HealthPath"
    $listener = "$ListenHost $url"
    $state = Read-State
    if ($state) {
        if ($state.PSObject.Properties.Name -contains 'projectName' -and $state.projectName -cne $ProjectName) {
            throw 'Project name changed. Stop the previous service with its original record first.'
        }
        if (Get-OwnedProcess $state) {
            $activeEnvironment = 'local'
            if ($state.PSObject.Properties.Name -contains 'environment') { $activeEnvironment = $state.environment }
            if ($activeEnvironment -ne $Environment) { throw 'Service is running in another environment; use restart to switch.' }
            if (-not $state.PSObject.Properties.Name -contains 'listener' -or $state.listener -cne $listener) {
                throw 'Use restart to switch listener.'
            }
            Show-ServiceReadiness $state $url
            return
        }
        throw 'Stale process record exists; run .\service.ps1 stop first.'
    }
    Assert-Stopped
    if ($Port -lt 1 -or $Port -gt 65535) { throw 'Invalid listening port.' }
    if ([double]::IsNaN($ShutdownSeconds) -or [double]::IsInfinity($ShutdownSeconds) -or $ShutdownSeconds -le 0) { throw 'Invalid shutdown budget.' }
    if (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue) { throw 'Configured port is occupied; no process was changed.' }
    $token = [Guid]::NewGuid().ToString('N')
    $specPath = Join-Path $script:Runtime ($token + '.json')
    Write-Utf8 $specPath (@{ file = $File; arguments = @($Arguments); root = $script:Root } | ConvertTo-Json -Depth 5)
    $shell = Join-Path $PSHOME 'powershell.exe'
    if (-not (Test-Path -LiteralPath $shell)) { $shell = Join-Path $PSHOME 'pwsh.exe' }
    $worker = Join-Path $PSScriptRoot 'worker.ps1'
    # Quoted paths are passed as arguments, never interpolated into executable code.
    $argLine = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -Token {1}' -f $worker, $token
    $child = Start-Process -FilePath $shell -ArgumentList $argLine -WorkingDirectory $script:Root -WindowStyle Hidden -PassThru
    $process = Get-CimInstance Win32_Process -Filter "ProcessId = $($child.Id)"
    if (-not $process) { throw 'Windows worker exited; inspect .runtime/windows/worker.log.' }
    $pendingState = Join-Path $script:Runtime 'service.next.json'
    Write-Utf8 $pendingState (@{ root = $script:Root; projectName = $ProjectName; processId = $child.Id; token = $token; environment = $Environment;
        listener = $listener; shutdownSeconds = $ShutdownSeconds; created = $process.CreationDate.ToUniversalTime().Ticks.ToString(); executable = $process.ExecutablePath } | ConvertTo-Json)
    [IO.File]::Move($pendingState, $script:StatePath)
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    do {
        if (-not (Get-OwnedProcess (Read-State))) { throw 'Service exited; inspect .runtime/windows/service.log and worker.log. Record retained.' }
        if (Test-ServiceReady $url) {
            Show-ServiceReadiness (Read-State) $url -Ready
            Write-Output "Log: $($script:Runtime)/service.log"
            Write-Output 'Running in background. Follow with .\service.ps1 logs. Stop with .\service.ps1 stop'
            return
        }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $deadline)
    throw 'Readiness timed out; process record and logs retained. Use .\service.ps1 stop.'
}

function Remove-Outputs([string[]]$Names) {
    Assert-Stopped
    $targets = @($Names | ForEach-Object { Assert-SafePath (Join-Path $script:Root $_) })
    # Check all descendants before deleting anything. Never traverse a junction during recursive deletion.
    foreach ($target in $targets) {
        if (Test-Path -LiteralPath $target -PathType Container) {
            $pending = New-Object 'Collections.Generic.Queue[string]'; $pending.Enqueue($target)
            while ($pending.Count) {
                foreach ($item in Get-ChildItem -LiteralPath $pending.Dequeue() -Force) {
                    # Parent paths were checked before enqueueing. Inspect each child once;
                    # repeatedly walking all ancestors is prohibitively slow for node_modules.
                    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Refusing a symbolic link or directory junction in cleanup output.' }
                    if ($item.PSIsContainer) { $pending.Enqueue($item.FullName) }
                }
            }
        }
    }
    foreach ($target in $targets) {
        if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
    }
}

function Write-Manifest([string]$Directory, [string]$Name = 'MANIFEST.sha256') {
    $directoryPath = Assert-SafePath $Directory
    $lines = @(Get-ChildItem -LiteralPath $directoryPath -File -Recurse | Where-Object { $_.Name -ne $Name } |
        Sort-Object FullName | ForEach-Object {
            $null = Assert-SafePath $_.FullName
            $relative = $_.FullName.Substring($directoryPath.Length + 1).Replace('\', '/')
            '{0}  ./{1}' -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant(), $relative
        })
    Write-Utf8 (Join-Path $directoryPath $Name) (($lines -join "`n") + "`n")
}

function Invoke-WindowsAction([string]$Action, [string]$Environment = 'local') {
    $lock = Enter-ControlLock
    $originalDirectory = Get-Location
    # Dotenv/UV/Python changes belong to this invocation, including when called from an interactive shell.
    $before = @{}; Get-ChildItem Env: | ForEach-Object { $before[$_.Name] = $_.Value }
    try {
        Set-Location -LiteralPath $script:Root
        if ($Action -eq 'stop') { Stop-OwnedService; return }
        if ($Action -eq 'restart') { Stop-OwnedService; $Action = 'start' }
        if ($Action -ne 'start') { Assert-Stopped }
        $contracts = Join-Path $PSScriptRoot 'tests/control.tests.ps1'
        if ($Action -eq 'verify' -and (Test-Path -LiteralPath $contracts)) {
            $shell = Join-Path $PSHOME 'powershell.exe'
            if (-not (Test-Path -LiteralPath $shell)) { $shell = Join-Path $PSHOME 'pwsh.exe' }
            Invoke-Tool $shell @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $contracts)
        }
        Invoke-ProjectAction $Action $Environment
    } finally {
        Set-Location -LiteralPath $originalDirectory.Path
        Get-ChildItem Env: | Where-Object { -not $before.ContainsKey($_.Name) } | ForEach-Object { Remove-Item -LiteralPath ('Env:' + $_.Name) }
        foreach ($key in $before.Keys) { [Environment]::SetEnvironmentVariable($key, $before[$key], 'Process') }
        $lock.Dispose()
    }
}
