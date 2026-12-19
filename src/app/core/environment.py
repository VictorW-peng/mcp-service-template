"""Standard dotenv contract shared with the offline initializer (stdlib only)."""

import re
from pathlib import Path

ENVIRONMENTS = ("local", "test", "production")


def standard_files(
    root: Path, expected: set[str] | None = None
) -> list[tuple[str, Path, dict[str, str]]]:
    files = []
    for environment in ENVIRONMENTS:
        path = root / f".env.{environment}"
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected regular file: {path.name}")
        lines = path.read_text(encoding="utf-8").splitlines()
        values = {}
        for index, line in enumerate(lines):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep or not re.fullmatch("[A-Z][A-Z0-9_]*", key):
                raise ValueError(f"{path.name} line {index + 1}: invalid assignment")
            if key in values:
                raise ValueError(f"{path.name}: duplicate {key}")
            comment = lines[index - 1] if index else ""
            if not (re.match(r"#.*[一-鿿]", comment) and "单位" in comment and "敏感" in comment):
                raise ValueError(f"{path.name}: {key} requires Chinese usage, unit and sensitivity")
            values[key] = value.strip().strip("'\"")
            if "非敏感" not in comment and values[key]:
                raise ValueError(f"{path.name}: inject {key} outside standard files")
        if values.get("APP_ENV") != environment:
            raise ValueError(f"{path.name}: invalid APP_ENV")
        if expected is None:
            expected = set(values)
        if diff := expected.symmetric_difference(values):
            raise ValueError(f"{path.name}: unexpected or missing keys: {', '.join(sorted(diff))}")
        files.append((environment, path, values))
    return files
