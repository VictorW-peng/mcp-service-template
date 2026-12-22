#Requires -Version 5.1
$ErrorActionPreference = 'Stop'
if (!$args.Count) {
    @'
Usage: .\dev.ps1 <action> [arguments]
  install [--refresh-lock]         Install locked dependencies in .venv
  run [local|test]                Run in foreground (Ctrl+C stops the service)
  start | restart [local|test]    Start or restart in background
  stop | status                   Manage the background service
  logs                            Follow .runtime/windows/service.log (Ctrl+C exits)
  test <pytest selectors>         Run selected tests without stopping
  verify [-Nacos|-All]            Run Ruff and tests (default excludes Nacos)
  build [local|test|production]    Archive the workspace in dist/ (default: production)
  clean                            Clean build and check outputs while stopped
Configuration: .env.local (default) or .env.test. Do not commit local credentials.
'@
    exit 0
}
$action = $args[0]
$arguments = @($args | Select-Object -Skip 1)
. (Join-Path $PSScriptRoot 'scripts/windows/common.ps1')
. (Join-Path $PSScriptRoot 'scripts/windows/project.ps1')

function Stop-InvalidArguments {
    [Console]::Error.WriteLine('Invalid arguments. Run .\dev.ps1 for help.')
    exit 2
}

switch -CaseSensitive ($action) {
    'test' {
        if (!$arguments.Count) { Stop-InvalidArguments }
        Get-PythonEnvironment
        if (-not (Test-Path -LiteralPath $script:Python)) { throw 'Run .\dev.ps1 install first.' }
        exit (Invoke-Tool $script:Python (@('-E', '-X', 'utf8', '-m', 'pytest') + $arguments) -ExitCode)
    }
    'install' {
        if ($arguments.Count -gt 1 -or ($arguments.Count -and $arguments[0] -cne '--refresh-lock')) {
            Stop-InvalidArguments
        }
        $script:RefreshLock = $arguments.Count -eq 1
        Invoke-WindowsAction install
    }
    'build' {
        $target = 'production'
        if ($arguments.Count) { $target = [string]$arguments[0] }
        if ($arguments.Count -gt 1 -or $target -cnotin @('local', 'test', 'production')) { Stop-InvalidArguments }
        Invoke-WindowsAction build -Environment $target
    }
    'verify' {
        if ($arguments.Count -gt 1) { Stop-InvalidArguments }
        $option = if ($arguments.Count) { [string]$arguments[0] } else { '' }
        if ($option -cnotin @('', '-Nacos', '-All', '--nacos', '--all')) { Stop-InvalidArguments }
        $script:VerifyOptions = @()
        if ($option -cin @('-Nacos', '--nacos')) { $script:VerifyOptions = @('--nacos') }
        if ($option -cin @('-All', '--all')) { $script:VerifyOptions = @('--all') }
        Invoke-WindowsAction verify
    }
    { $_ -cin @('run', 'start', 'restart') } {
        $target = 'local'
        if ($arguments.Count -and $arguments[0] -cin @('local', 'test')) {
            $target = [string]$arguments[0]
            $arguments = @($arguments | Select-Object -Skip 1)
        }
        if ($arguments.Count) { Stop-InvalidArguments }
        Invoke-WindowsAction $action -Environment $target
    }
    default {
        if ($arguments.Count) { Stop-InvalidArguments }
        switch -CaseSensitive ($action) {
            'status' { Show-ServiceStatus }
            'logs' { Show-ServiceLogs }
            'stop' { Invoke-WindowsAction stop }
            'clean' { Invoke-WindowsAction clean }
            default { Stop-InvalidArguments }
        }
    }
}
