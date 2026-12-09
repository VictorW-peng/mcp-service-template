$script:PythonKind = 'mcp'

function Get-PythonEnvironment {
    $script:Venv = Join-Path $script:Root '.venv-windows'
    if ($script:PythonKind -eq 'service' -and $env:SERVICE_VENV) { $script:Venv = [IO.Path]::GetFullPath($env:SERVICE_VENV) }
    # An explicit environment outside the source tree is allowed, but may never be cleaned by these scripts.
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
    if (-not (Test-Path -LiteralPath $script:Python)) { throw 'Run windows/install.ps1 first in this Windows environment.' }
    $stamp = Join-Path $script:Venv '.windows-dependencies.sha256'
    if (-not (Test-Path -LiteralPath $stamp) -or (Get-Content -Encoding UTF8 -LiteralPath $stamp -Raw).Trim() -ne (Get-PythonDigest)) {
        throw 'Dependency metadata changed or receipt is missing; run windows/install.ps1.'
    }
    Invoke-Tool $script:Python @('-c', 'import sys; assert sys.platform == "win32" and sys.version_info[:2] == (3,13)')
}

function Install-Python([string]$Mode) {
    Get-PythonEnvironment
    if ((Test-Path -LiteralPath $script:Venv) -and -not (Test-Path -LiteralPath $script:Python)) { throw 'Incompatible Windows virtual environment; preserve it and choose a fresh directory.' }
    if (-not (Test-Path -LiteralPath $script:Python)) {
        Invoke-Tool $script:Uv @('venv', '--python', '3.13', '--no-python-downloads', $script:Venv)
    }
    Invoke-Tool $script:Python @('-c', 'import sys; assert sys.platform == "win32" and sys.version_info[:2] == (3,13)')
    if ($script:PythonKind -eq 'backend') { Invoke-Tool $script:Python @('scripts/check_dependency_lock.py', '--project', $script:Root) }
    Invoke-Tool $script:Uv @('lock', '--check', '--offline')
    $requirements = Join-Path $script:Runtime 'requirements.windows.txt'
    $export = @('export', '--quiet', '--offline', '--frozen', '--all-groups', '--no-emit-project', '--no-header', '--no-annotate', '--format', 'requirements.txt', '--output-file', $requirements)
    if ($script:PythonKind -eq 'service' -and $Mode -eq 'http') { $export += @('--extra', 'http') }
    Invoke-Tool $script:Uv $export
    if (Select-String -LiteralPath $requirements -Pattern '://| @ |^-e |^[./~]|^--' -Quiet) { throw 'Only hashed registry dependencies are supported.' }
    # Synchronize only from the committed lock export; never resolve or upgrade dependencies here.
    $syncArgs = @('pip', 'sync', '--python', $script:Python, '--require-hashes', $requirements)
    $wheels = Join-Path $script:Root 'wheels'
    if (Test-Path -LiteralPath $wheels) { $syncArgs += @('--no-index', '--find-links', $wheels) }
    Invoke-Tool $script:Uv $syncArgs
    Invoke-Tool $script:Uv @('pip', 'check', '--python', $script:Python)
    [IO.File]::WriteAllText((Join-Path $script:Venv '.windows-dependencies.sha256'), (Get-PythonDigest), $script:Utf8)
    [IO.File]::WriteAllText((Join-Path $script:Venv '.service-mode'), $Mode, $script:Utf8)
    Write-Output 'Windows Python dependencies installed from uv.lock.'
}

function Verify-Python {
    Assert-PythonReady
    Invoke-Tool $script:Uv @('lock', '--check', '--offline')
    if ($script:PythonKind -eq 'backend') {
        Invoke-Tool $script:Python @('scripts/check_dependency_lock.py', '--project', $script:Root)
        Invoke-Tool $script:Python @('-m', 'ruff', 'check', '.')
    } else { Invoke-Tool $script:Python @('-m', 'ruff', 'check', 'src', 'scripts', 'tests') }
    Invoke-Tool $script:Python @('-m', 'pytest', '-q')
}

function Build-PythonBackend([string]$Environment) {
    Assert-PythonReady
    Invoke-Tool $script:Uv @('lock', '--check', '--offline')
    Invoke-Tool $script:Python @('scripts/check_dependency_lock.py', '--project', $script:Root)
    Import-DataEnv (Join-Path $script:Root 'build.env') -Required
    $dependencyMode = 'wheels'
    if ($env:BACKEND_DEPENDENCY_MODE) { $dependencyMode = $env:BACKEND_DEPENDENCY_MODE }
    if ($dependencyMode -notin @('wheels', 'index')) { throw 'BACKEND_DEPENDENCY_MODE must be wheels or index.' }
    Remove-Outputs @('dist')
    $dist = Join-Path $script:Root 'dist'; $null = [IO.Directory]::CreateDirectory($dist)
    foreach ($name in @('src', 'scripts', 'docs', 'windows')) {
        Copy-Item -LiteralPath (Join-Path $script:Root $name) -Destination (Join-Path $dist $name) -Recurse
    }
    foreach ($name in @('pyproject.toml', 'uv.lock', 'README.md')) { Copy-Item -LiteralPath (Join-Path $script:Root $name) -Destination $dist }
    Copy-Item -LiteralPath (Join-Path $script:Root ".env.$Environment") -Destination (Join-Path $dist '.env')
    Write-Utf8 (Join-Path $dist 'BUILD_ENV') "$Environment`n"
    Write-Utf8 (Join-Path $dist 'DEPENDENCY_MODE') "$dependencyMode`n"
    $requirements = Join-Path $dist 'requirements.txt'
    Invoke-Tool $script:Uv @('export', '--quiet', '--offline', '--frozen', '--no-dev', '--no-emit-project', '--format', 'requirements.txt', '--output-file', $requirements)
    if ($dependencyMode -eq 'wheels') {
        # uv performs cross-platform marker evaluation as well as wheel selection.
        # pip download on a Windows host would evaluate some markers for Windows.
        $wheelScript = Join-Path $PSScriptRoot 'collect_linux_wheels.py'
        Invoke-Tool $script:Python @($wheelScript, $requirements, (Join-Path $dist 'wheels'), $script:Uv)
    }
    Get-ChildItem -LiteralPath $dist -Directory -Recurse | Where-Object { $_.Name -in @('__pycache__', '.pytest_cache', '.ruff_cache') } |
        Sort-Object { $_.FullName.Length } -Descending | ForEach-Object { $null = Assert-SafePath $_.FullName; Remove-Item -LiteralPath $_.FullName -Recurse -Force }
    Get-ChildItem -LiteralPath $dist -Filter '*.sh' -File -Recurse | ForEach-Object {
        Write-Utf8 $_.FullName ([IO.File]::ReadAllText($_.FullName).Replace("`r`n", "`n"))
    }
    Write-Manifest $dist
    Write-Output 'Python backend artifact created; wheels target Linux x86_64 / CPython 3.13.'
}

function Invoke-ProjectAction([string]$Action, [string]$Environment, [string]$Mode, [switch]$CheckRegistry) {
    if ($CheckRegistry) { throw '-CheckRegistry is only supported by frontend installation.' }
    switch ($Action) {
        'install' { Install-Python $Mode }
        'verify' { Verify-Python }
        'build' {
            if ($script:PythonKind -eq 'backend') { Build-PythonBackend $Environment }
            elseif ($script:PythonKind -eq 'mcp') { Assert-PythonReady; Invoke-Tool $script:Uv @('lock', '--check', '--offline'); Invoke-Tool $script:Python @('scripts/build_artifact.py', $Environment) }
            else { Assert-PythonReady; Invoke-Tool $script:Uv @('lock', '--check', '--offline'); Invoke-Tool $script:Python @('scripts/package.py') }
        }
        'clean' {
            $targets = @('dist', '.pytest_cache', '.ruff_cache', '.mypy_cache', '__pycache__')
            foreach ($folder in @('src', 'scripts', 'tests', 'windows')) {
                $path = Assert-SafePath (Join-Path $script:Root $folder)
                if (Test-Path -LiteralPath $path) {
                    $targets += @(Get-ChildItem -LiteralPath $path -Directory -Recurse -Filter '__pycache__' | ForEach-Object { $_.FullName.Substring($script:Root.Length + 1) })
                }
            }
            Remove-Outputs $targets
            Write-Output 'Build/check outputs removed; configuration, virtual environment and runtime retained.'
        }
        'start' {
            Assert-PythonReady
            if ($Environment -notin @('local', 'test')) { throw 'Production is managed by the external delivery process.' }
            $argsList = @(); $health = '/health'
            if ($script:PythonKind -eq 'service') {
                if ((Get-Content -Encoding UTF8 -LiteralPath (Join-Path $script:Venv '.service-mode') -Raw).Trim() -ne 'http') { throw 'HTTP mode required; run windows/install.ps1 http.' }
                Import-DataEnv (Join-Path $script:Root ".env.$Environment")
                $env:SERVICE_ENV = $Environment
                if (-not $env:SERVICE_HOST) { $env:SERVICE_HOST = '127.0.0.1' }
                if (-not $env:SERVICE_PORT) { $env:SERVICE_PORT = '18083' }
                if ($env:SERVICE_HOST -ne '127.0.0.1') { throw 'Standalone development scripts bind to 127.0.0.1.' }
                $listenHost = $env:SERVICE_HOST; $port = [int]$env:SERVICE_PORT
                $argsList = @('-m', 'service_app', 'serve')
            } else {
                if (-not (Test-Path -LiteralPath (Join-Path $script:Root ".env.$Environment"))) { throw 'Required canonical environment configuration is missing.' }
                $env:APP__ENV = $Environment
                $loader = 'from app.core.config import get_settings; s=get_settings()'
                if ($script:PythonKind -eq 'mcp') { $loader = 'from app.core.config import load_settings; s=load_settings()' }
                $details = (Invoke-Tool $script:Python @('-c', ($loader + '; print(s.server.host); print(s.server.port)')) -Capture) -split "\r?\n"
                if (@($details).Count -ne 2) { throw 'Application configuration validation failed.' }
                $listenHost = [string]$details[0]; $port = [int]$details[1]
                $argsList = @('-m', 'uvicorn', 'app.main:app', '--app-dir', (Join-Path $script:Root 'src'), '--host', $listenHost, '--port', [string]$port)
                if ($script:PythonKind -eq 'backend') { if ($Environment -eq 'local') { $argsList += '--reload' }; $health = '/health/liveness' }
            }
            Start-OwnedService $script:Python $argsList $listenHost $port $health -Environment $Environment
        }
        default { throw 'Unsupported action.' }
    }
}
