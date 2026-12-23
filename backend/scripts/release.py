"""Deliver a tagged MCP application on Linux."""

import argparse
from pathlib import Path
import platform
import re
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.dont_write_bytecode = True
from release_files import collect, fixed_tree, source_archive, validate  # noqa: E402

COMPONENT = r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*"


def arguments():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("tag")
    parser.add_argument("--artifact", choices=["source", "image"], default="image")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--platform", choices=["linux/amd64", "linux/arm64"])
    parser.add_argument("--registry")
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"(?:mcp/)?v[0-9]+\.[0-9]+\.[0-9]+", args.tag):
        parser.error("Expected vX.Y.Z or mcp/vX.Y.Z")
    if args.artifact == "source":
        if not args.output or args.platform or args.push or args.registry is not None:
            parser.error("Source requires --output only")
    elif not (args.platform and args.registry and (args.output or args.push)):
        parser.error("Image requires --platform --registry and --output or --push")
    if args.registry:
        host = args.registry.split("/")[0]
        if (
            not re.fullmatch(
                rf"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?(?::[1-9][0-9]{{0,4}})?(?:/{COMPONENT})*",
                args.registry,
            )
            or any(x in host for x in ("..", ".-", "-."))
            or (":" in host and int(host.split(":")[1]) > 65535)
        ):
            parser.error("Invalid registry host, port or path")
    return args


def main():
    args = arguments()
    if platform.system() != "Linux":
        raise ValueError("Formal builds require Linux")
    commit, tree = fixed_tree(ROOT, args.tag)
    files = collect(ROOT, tree, args.artifact)
    identity = validate(files, args.tag.split("v")[-1], commit, args.artifact == "source")
    if "." in identity["name"] or not re.fullmatch(COMPONENT, identity["name"]):
        raise ValueError(
            "Migrate application name to a lowercase Compose-compatible repository name (no dots)"
        )
    output = args.output or ROOT / "dist"
    if output.is_symlink():
        raise ValueError("Refusing linked output directory")
    output.mkdir(parents=True, exist_ok=True)
    if args.artifact == "source":
        source_archive(files, identity, output)
    else:
        from release_image import deliver

        deliver(args, files, identity, output)
    print("Complete", identity["name"], identity["version"], commit, output)


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(f"Release incomplete: {error}. Verify inputs and retry.")
    except (OSError, tarfile.TarError, EOFError):
        sys.exit("Release incomplete. Check tools, archive and output permissions, then retry.")
