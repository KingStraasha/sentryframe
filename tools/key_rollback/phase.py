"""Private guest probe; no externally routable interface permitted."""
import hashlib
import http.client
from importlib.metadata import version
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import stat
import subprocess
import sys
import time


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cli(*args):
    return json.loads(subprocess.check_output(
        ["local-aikey", *args, "--config", str(cfg)], timeout=30))


def live_check():
    require(cli("check")["ready_for_device_start"] is True, "not ready")
    ctx = ssl.create_default_context(cafile=str(root / "device.crt"))
    proc = subprocess.Popen(["local-aikey", "run", "--config", str(cfg)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until = time.monotonic() + 20
        while True:
            require(proc.poll() is None, "service exited")
            conn = http.client.HTTPSConnection("127.0.0.1", 8080, context=ctx, timeout=2)
            try:
                conn.request("GET", "/healthz")
                resp = conn.getresponse()
                require(resp.status == 200, "health refused")
                data = json.loads(resp.read())
                require(data["service"] == "local-aikey" and
                        data["startup_configuration"]["revision"] == digest(cfg),
                        "wrong running configuration")
                break
            except ConnectionRefusedError:
                require(time.monotonic() < until, "startup timeout")
                time.sleep(.2)
            finally:
                conn.close()
    finally:
        proc.terminate()
        try:
            require(proc.wait(timeout=20) == 0, "unclean stop")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


def provider(model):
    result = cli("provider", "openai-compatible", "--model", model,
                 "--base-url", "http://127.0.0.1:11434/v1")
    require(result["provider_contacted"] is False, "provider contacted")


def protected_digest(path):
    mode = path.lstat().st_mode
    require(stat.S_ISREG(mode) and not mode & 0o077, "unsafe private file")
    return digest(path)


def check_stable(path, check):
    expected = digest(path)
    check()
    require(digest(path) == expected, "service changed saved configuration")


def require_newer(a, b):
    from pip._vendor.packaging.version import Version
    old, new = Version(a), Version(b)
    require(not old.local and not new.local and new > old, "B must be a newer distinct product version")


if __name__ == "__main__":
    os.umask(0o077)
    require({name for _, name in socket.if_nameindex()} == {"lo"}, "network is not isolated")
    phase = sys.argv[1]
    v = version("local-aikey")
    if phase == "version":
        if len(sys.argv) > 2:
            require_newer(sys.argv[2], v)
        print(v)
        sys.exit()

    require(phase in ("init", "mutate", "rollback"), "unknown phase")
    require(v == sys.argv[2], "installed version changed")
    root = Path("/state")
    cfg = root / "config.json"
    if phase == "init":
        require(not any(root.iterdir()), "fresh state required")
        cli("init", "--state-dir", str(root), "--controller", "127.0.0.1")
        shutil.copyfile(root / "device.crt", root / "controller-ca.pem")
        provider("offline-fixture-a")

    initial_digest = digest(cfg)
    before = json.loads(cfg.read_bytes())
    want = "offline-fixture-b" if phase == "rollback" else "offline-fixture-a"
    require(before["inference"]["model"] == want, "unexpected saved model")
    check_stable(cfg, live_check)
    if phase == "mutate":
        provider("offline-fixture-b")
        before["inference"]["model"] = "offline-fixture-b"
        require(json.loads(cfg.read_bytes()) == before, "unexpected additional config changes")
        check_stable(cfg, live_check)

    private = {"device.key", "management-password", "database-password"}
    files = ("identity.json", "device.crt", "device.key", "management-password",
             "database-password", "controller-ca.pem")
    print(json.dumps({"identity": {name: (protected_digest if name in private else digest)(root / name) for name in files},
                      "initial_config": initial_digest, "config": digest(cfg)}))
