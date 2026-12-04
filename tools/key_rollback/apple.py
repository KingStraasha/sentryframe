"""Apple container adapter for the shared, disposable AI Key rollback trial."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import uuid

from qualify import phases, validate_pins

PLATFORM = {"os": "linux", "architecture": "arm64"}


def cli(*args, data=None, timeout=30):
    # Use the local system, not caller-selected service/registry overrides.
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}
    return subprocess.check_output(["container", *args], input=data, timeout=timeout,
                                   env=env).decode().strip()


def local_image(ref):
    repo, digest = ref.rsplit("@", 1)
    for image in json.loads(cli("image", "list", "--format", "json")):
        conf = image["configuration"]
        name = conf["name"]
        # Apple also stores local images under canonical repo:tag names.
        prefix, _, leaf = name.split("@")[0].rpartition("/")
        repository = (prefix + "/" if prefix else "") + leaf.split(":")[0]
        if (repository != repo or conf["descriptor"]["digest"] != digest or
                image["id"] != digest.removeprefix("sha256:")):
            continue
        variants = [v for v in image["variants"] if v["platform"] == PLATFORM]
        if (len(variants) == 1 and all(variants[0]["config"][k] == v for k, v in PLATFORM.items())
                and variants[0]["config"]["config"]["Entrypoint"] == ["local-aikey"]):
            return name
    raise SystemExit("missing preloaded pinned native AI Key image: " + ref)


def check_guest(record, name, cached, digest, state):
    cfg = record["configuration"]
    mounts = [{"destination": "/tmp", "options": [], "source": "tmpfs", "type": {"tmpfs": {}}}]
    if state:
        mounts.append({"destination": "/state", "options": [], "source": state, "type": {"virtiofs": {}}})
    if not (record["id"] == cfg["id"] == name and record["status"]["state"] == "stopped"
            and cfg["image"]["reference"] == cached and cfg["image"]["descriptor"]["digest"] == digest
            and cfg["platform"] == PLATFORM and cfg["readOnly"] is True and cfg["ssh"] is False
            and cfg["networks"] == cfg["publishedPorts"] == cfg["publishedSockets"] == cfg["capAdd"] == []
            and cfg["capDrop"] == ["ALL"] and cfg["mounts"] == mounts
            and cfg["initProcess"]["user"] == {"id": {"uid": os.getuid(), "gid": os.getgid()}}):
        raise SystemExit("created guest pin or isolation differs; refusing start")


def run(ref, phase, args=(), state=None):
    cached = local_image(ref)
    name = "aikey-rollback-" + uuid.uuid4().hex
    state = str(Path(state).resolve()) if state else None
    mount = ["--volume", state + ":/state"] if state else []
    try:
        cli("create", "--name", name, "--platform", "linux/arm64", "--network", "none", "--no-dns",
            "--read-only", "--cap-drop", "ALL", "--uid", str(os.getuid()), "--gid", str(os.getgid()),
            "--tmpfs", "/tmp", *mount, "--entrypoint", "python", "-i", cached, "-", phase, *args)
        guest, = json.loads(cli("inspect", name))
        check_guest(guest, name, cached, ref.rsplit("@", 1)[1], state)
        return cli("start", "-ai", name, data=Path(__file__).with_name("phase.py").read_bytes(),
                   timeout=150)
    finally:
        if name in cli("list", "-aq").splitlines():
            cli("delete", "--force", name)
        if name in cli("list", "-aq").splitlines():
            raise RuntimeError("failed to remove disposable Apple guest " + name)


def qualify(a, b):
    validate_pins(a, b)
    if os.getuid() == 0 or (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit("requires an ordinary user on Apple silicon macOS")
    receipt = phases(a, b, run)
    return {**receipt, "engine": "Apple container"}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python3 tools/key_rollback/apple.py OLD_DIGEST_REF NEW_DIGEST_REF")
    print(json.dumps(qualify(*sys.argv[1:])))
