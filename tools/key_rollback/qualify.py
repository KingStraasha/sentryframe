"""Offline digest-only Docker AI Key upgrade/rollback qualification."""
import json
import os
import platform
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid


def validate_pins(a, b):
    pattern = r"[a-z0-9][a-z0-9./:_-]*@sha256:([a-f0-9]{64})"
    pins = [re.fullmatch(pattern, ref) for ref in (a, b)]
    if not all(pins) or pins[0][1] == pins[1][1]:
        raise SystemExit("two distinct repository@sha256 digests required")


def qualify(a, b):
    validate_pins(a, b)
    if os.getuid() == 0:
        raise SystemExit("run as a non-root user on a disposable local Docker host")
    script = Path(__file__).with_name("phase.py").read_bytes()
    docker = ["docker", "--host=unix:///var/run/docker.sock"]
    for ref in (a, b):
        metadata = json.loads(subprocess.check_output(docker + ["image", "inspect", ref]))[0]
        arch = {"x86_64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine())
        if (not arch or metadata["Os"] != "linux" or metadata["Architecture"] != arch or
                ref not in (metadata["RepoDigests"] or []) or
                metadata["Config"]["Entrypoint"] != ["local-aikey"]):
            raise SystemExit("not a native preloaded digest-pinned Linux AI Key image")

    def run(ref, phase, args=(), state=None):
        name = "aikey-rollback-" + uuid.uuid4().hex
        command = docker + ["run", "--name", name, "--rm", "-i", "--network=none", "--pull=never",
                            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                            "--user", f"{os.getuid()}:{os.getgid()}", "--tmpfs", "/tmp:mode=1777"]
        if state is not None:
            command += ["--volume", f"{state}:/state"]
        try:
            return subprocess.check_output(command + ["--entrypoint", "python", ref, "-", phase,
                                                  *args], input=script, timeout=150).decode().strip()
        except BaseException:
            subprocess.run(docker + ["rm", "-f", name], capture_output=True, timeout=30)
            remaining = subprocess.check_output(docker + ["ps", "-aq", "--filter",
                                                          f"name=^/{name}$"], timeout=30)
            if remaining.strip():
                raise RuntimeError("failed to remove isolated test container")
            raise

    return phases(a, b, run)


def phases(a, b, run):
    av = run(a, "version")
    bv = run(b, "version", [av])
    with tempfile.TemporaryDirectory(prefix="aikey-rollback-") as state:
        old, new, rolled = [json.loads(run(ref, phase, [ver], state)) for ref, phase, ver in
                            [(a, "init", av), (b, "mutate", bv), (a, "rollback", av)]]
        if not (old["identity"] == new["identity"] == rolled["identity"]
                and old["config"] == new["initial_config"] != new["config"]
                and new["config"] == rolled["initial_config"] == rolled["config"]):
            raise SystemExit("identity or current mutated configuration did not survive")
    return {"scope": "synthetic AI Key offline", "result": "pass", "phases": ["A", "B", "A"],
            "a": {"ref": a, "version": av}, "b": {"ref": b, "version": bv}}


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python3 tools/key_rollback/qualify.py OLD_DIGEST_REF NEW_DIGEST_REF")
    print(json.dumps(qualify(*sys.argv[1:])))
