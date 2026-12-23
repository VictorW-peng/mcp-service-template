"""Single-platform image delivery. Remote access is opt-in."""

import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory

from release_files import COMPOSE, existing, publish_archive, write_tar


def docker(*args, data=None, missing=None):
    result = subprocess.run(["docker", *args], input=data, capture_output=True)
    if result.returncode:
        message = result.stderr.decode(errors="replace").strip()
        if missing and message in missing:
            return None
        raise ValueError(
            f"Docker {args[0]} failed. Check daemon, platform and registry permissions"
        )
    return result.stdout


def remote_id(ref):
    raw = docker(
        "buildx",
        "imagetools",
        "inspect",
        "--raw",
        ref,
        missing={f"ERROR: {ref}: not found", f"ERROR: failed to resolve {ref}: {ref}: not found"},
    )
    if raw is None:
        return None
    obj = json.loads(raw)
    if (
        not isinstance(obj, dict)
        or obj.get("schemaVersion") != 2
        or "manifests" in obj
        or not isinstance(obj.get("config"), dict)
    ):
        raise ValueError("Expected single-platform manifest")
    value = obj["config"].get("digest")
    if not isinstance(value, str) or not re.fullmatch("sha256:[0-9a-f]{64}", value):
        raise ValueError("Missing remote config digest")
    return value


def local_id(ref, platform, labels):
    raw = docker(
        "image",
        "inspect",
        ref,
        missing={
            f"Error response from daemon: No such image: {ref}",
            f"Error: No such image: {ref}",
        },
    )
    if raw is None:
        return None
    try:
        (image,) = json.loads(raw)
        if (
            image["Os"] + "/" + image["Architecture"] == platform
            and labels.items() <= image["Config"]["Labels"].items()
            and re.fullmatch("sha256:[0-9a-f]{64}", image["Id"])
        ):
            return image["Id"]
    except (KeyError, TypeError, AttributeError):
        pass
    raise ValueError("Local image identity or platform mismatch")


def verify_members(seen, entry, read_member, image_id):
    """Allow only this image's Docker metadata, OCI descriptors and layer files."""
    allowed = {"manifest.json", "repositories", entry["Config"], *entry["Layers"]}
    for layer in entry["Layers"]:
        if layer.endswith("/layer.tar"):
            prefix = layer.removesuffix("layer.tar")
            allowed.update({prefix + "json", prefix + "VERSION"})
    if "index.json" in seen:
        allowed.update({"index.json", "oci-layout"})
        index = json.load(read_member("index.json"))
        # Docker may wrap the platform manifest in one additional OCI index.
        for _ in range(2):
            (descriptor,) = index["manifests"]
            digest = descriptor["digest"]
            if not re.fullmatch("sha256:[0-9a-f]{64}", digest):
                raise ValueError
            name = "blobs/" + digest.replace(":", "/")
            allowed.add(name)
            data = read_member(name).read()
            if "sha256:" + hashlib.sha256(data).hexdigest() != digest:
                raise ValueError
            index = json.loads(data)
            if "config" in index:
                break
        if (
            index["config"]["digest"] != image_id
            or ["blobs/" + layer["digest"].replace(":", "/") for layer in index["layers"]]
            != entry["Layers"]
        ):
            raise ValueError
    directories = {str(parent) for path in allowed for parent in Path(path).parents}
    if seen - allowed - directories:
        raise ValueError("Unexpected image archive members")


def verify_save(archive, ref, image_id):
    # docker save may change tar metadata. Verify the config and uncompressed layer IDs.
    try:
        with tarfile.open(archive, "r:gz") as bundle:

            def read_member(name):
                stream = bundle.extractfile(name)
                if stream is None:
                    raise ValueError("Missing member")
                return stream

            seen = set()
            for item in bundle:
                if (
                    item.name in seen
                    or ".." in Path(item.name).parts
                    or item.name.startswith("/")
                    or not (item.isfile() or item.isdir())
                ):
                    raise ValueError("Unexpected saved image member")
                seen.add(item.name)
            (entry,) = json.load(read_member("manifest.json"))
            verify_members(seen, entry, read_member, image_id)
            config = read_member(entry["Config"]).read()
            if (
                entry["RepoTags"] != [ref]
                or "sha256:" + hashlib.sha256(config).hexdigest() != image_id
            ):
                raise ValueError("Offline image identity mismatch")
            for name, expected in zip(
                entry["Layers"], json.loads(config)["rootfs"]["diff_ids"], strict=True
            ):
                layer = read_member(name)
                magic = layer.read(2)
                layer.seek(0)
                stream = gzip.GzipFile(fileobj=layer) if magic == b"\x1f\x8b" else layer
                digest = hashlib.sha256()
                while block := stream.read(1024 * 1024):
                    digest.update(block)
                if "sha256:" + digest.hexdigest() != expected:
                    raise ValueError("Offline layer mismatch")
    except (KeyError, TypeError, AttributeError, ValueError, tarfile.TarError, EOFError, OSError):
        raise ValueError("Check saved image manifest, config and layers") from None


def export_image(output, stem, ref, image_id):
    target = output / (stem + ".tar.gz")
    with TemporaryDirectory(dir=output) as directory:
        staged = Path(directory) / target.name
        if existing(target):
            os.link(target, staged)
        else:
            with (
                staged.open("wb") as raw,
                gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz,
            ):
                with subprocess.Popen(
                    ["docker", "save", ref], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
                ) as proc:
                    assert proc.stdout is not None
                    shutil.copyfileobj(proc.stdout, gz)
                    if proc.wait():
                        raise ValueError("Docker save failed")
        verify_save(staged, ref, image_id)
        publish_archive(staged, output)


def compose_directory(output, stem, compose):
    target = output / (stem + "-compose")
    if target.is_symlink():
        raise ValueError("Linked Compose directory")
    if target.exists():
        if (
            not target.is_dir()
            or {p.name for p in target.iterdir()} != set(compose)
            or any(
                not existing(target / name) or (target / name).read_bytes() != data
                for name, data in compose.items()
            )
        ):
            raise ValueError("Compose directory conflict")
    else:
        with TemporaryDirectory(dir=output) as directory:
            stage = Path(directory) / "compose"
            stage.mkdir()
            for name, data in compose.items():
                (stage / name).write_bytes(data)
            stage.rename(target)
    print("Verified", target, flush=True)


def deliver(args, files, identity, output):
    name, version = identity["name"], identity["version"]
    baseline = identity["template"]
    arch = args.platform.split("/")[1]
    stem = f"{name}-{version}-{arch}"
    ref = f"{args.registry}/{arch}/{name}:{version}"
    metadata = {
        "RELEASE_NAME": ("org.opencontainers.image.title", name),
        "RELEASE_VERSION": ("org.opencontainers.image.version", version),
        "RELEASE_COMMIT": ("org.opencontainers.image.revision", identity["commit"]),
        "BASELINE_NAME": ("io.agentos.template.name", baseline["name"]),
        "BASELINE_VERSION": ("io.agentos.template.version", baseline["version"]),
        "BASELINE_COMMIT": ("io.agentos.template.revision", baseline["commit"]),
        "BASELINE_SOURCE": ("io.agentos.template.source", baseline["repository"]),
    }
    labels = dict(metadata.values())
    labels["io.agentos.image.role"] = "mcp"
    compose = {Path(path).name: files.pop(path) for path in COMPOSE}
    remote = remote_id(ref) if args.push else None
    image_id = local_id(ref, args.platform, labels)
    if not image_id:
        if remote:
            docker("pull", "--platform", args.platform, ref)
        else:
            context = io.BytesIO()
            write_tar(context, files)
            options = [arg for k, v in labels.items() for arg in ("--label", f"{k}={v}")]
            docker(
                "buildx",
                "build",
                "--target",
                "runtime",
                "--platform",
                args.platform,
                "--provenance=false",
                "--load",
                "--tag",
                ref,
                *options,
                "-",
                data=context.getvalue(),
            )
        image_id = local_id(ref, args.platform, labels)
    if not image_id or remote and image_id != remote:
        raise ValueError("Local and remote image IDs differ or are missing")
    print("Verified", args.platform, ref, image_id, flush=True)
    fields = {key: value for key, (_, value) in metadata.items()}
    fields.update(RELEASE_IMAGE=ref, RELEASE_PLATFORM=args.platform, RELEASE_IMAGE_ID=image_id)
    compose["release.env"] = "".join(f"{k}={v}\n" for k, v in fields.items()).encode()
    compose_directory(output, stem, compose)
    if args.output:
        export_image(output, stem, ref, image_id)
    if args.push:
        if not remote:
            if local_id(ref, args.platform, labels) != image_id or remote_id(ref) is not None:
                raise ValueError("Image changed before push")
            docker("push", ref)
        if remote_id(ref) != image_id:
            raise ValueError("Remote verification failed")
        print("Verified remote", ref)
