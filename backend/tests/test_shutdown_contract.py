from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def test_linux_start_records_the_shutdown_window_and_bounds_asgi_wait():
    start = (ROOT / "scripts/linux/service.sh").read_text(encoding="utf-8")
    stop = start
    assert "--timeout-graceful-shutdown" in start
    assert "mcp_shutdown_timeout_seconds" in start
    assert "wait-seconds" in start and "wait-seconds" in stop
    assert "WAIT_SECONDS" in stop


def test_windows_start_records_budget_and_uses_it_for_job_wait():
    project = (ROOT / "scripts/windows/project.ps1").read_text(encoding="utf-8-sig")
    common = (ROOT / "scripts/windows/common.ps1").read_text(encoding="utf-8-sig")
    worker = (ROOT / "scripts/windows/worker.ps1").read_text(encoding="utf-8-sig")
    job = (ROOT / "scripts/windows/process-job.cs").read_text(encoding="utf-8")
    assert "mcp_shutdown_timeout_seconds" in project
    assert "--timeout-graceful-shutdown" in project
    assert "shutdownSeconds" in common
    assert "Get-ShutdownBudgets" in common and "Get-ShutdownBudgets" in worker
    assert "InnerWaitMs" in worker
    assert "public void Stop(int waitMs" in job


def test_linux_lifecycle_scripts_parse_when_bash_is_available():
    bash = shutil.which("bash")
    if bash is None:
        return
    result = subprocess.run(
        [
            bash,
            "-n",
            str(ROOT / "dev.sh"),
            str(ROOT / "scripts/linux/service.sh"),
            str(ROOT / "scripts/linux/project.sh"),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
