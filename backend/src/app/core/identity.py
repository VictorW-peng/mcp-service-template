"""Stable release identity for the runtime, lifecycle scripts and packager. Stdlib only."""

import json
import re
import tomllib
from pathlib import Path

from app.core.environment import StandardFile, standard_files


def validate_identity(name: str, version: str) -> None:
    if (
        not isinstance(name, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", name)
        or name.endswith(".")
        or ".." in name
        or re.fullmatch(r"CON|AUX|PRN|NUL|COM[1-9]|LPT[1-9]", name.split(".")[0], re.I)
    ):
        raise ValueError("Invalid project or service name")
    if (
        not isinstance(version, str)
        or len(version) > 80
        or not re.fullmatch(r"[0-9][A-Za-z0-9]*(?:[._+-][A-Za-z0-9]+)*", version)
    ):
        raise ValueError("Invalid release version")


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate manifest field")
    return fields


def _manifest(path: Path, keys: set[str]) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular file: {path.name}")
    try:
        data = json.loads(path.read_bytes(), object_pairs_hook=_unique_fields)
        if not isinstance(data, dict) or set(data) != keys:
            raise ValueError
        validate_identity(data["name"], data["version"])
    except ValueError:
        raise ValueError(f"Invalid {path.name}") from None
    return data


def template_identity(root: Path) -> dict[str, str]:
    return _manifest(root / "template.json", {"name", "version"})


def validate_source(repository: str, commit: str) -> None:
    if not (
        isinstance(repository, str)
        and re.fullmatch(
            r"https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9_][A-Za-z0-9._-]*)+", repository
        )
        and isinstance(commit, str)
        and re.fullmatch(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", commit)
        and commit.strip("0")
    ):
        raise ValueError(
            "Provide --template-repository (credential-free HTTPS) and --template-commit (full SHA)"
        )


def application_identity(root: Path) -> dict:
    app = _manifest(root / "application.json", {"name", "version", "template"})
    baseline = app["template"]
    template = template_identity(root)
    if not isinstance(baseline, dict) or app["name"].lower() == template["name"].lower():
        raise ValueError("Invalid application.json")
    if set(baseline) == {"name", "version", "repository", "commit"}:
        validate_source(baseline["repository"], baseline["commit"])
    elif set(baseline) != set(template):
        raise ValueError("Invalid template source fields")
    if any(baseline[k] != v for k, v in template.items()):
        raise ValueError("application.json conflicts with template.json")
    return app


def project_identity(root: Path, files: list[StandardFile] | None = None) -> dict[str, str]:
    template = template_identity(root)
    path = root / "application.json"
    if path.exists() or path.is_symlink():
        app = application_identity(root)
        return {"name": app["name"], "version": app["version"]}
    with (root / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)["project"]
    validate_identity(project["name"], project["version"])
    if project["name"] != template["name"]:
        raise ValueError("Missing application.json for renamed project")
    for file in files if files is not None else standard_files(root):
        values = file.values
        if (
            values["APP_SERVICE_NAME"] not in ("", project["name"])
            or values["APP_SERVICE_VERSION"] not in ("", project["version"])
            or values["OBSERVABILITY_METRICS_NAMESPACE"]
            not in ("", metrics_namespace(project["name"]))
        ):
            raise ValueError(f"{file.path.name}: existing identity without application.json")
    return {"name": project["name"], "version": project["version"]}


def metrics_namespace(name: str) -> str:
    return re.sub(r"^(?=\d)|[.-]", "_", name)
