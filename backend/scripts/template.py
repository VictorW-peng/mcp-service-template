"""Offline, one-time derivation and read-only identity checks."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    sys.dont_write_bytecode = True

from app.core.environment import StandardFile, standard_files  # noqa: E402
from app.core.identity import (  # noqa: E402
    application_identity,
    validate_source,
    metrics_namespace,
    project_identity,
    template_identity,
    validate_identity,
)


def _records(root: Path) -> list[Path]:
    runtime = root / ".runtime"
    windows = runtime / "windows"
    if runtime.is_symlink() or windows.is_symlink():
        raise ValueError("Unsafe process record directory")
    return [*runtime.glob("*.pid"), *runtime.glob("*.pid.next"), *windows.glob("service*.json")]


def check(root: Path, files: list[StandardFile]) -> str:
    project = project_identity(root, files)
    template = template_identity(root)
    name, version = project["name"], project["version"]
    derived = (root / "application.json").exists()
    for file in files:
        path, values = file.path, file.values
        service = values["APP_SERVICE_NAME"]
        definition = values["APP_SERVICE_VERSION"]
        metrics = values["OBSERVABILITY_METRICS_NAMESPACE"]
        if derived:
            if not service or service.lower() == template["name"].lower():
                raise ValueError(f"{path.name}: missing or residual APP_SERVICE_NAME")
            if not definition:
                raise ValueError(f"{path.name}: missing APP_SERVICE_VERSION")
            if not metrics or metrics == metrics_namespace(template["name"]):
                raise ValueError(
                    f"{path.name}: missing or residual OBSERVABILITY_METRICS_NAMESPACE"
                )
        validate_identity(service or name, definition or version)
        if metrics and not re.fullmatch(r"[a-zA-Z_:][a-zA-Z0-9_:]*", metrics):
            raise ValueError(f"{path.name}: invalid OBSERVABILITY_METRICS_NAMESPACE")
    if _records(root):
        raise ValueError("Existing process record; stop with the original lifecycle entrypoint")
    warning = ""
    if derived and "commit" not in application_identity(root)["template"]:
        warning = " (legacy manifest, add template source before release)"
    return (
        f"{name} {version}{warning}\n"
        f".runtime/{name}.pid | .runtime/{name}.log | .runtime/windows/service.json"
    )


def original_checkout(root: Path) -> tuple[str, str]:
    # Never infer provenance from an enclosing business repository.
    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=root, text=True, stderr=subprocess.DEVNULL
        ).strip()

    repo = "github.com/VictorW-peng/mcp-service-template"
    try:
        if (
            git("rev-parse", "--show-prefix") == "backend/"
            and git("remote", "get-url", "origin").removesuffix(".git")
            in {"https://" + repo, "git@github.com:VictorW-peng/mcp-service-template"}
            and git("ls-files", "--error-unmatch", "template.json")
            and not git("status", "--porcelain", "--untracked-files=all")
        ):
            return "https://" + repo, git("rev-parse", "HEAD")
    except (OSError, subprocess.CalledProcessError):
        pass
    raise ValueError(
        "Cannot confirm template origin. Supply --template-repository and --template-commit"
    )


def initialize(
    root: Path, name: str, version: str, repository: str | None, commit: str | None
) -> None:
    validate_identity(name, version)
    manifest = root / "application.json"
    if manifest.exists() or manifest.is_symlink():
        raise ValueError("application.json already exists")
    template = template_identity(root)
    if name.lower() == template["name"].lower() or metrics_namespace(name) == metrics_namespace(
        template["name"]
    ):
        raise ValueError("Choose an independent project name")
    files = standard_files(root)
    check(root, files)
    if repository is None and commit is None:
        repository, commit = original_checkout(root)
    validate_source(repository or "", commit or "")
    template.update(repository=repository or "", commit=commit or "")
    updates = {
        "APP_SERVICE_NAME": name,
        "APP_SERVICE_VERSION": version,
        "OBSERVABILITY_METRICS_NAMESPACE": metrics_namespace(name),
    }
    contents = {}
    for file in files:
        path, text = file.path, file.text
        for key, value in updates.items():
            text = re.sub(rf"^{key}=[^\r\n]*", f"{key}={value}", text, flags=re.M)
        contents[path] = text
    data = {"name": name, "version": version, "template": template}
    contents[manifest] = json.dumps(data, indent=2) + "\n"

    with TemporaryDirectory(dir=root, prefix=".derive-") as directory:
        stage = Path(directory)
        backups = stage / "original"
        backups.mkdir()
        for file in files:
            (backups / file.path.name).write_bytes(file.text.encode("utf-8"))
        for path, text in contents.items():
            (stage / path.name).write_bytes(text.encode("utf-8"))
        promoted = []
        try:
            for path in contents:
                (stage / path.name).replace(path)
                promoted.append(path)
        except BaseException:
            for path in reversed(promoted):
                (backups / path.name).replace(path)
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("name")
    init.add_argument("version")
    init.add_argument("--template-repository")
    init.add_argument("--template-commit")
    commands.add_parser("check")
    commands.add_parser("project-name")
    args = parser.parse_args()
    try:
        if args.command == "project-name":
            print(project_identity(ROOT)["name"])
        elif args.command == "init":
            initialize(
                ROOT, args.name, args.version, args.template_repository, args.template_commit
            )
            print(f"Initialized {args.name} {args.version}")
        else:
            print(check(ROOT, standard_files(ROOT)))
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Identity check failed: {error}\n")


if __name__ == "__main__":
    main()
