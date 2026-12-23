"""Select a service subtree from a pinned Git commit and publish verified files."""

import gzip
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

from app.core.identity import application_identity
from app.core.environment import standard_files
from template import check

COMMON = {
    "template.json",
    "application.json",
    "pyproject.toml",
    "uv.toml",
    "uv.lock",
    ".env.local",
    ".env.test",
    ".env.production",
    "scripts/template.py",
    "src/app/main.py",
    "src/app/core/identity.py",
    "src/app/core/environment.py",
    "src/app/core/preflight.py",
    "src/app/core/application.py",
    "src/app/core/config.py",
    "src/app/modules/application.py",
}
SOURCE = {
    ".python-version",
    "service.sh",
    "scripts/linux/project.sh",
    "scripts/linux/service.sh",
    "deploy/source/mcp.service.in",
}
IMAGE = {"Dockerfile", ".dockerignore"}
COMPOSE = {"deploy/compose/deploy.sh", "deploy/compose/compose.yaml"}
RESOURCES = {".json", ".yaml", ".yml", ".sql", ".txt", ".md", ".html", ".jinja2"}


def runtime_file(path: PurePosixPath) -> bool:
    parts = path.parts
    if (
        not parts
        or parts[0] != "src"
        or any(
            p.startswith(".") or p in {"__pycache__", "tests", "dist", "examples", "docs"}
            for p in parts
        )
    ):
        return False
    return path.suffix == ".py" or (
        len(parts) >= 6
        and parts[:3] == ("src", "app", "modules")
        and parts[4] == "resources"
        and path.suffix in RESOURCES
    )


def git(root, *args):
    result = subprocess.run(["git", "--no-replace-objects", *args], cwd=root, capture_output=True)
    if result.returncode:
        raise ValueError(f"Git {args[0]} failed. Check repository and tag")
    return result.stdout


def fixed_tree(root: Path, tag: str) -> tuple[str, str]:
    commit = git(root, "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}").decode().strip()
    if git(root, "rev-parse", "HEAD").decode().strip() != commit:
        raise ValueError("HEAD differs from tag")
    if git(root, "status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"):
        raise ValueError("Clean the entire repository before release")
    prefix = git(root, "rev-parse", "--show-prefix").decode().rstrip("\n").rstrip("/")
    return commit, f"{commit}:{prefix}" if prefix else commit


def collect(root: Path, tree: str, purpose: str) -> dict[str, bytes]:
    required = COMMON | (SOURCE if purpose == "source" else IMAGE | COMPOSE)
    paths = sorted({p.split("/")[0] for p in required})
    repo = Path(git(root, "rev-parse", "--show-toplevel").decode().rstrip("\n"))
    archive = git(repo, "archive", "--format=tar", tree, "--", *paths)
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        for member in bundle:
            name = member.name
            path = PurePosixPath(name)
            if (
                path.is_absolute()
                or ".." in path.parts
                or str(path) != name
                or "\\" in name
                or not name.isprintable()
                or name in files
            ):
                raise ValueError("Invalid or duplicate archive member")
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("Links and special files are forbidden")
            if name in required or runtime_file(path):
                stream = bundle.extractfile(member)
                if stream is None:
                    raise ValueError("Unreadable archive member")
                data = stream.read()
                files[name] = data.replace(b"\r\n", b"\n") if name.endswith(".sh") else data
    for name in sorted(required):
        if not files.get(name):
            raise ValueError(f"Missing or empty release file: {name}")
    return files


def validate(files, version, commit, source):
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory)
        for name, data in files.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        check(stage, standard_files(stage))
        identity = application_identity(stage)
        if "commit" not in identity["template"]:
            raise ValueError("Complete template provenance before release")
        if version != identity["version"]:
            raise ValueError("Tag must match application.json version")
        if source:
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith("UV_") or k == "UV_CACHE_DIR"
            }
            result = subprocess.run(
                [
                    "uv",
                    "export",
                    "--config-file",
                    "uv.toml",
                    "--offline",
                    "--locked",
                    "--no-python-downloads",
                    "--no-default-groups",
                    "--no-emit-project",
                    "--no-annotate",
                    "--no-header",
                    "--quiet",
                ],
                cwd=stage,
                capture_output=True,
                env=env,
            )
            if result.returncode or any(
                b"://" in line or b" @ " in line or line.startswith((b"-", b".", b"/", b"~"))
                for line in result.stdout.splitlines()
            ):
                raise ValueError("Check uv.lock and registry-only runtime dependencies")
        return dict(identity, commit=commit)


def write_tar(stream, files, prefix=""):
    with tarfile.open(fileobj=stream, mode="w|") as bundle:
        for path, data in sorted(files.items()):
            member = tarfile.TarInfo(prefix + path)
            member.size = len(data)
            member.mode = 0o755 if path.endswith(".sh") else 0o644
            bundle.addfile(member, io.BytesIO(data))


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def existing(path: Path) -> bool:
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError(f"Expected regular file: {path.name}")
    return path.exists()


def publish_archive(staged: Path, output: Path):
    target = output / staged.name
    checksum = output / (target.name + ".sha256")
    sha = digest(staged)
    expected = f"{sha}  {target.name}\n".encode()
    if existing(checksum) and checksum.read_bytes() != expected:
        raise ValueError("Checksum conflict")
    if existing(target) and digest(target) != sha:
        raise ValueError("Archive conflict")
    if not target.exists():
        os.link(staged, target)
    if not checksum.exists():
        sidecar = staged.parent / "checksum"
        sidecar.write_bytes(expected)
        os.link(sidecar, checksum)
    print("Verified", target, checksum, flush=True)


def source_archive(files, identity, output):
    stem = f"{identity['name']}-{identity['version']}"
    files["release.json"] = (json.dumps(identity, sort_keys=True, indent=2) + "\n").encode()
    files["MANIFEST.sha256"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in sorted(files.items())
    ).encode()
    with tempfile.TemporaryDirectory(dir=output) as directory:
        archive = Path(directory) / (stem + "-source.tar.gz")
        with (
            archive.open("wb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz,
        ):
            write_tar(gz, files, stem + "/")
        publish_archive(archive, output)
