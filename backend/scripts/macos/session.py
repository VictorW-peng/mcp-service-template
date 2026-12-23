"""Darwin session leader identity, checked without reading process secrets."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
RECORD = ROOT / ".runtime/darwin.json"


def inspect(pid):
    fields = subprocess.check_output(
        ["ps", "-ww", "-p", str(pid), "-o", "uid=,pgid=,lstart=,command="],
        env={"LC_ALL": "C", "PATH": "/bin:/usr/bin"},
        text=True,
    ).split(None, 7)
    if len(fields) != 8 or int(fields[0]) != os.getuid() or int(fields[1]) != pid:
        raise ValueError
    return fields[2:7], fields[7].rstrip()


def launch(command):
    os.setsid()
    pid = os.getpid()
    started, _ = inspect(pid)
    record = dict(
        pid=pid,
        started=started,
        args=command[1:],
        root=str(ROOT),
        env=os.environ["APP_ENV"],
        listener=os.environ["MCP_TEMPLATE_MANAGED_LISTENER"],
    )
    with tempfile.NamedTemporaryFile(dir=RECORD.parent, delete=False, mode="w") as stream:
        json.dump(record, stream)
    os.replace(stream.name, RECORD)
    os.execv(command[0], command)


def verify(pid):
    if RECORD.is_symlink():
        raise ValueError
    record = json.loads(RECORD.read_bytes())
    started, command = inspect(pid)
    args = record["args"]
    if (
        record["pid"] != pid
        or record["started"] != started
        or record["root"] != str(ROOT)
        or args[:6] != ["-u", "-m", "uvicorn", "app.main:app", "--app-dir", str(ROOT / "src")]
        or not command.endswith(" " + " ".join(args))
    ):
        raise ValueError
    print("APP_ENV=" + record["env"])
    print("MCP_TEMPLATE_MANAGED_LISTENER=" + record["listener"])


if __name__ == "__main__":
    try:
        if sys.argv[1] == "start":
            launch(sys.argv[2:])
        else:
            verify(int(sys.argv[1]))
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError):
        sys.exit(1)
