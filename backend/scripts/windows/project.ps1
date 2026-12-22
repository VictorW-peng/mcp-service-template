function Get-PythonEnvironment {
    $script:Venv = Join-Path $script:Root '.venv'
    # The virtual environment must stay inside this program and must never be a link or junction.
    if (Test-Path -LiteralPath $script:Venv) {
        if ((Get-Item -LiteralPath $script:Venv -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Refusing a linked virtual environment.' }
    }
    $script:Python = Join-Path $script:Venv 'Scripts/python.exe'
    $env:UV_PROJECT_ENVIRONMENT = $script:Venv
    $env:PYTHONPATH = Join-Path $script:Root 'src'
    $env:PYTHONUTF8 = '1'
    $env:UV_NO_PYTHON_DOWNLOADS = '1'
    $script:Uv = Require-Tool 'uv.exe'
}

function Get-PythonDigest {
    $names = @('pyproject.toml', 'uv.lock')
    if (Test-Path -LiteralPath (Join-Path $script:Root 'uv.toml')) { $names += 'uv.toml' }
    return Get-Digest $names
}

function Assert-PythonReady {
    Get-PythonEnvironment
    if (-not (Test-Path -LiteralPath $script:Python)) { throw 'Run .\dev.ps1 install first in this Windows environment.' }
    $stamp = Join-Path $script:Venv '.windows-dependencies.sha256'
    if (-not (Test-Path -LiteralPath $stamp) -or (Get-Content -Encoding UTF8 -LiteralPath $stamp -Raw).Trim() -ne (Get-PythonDigest)) {
        throw 'Dependency metadata changed or receipt is missing; run .\dev.ps1 install.'
    }
    Invoke-Tool $script:Python @('-c', 'import sys; assert sys.platform == "win32" and sys.version_info[:2] == (3,13)')
}

function Install-Python {
    Get-PythonEnvironment
    if ((Test-Path -LiteralPath $script:Venv) -and -not (Test-Path -LiteralPath $script:Python)) { throw 'Incompatible Windows virtual environment; preserve it and choose a fresh directory.' }
    if (-not (Test-Path -LiteralPath $script:Python)) {
        Invoke-Tool $script:Uv @('venv', '--python', '3.13', '--no-python-downloads', $script:Venv)
    }
    Invoke-Tool $script:Python @('-c', 'import sys; assert sys.platform == "win32" and sys.version_info[:2] == (3,13)')
    if ($script:RefreshLock) { Invoke-Tool $script:Uv @('lock') }
    Invoke-Tool $script:Uv @('lock', '--check', '--offline')
    $requirements = Join-Path $script:Runtime 'requirements.windows.txt'
    $export = @('export', '--quiet', '--offline', '--frozen', '--all-groups', '--no-emit-project', '--no-header', '--no-annotate', '--format', 'requirements.txt', '--output-file', $requirements)
    Invoke-Tool $script:Uv $export
    if (Select-String -LiteralPath $requirements -Pattern '://| @ |^-e |^[./~]|^--' -Quiet) { throw 'Only hashed registry dependencies are supported.' }
    # Synchronize only from the committed lock export; never resolve or upgrade dependencies here.
    $syncArgs = @('pip', 'sync', '--python', $script:Python, '--require-hashes', $requirements)
    $wheels = Join-Path $script:Root 'wheels'
    if (Test-Path -LiteralPath $wheels) { $syncArgs += @('--no-index', '--find-links', $wheels) }
    Invoke-Tool $script:Uv $syncArgs
    Invoke-Tool $script:Uv @('pip', 'check', '--python', $script:Python)
    [IO.File]::WriteAllText((Join-Path $script:Venv '.windows-dependencies.sha256'), (Get-PythonDigest), $script:Utf8)
    Write-Output 'Windows Python dependencies installed from uv.lock.'
}

function Verify-Python {
    Assert-PythonReady
    Invoke-Tool $script:Uv @('lock', '--check', '--offline')
    Invoke-Tool $script:Python @('-m', 'ruff', 'check', 'src', 'scripts', 'tests')
    Invoke-Tool $script:Python (@('-m', 'pytest', '-q') + $script:VerifyOptions)
}

function Get-ServiceLaunch([string]$Environment) {
    if ($Environment -notin @('local', 'test')) { throw 'Production is managed by the external delivery process.' }
    if (-not (Test-Path -LiteralPath (Join-Path $script:Root ".env.$Environment"))) { throw 'Required canonical environment configuration is missing.' }
    $env:APP_ENV = $Environment
    $loader = 'from app.core.config import load_settings; s=load_settings(); print(s.server_host); print(s.server_port); print(s.mcp_shutdown_timeout_seconds); print(s.observability_audit_drain_timeout_seconds)'
    $details = (Invoke-Tool $script:Python @('-c', $loader) -Capture) -split "\r?\n"
    if (@($details).Count -ne 4) { throw 'Application configuration validation failed.' }
    $listenHost = [string]$details[0]; $port = [int]$details[1]
    $shutdownSeconds = [double]::Parse([string]$details[2], [Globalization.CultureInfo]::InvariantCulture)
    $graceSeconds = [int][Math]::Ceiling($shutdownSeconds)
    $shutdownSeconds += [double]::Parse([string]$details[3], [Globalization.CultureInfo]::InvariantCulture)
    $arguments = @('-u', '-m', 'uvicorn', '--no-access-log', 'app.main:app', '--app-dir', (Join-Path $script:Root 'src'), '--host', $listenHost, '--port', [string]$port, '--timeout-graceful-shutdown', [string]$graceSeconds)
    return @{ Host = $listenHost; Port = $port; ShutdownSeconds = $shutdownSeconds; Arguments = $arguments }
}

function Invoke-ProjectAction([string]$Action, [string]$Environment) {
    switch ($Action) {
        'install' { Install-Python }
        'verify' { Verify-Python }
        'build' {
            Assert-PythonReady
            Invoke-Tool $script:Uv @('lock', '--check', '--offline')
            Invoke-Tool $script:Python @('scripts/build_artifact.py', $Environment)
        }
        'clean' {
            $targets = @('dist', '.pytest_cache', '.ruff_cache', '.mypy_cache', '__pycache__')
            foreach ($folder in @('src', 'scripts', 'tests')) {
                $path = Assert-SafePath (Join-Path $script:Root $folder)
                if (Test-Path -LiteralPath $path) {
                    $targets += @(Get-ChildItem -LiteralPath $path -Directory -Recurse -Filter '__pycache__' | ForEach-Object { $_.FullName.Substring($script:Root.Length + 1) })
                }
            }
            Remove-Outputs $targets
            Write-Output 'Build/check outputs removed; configuration, virtual environment and runtime retained.'
        }
        'run' {
            Assert-PythonReady
            $launch = Get-ServiceLaunch $Environment
            $arguments = [string[]]$launch.Arguments
            & $script:Python @arguments
            exit $LASTEXITCODE
        }
        'start' {
            Assert-PythonReady
            $launch = Get-ServiceLaunch $Environment
            $projectName = Invoke-Tool $script:Python @('-I', 'scripts/template.py', 'project-name') -Capture
            Start-OwnedService $script:Python ([string[]]$launch.Arguments) $launch.Host $launch.Port '/health/readiness' -Environment $Environment -ProjectName $projectName -ShutdownSeconds $launch.ShutdownSeconds
        }
        default { throw 'Unsupported action.' }
    }
}
