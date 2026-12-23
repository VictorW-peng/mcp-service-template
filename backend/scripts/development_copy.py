"""Disposable test projects only. These are never the release allowlist."""

from pathlib import Path
import shutil
import subprocess

FIXTURE_SOURCE = (
    "--template-repository",
    "https://example.org/fixtures/template",
    "--template-commit",
    "a" * 40,
)


def copy_project(root: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    for name in (
        "template.json",
        "pyproject.toml",
        "uv.toml",
        "uv.lock",
        ".python-version",
        "dev.sh",
        "dev.ps1",
        ".env.local",
        ".env.test",
        ".env.production",
        ".gitignore",
        "Dockerfile",
        ".dockerignore",
        "compose.yaml",
        "compose.override.yaml",
    ):
        shutil.copyfile(root / name, dest / name)
    for name in ("src", "scripts", "deploy", "tests"):
        shutil.copytree(
            root / name,
            dest / name,
            ignore=shutil.ignore_patterns("__pycache__", ".*", "*.pyc", "*.log"),
            symlinks=True,
        )


def tag_fixture(root: Path):
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "fixture"], ["tag", "v1.0.0"]):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=test@example.org",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgsign=false",
                *args,
            ],
            cwd=root,
            check=True,
        )
