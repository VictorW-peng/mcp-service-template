"""Offline MCP-06 acceptance. Run from the development checkout."""

import argparse
import asyncio
import io
import json
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def isolated(samples, baseline=None):
    # The optional baseline must be a trusted checkout of this project.
    source = baseline or ROOT
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.upper().startswith(
            (
                "MCP_",
                "APP_",
                "SERVER_",
                "OBSERVABILITY_",
                "NACOS_",
                "SECURITY_",
                "PYTHON",
                "SHARED_",
            )
        )
    }
    with tempfile.TemporaryDirectory() as directory:
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                __file__,
                "--worker",
                str(samples),
                str(source),
                str(int(bool(baseline))),
            ],
            capture_output=True,
            cwd=directory,
            env=env,
            timeout=180,
        )
    if proc.returncode or b"private-marker" in proc.stdout + proc.stderr:
        raise ValueError("probe failed")
    return json.loads(proc.stdout)


def worker(samples, source, baseline):
    sys.path[:0] = [str(Path(source) / "src"), str(ROOT)]
    sys.modules["v2.nacos"] = None
    output = io.StringIO()
    with redirect_stdout(output), redirect_stderr(output):
        from app.core import config
        from tests.support.observability import SECRET, benchmark, check_batch
        from tests.support.protocol import forbid_nacos

        config.SERVICE_ROOT = Path.cwd()
        with forbid_nacos():
            if samples:
                result = asyncio.run(benchmark(samples, baseline=baseline))
                if not baseline:
                    result["slow"] = asyncio.run(benchmark(samples, slow=True))
            else:
                result = asyncio.run(check_batch())
        assert all(
            s not in output.getvalue() for s in ("private-marker", "protocol-test-token", SECRET)
        )
    print(json.dumps(result))


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid verification options. Use --help.\n")


def main():
    if sys.argv[1:2] == ["--worker"]:
        worker(int(sys.argv[2]), sys.argv[3], bool(int(sys.argv[4])))
        return
    parser = SafeParser()
    parser.add_argument("--stress", type=int, default=0)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.stress and not 100 <= args.stress <= 1000:
        parser.error("expected 100-1000 samples")
    if args.baseline and not args.stress:
        parser.error("baseline requires --stress")
    report = isolated(args.stress)
    if args.baseline:
        base = isolated(args.stress, args.baseline.resolve())
        report.update(
            baseline_ms=base["p95_ms"], delta_ms=round(report["p95_ms"] - base["p95_ms"], 3)
        )
    print(
        json.dumps(
            dict(stage="stress" if args.stress else "protocol", sdk=version("mcp"), **report)
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("MCP-06 acceptance failed (T31/T32)")
