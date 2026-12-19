"""Check or update the protocol-visible demo tool contract snapshot."""

from __future__ import annotations

import argparse
import asyncio
import difflib
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

DEFAULT_SNAPSHOT = ROOT / "tests/contracts/demo-tools.json"


def _forbidden_nacos_client(settings: Any) -> None:
    raise AssertionError("contract snapshot must not create a Nacos client")


def build_snapshot() -> dict[str, Any]:
    """Read tools/list from a local, Nacos-disabled application."""
    from app.core.application import create_app
    from app.core.config import Settings, read_settings
    from app.core.tool_contract import contract_snapshot

    settings = read_settings(Settings, "local").model_copy(
        update={"nacos_enabled": False, "nacos_required": False}
    )
    app = create_app(settings, nacos_client_factory=_forbidden_nacos_client)
    tools = asyncio.run(app.state.mcp.list_tools())
    return contract_snapshot(tools, settings.app_service_version)


def snapshot_diff(expected: str, actual: str, path: Path) -> str:
    return "".join(
        difflib.unified_diff(
            expected.splitlines(keepends=True),
            actual.splitlines(keepends=True),
            fromfile=str(path),
            tofile="tools/list",
        )
    )


def check_snapshot(path: Path, expected: str | None = None) -> int:
    from app.core.tool_contract import contract_snapshot_text

    actual = expected if expected is not None else contract_snapshot_text(build_snapshot())
    try:
        stored = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        print(f"contract snapshot missing: {path}; run with --write to create it", file=sys.stderr)
        return 1
    if stored == actual:
        print(f"contract snapshot is current: {path}")
        return 0
    print(snapshot_diff(stored, actual, path), end="")
    print("contract snapshot differs; run with --write to accept the change")
    return 1


def write_snapshot(path: Path, snapshot: dict[str, Any] | None = None) -> int:
    from app.core.tool_contract import contract_snapshot_text

    text = contract_snapshot_text(snapshot if snapshot is not None else build_snapshot())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"wrote contract snapshot: {path}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the demo tool contract snapshot; --write updates it explicitly."
    )
    parser.add_argument("--write", action="store_true", help="write the current snapshot")
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=DEFAULT_SNAPSHOT,
        help=argparse.SUPPRESS,
    )
    args = parser.parse_args(argv)
    if args.write:
        return write_snapshot(args.snapshot)
    return check_snapshot(args.snapshot)


if __name__ == "__main__":
    raise SystemExit(main())
