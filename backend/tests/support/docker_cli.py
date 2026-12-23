"""Stateful Docker CLI substitute for delivery and deployment tests."""

import gzip
import hashlib
import io
import json
import re
import os
from pathlib import Path
import sys
import tarfile

root = Path(__file__).parent
local = root / "local"
remote = root / "remote"
args = sys.argv[1:]
with (root / "calls").open("a") as log:
    print(*args, file=log)
if os.environ.get("FAIL_DOCKER") and os.environ["FAIL_DOCKER"] in " ".join(args):
    sys.exit("private-marker")


LAYER = b"layer bytes"


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def content():
    return "sha256:" + hashlib.sha256(local.read_bytes()).hexdigest()


if args[:2] == ["buildx", "build"]:
    (root / "context").write_bytes(sys.stdin.buffer.read())
    labels = dict(args[i + 1].split("=", 1) for i, x in enumerate(args) if x == "--label")
    local.write_text(
        json.dumps(
            {
                "architecture": args[args.index("--platform") + 1].split("/")[-1],
                "os": "linux",
                "config": {"Labels": labels},
                "rootfs": {"diff_ids": [sha(LAYER)]},
            }
        )
    )
elif args[:2] == ["image", "inspect"]:
    if not local.exists():
        sys.exit("Error response from daemon: No such image: " + args[-1])
    data = json.loads(local.read_bytes())
    result = {
        "Id": content(),
        "Architecture": data["architecture"],
        "Os": "linux",
        "Config": data["config"],
    }
    if "--format" in args:
        labels = data["config"]["Labels"]
        if "WRONG_ROLE" in os.environ:
            labels["io.agentos.image.role"] = "other"
        keys = re.findall(r'index \.Config\.Labels "([^"]+)"', args[args.index("--format") + 1])
        print(
            "|".join(
                [result["Id"], result["Os"], result["Architecture"], *(labels[k] for k in keys)]
            )
        )
    else:
        print(json.dumps([result]))
elif args[:3] == ["buildx", "imagetools", "inspect"]:
    if not remote.exists():
        sys.exit("ERROR: " + args[-1] + ": not found")
    print(remote.read_text())
elif args[0] == "push":
    remote.write_text(json.dumps({"schemaVersion": 2, "config": {"digest": content()}}))
elif args[0] == "save":
    layer = gzip.compress(LAYER, mtime=0)

    def path(data):
        return "blobs/" + sha(data).replace(":", "/")

    config = local.read_bytes()
    manifest = json.dumps(
        [{"Config": path(config), "RepoTags": [args[-1]], "Layers": [path(layer)]}]
    ).encode()
    descriptor = json.dumps(
        {"config": {"digest": content()}, "layers": [{"digest": sha(layer)}]}
    ).encode()
    index = json.dumps({"manifests": [{"digest": sha(descriptor)}]}).encode()
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as archive:
        for name, data in [
            (path(config), config),
            (path(layer), layer),
            (path(descriptor), descriptor),
            ("index.json", index),
            ("manifest.json", manifest),
        ]:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
elif args[0] == "info":
    print("linux/x86_64")
elif args[0] == "load":
    print("Loaded image: " + os.getenv("LOADED", "registry.example.org/team/amd64/stock:1.2.3"))
elif args[0] == "compose":
    if "ps" in args:
        print("running")
elif args[0] == "inspect":
    print(content() + "|healthy")
elif args[0] not in ("pull", "tag"):
    sys.exit(1)
