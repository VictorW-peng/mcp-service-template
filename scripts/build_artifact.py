"""Package runtime sources and resources without tests or machine-specific runtime state."""

import gzip
import hashlib
import io
import sys
import tarfile
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from app.core.environment import StandardFile, standard_files
from app.core.identity import project_identity

ROOT_FILES = (
    "template.json",
    "pyproject.toml",
    "uv.lock",
    "uv.toml",
    "README.md",
    "AGENTS.md",
    ".gitignore",
    "install.sh",
    "verify.sh",
    "build.sh",
    "start.sh",
    "restart.sh",
    "stop.sh",
    "clean.sh",
    ".env.local",
    ".env.test",
    ".env.production",
)
SOURCE_DIRECTORIES = ("src", "scripts", "docs", "windows")
OPTIONAL_DIRECTORIES = ("standards",)
EXCLUDED_DIRECTORIES = {
    "tests",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".venv-windows",
    ".runtime",
    ".scratch",
    ".git",
    ".mypy_cache",
}


def release_files(root: Path, configs: list[StandardFile] | None = None) -> dict[str, bytes]:
    # Package exactly the bytes validated, including for standalone builds of derived projects.
    files = {file.path.name: file.text.encode("utf-8") for file in configs or standard_files(root)}
    paths = [root / name for name in ROOT_FILES if name not in files]
    if (root / "application.json").exists():
        paths.append(root / "application.json")
    for directory in (*SOURCE_DIRECTORIES, *OPTIONAL_DIRECTORIES):
        source = root / directory
        if directory in OPTIONAL_DIRECTORIES and not source.exists():
            continue
        if source.is_symlink() or not source.is_dir():
            raise ValueError(f"Expected source directory: {source}")
        for path in source.rglob("*"):
            relative = path.relative_to(source)
            if path in (root / "scripts/verify_derivation.py",root / "scripts/verify_observability.py"):
                continue
            if any(part in EXCLUDED_DIRECTORIES for part in relative.parts):
                continue
            if path.is_symlink():
                raise ValueError(f"Release symlinks are not supported: {path}")
            if path.is_file() and path.suffix in {".py", ".sh", ".ps1", ".cs", ".md", ".html"}:
                paths.append(path)
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected release file: {path}")
        data = path.read_bytes()
        if path.suffix == ".sh":
            data = data.replace(b"\r\n", b"\n")
        files[path.relative_to(root).as_posix()] = data
    return files


def build_artifact(root: Path, environment: str) -> Path:
    if environment not in {"local", "test", "production"}:
        raise ValueError("Environment must be local, test or production")
    configs = standard_files(root)
    project = project_identity(root, configs)
    files = release_files(root, configs)
    name, version = project["name"], project["version"]
    release_name = f"{name}-{version}"
    files["BUILD_ENV"] = f"{environment}\n".encode()
    files["MANIFEST.sha256"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {path}\n" for path, data in sorted(files.items())
    ).encode()
    output = root / "dist"
    if output.is_symlink():
        raise ValueError("dist must not be a symlink")
    output.mkdir(exist_ok=True)
    archive = output / f"{release_name}-{environment}.tar.gz"
    # Temporary output is only promoted after all members have been written successfully.
    with tempfile.TemporaryDirectory(prefix=".build-", dir=output) as temporary:
        staged = Path(temporary) / archive.name
        with (
            staged.open("wb") as raw,
            gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz,
        ):
            with tarfile.open(fileobj=gz, mode="w") as bundle:
                for path, data in sorted(files.items()):
                    member = tarfile.TarInfo(f"{release_name}/{path}")
                    member.size = len(data)
                    member.mode = 0o755 if path.endswith(".sh") else 0o644
                    bundle.addfile(member, io.BytesIO(data))
        checksum = Path(temporary) / f"{archive.name}.sha256"
        checksum.write_text(
            f"{hashlib.sha256(staged.read_bytes()).hexdigest()}  {archive.name}\n",
            encoding="utf-8",
        )
        staged.replace(archive)
        checksum.replace(output / checksum.name)
    return archive


if __name__ == "__main__":
    artifact = build_artifact(Path(__file__).resolve().parents[1], sys.argv[1])
    print(f"MCP source artifact created: {artifact}")
    print(f"Archive checksum: {artifact}.sha256")
