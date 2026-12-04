"""Offline two-boot observer for a dedicated, network-disconnected QA VM. See docs/key24-guest.md."""
import argparse
import json
import os
from pathlib import Path
import re
import platform
import subprocess
import time

DOCKER = ["docker", "--host=unix:///run/docker.sock"]
SQL = ("SELECT system_identifier, current_database(), current_user, "
       "(SELECT extversion FROM pg_extension WHERE extname='vector') FROM pg_control_system()")
TCP = ("SELECT inet_client_addr(),inet_server_addr(),"
       "(SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid())")


def run(argv, **kwargs):
    return subprocess.check_output(argv, text=True, timeout=15, **kwargs).strip()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def idle(stage):
    pass


def sample(mark=idle):
    mark("containers")
    ids = run(DOCKER + ["ps", "-aq", "--no-trunc"]).split()
    require(len(ids) == 2, "expected exactly two QA containers")
    rows = json.loads(run(DOCKER + ["inspect", *ids]))
    roles = {}
    for c in rows:
        labels = c["Config"]["Labels"]
        role = labels["com.docker.compose.service"]
        require(labels["com.docker.compose.project"] == "key24trial" and
                c["State"]["Running"] and
                c["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped",
                "wrong project, network, running state or restart policy")
        roles[role] = c
    require(set(roles) == {"postgres", "emulator"}, "wrong services")
    pg = roles["postgres"]
    key = roles["emulator"]
    require(key["Config"]["Cmd"] == ["run", "--config", "/state/config.json"] and
            key["Config"]["Entrypoint"] == ["local-aikey"], "not Key runtime")
    mark("namespace-mode")
    require(key["HostConfig"]["NetworkMode"] == "none" and
            pg["HostConfig"]["NetworkMode"] == "container:" + key["Id"],
            "wrong namespace owner")
    def netlink(role, pid):
        mark("net-" + role + "-read")
        require(isinstance(pid, int) and pid > 0, "missing process")
        try:
            return os.readlink(f"/proc/{pid}/ns/net")
        except FileNotFoundError:
            mark("net-" + role + "-missing")
            raise
        except PermissionError:
            mark("net-" + role + "-denied")
            raise

    key_ns = netlink("key", key["State"]["Pid"])
    pg_ns = netlink("pg", pg["State"]["Pid"])
    mark("net-split")
    require(key_ns == pg_ns, "services do not share a private network namespace")
    host_ns = netlink("host", 1)
    mark("net-host-shared")
    require(key_ns != host_ns, "services share host network namespace")
    mark("images")
    guest_arch = platform.machine()
    image_platforms = {
        role: run(DOCKER + ["image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", c["Image"]])
        for role, c in roles.items()
    }
    mark("namespace-enter")
    pid = str(key["State"]["Pid"])
    ns = ["nsenter", "--target", pid, "--net", "--"]
    entered_ns = run(ns + ["readlink", "/proc/self/ns/net"])
    mark("namespace-match")
    require(entered_ns == key_ns, "wrong namespace")
    args = ["psql", "-XAtw", "-v", "ON_ERROR_STOP=1", "-U", "unifi-protect",
            "-d", "unifi-protect"]
    mark("socket-sql")
    local = run(DOCKER + ["exec", pg["Id"], *args, "-c", SQL])
    # Synthetic guest-only password: passed in child environment, never printed.
    mark("tls-sql")
    env = {"PATH": os.environ["PATH"], "LC_ALL": "C", "PGCONNECT_TIMEOUT": "3",
           "PGSSLMODE": "verify-full", "PGSSLROOTCERT": str(Path("state/device.crt").resolve()),
           "PGPASSWORD": Path("state/database-password").read_text().rstrip("\r\n")}
    remote = run(ns + [*args, "-h", "127.0.0.1", "-p", "5432", "-c", SQL, "-c", TCP], env=env)
    mark("sql-match")
    fields = local.split("|")
    require(len(fields) == 4 and fields[0].isdigit() and fields[1:3] == ["unifi-protect"]*2
            and fields[3] and remote.splitlines() == [local, "127.0.0.1|127.0.0.1|t"],
            "TCP/TLS cluster or pgvector mismatch")
    mark("stability")
    for role, c in roles.items():
        state = json.loads(run(DOCKER + ["inspect", "--format", "{{json .State}}", c["Id"]]))
        require(state["Running"] and state["Pid"] == c["State"]["Pid"] and
                state["StartedAt"] == c["State"]["StartedAt"], "container changed during probe")
    return {"guest_arch": guest_arch, "image_platforms": image_platforms,
            "nas_arch_match": guest_arch == "x86_64" and set(image_platforms.values()) == {"linux/amd64"},
            "machine": Path("/etc/machine-id").read_text().strip(),
            "boot": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "engine": run(DOCKER + ["info", "--format", "{{.ID}}"]), "netns": key_ns,
            "sql": remote.splitlines(), "containers": {
                k: [c["Id"], c["Image"], c["State"]["StartedAt"]] for k, c in roles.items()}}


def check_images(observation, expected):
    require(isinstance(expected, dict) and set(expected) == {"emulator", "postgres"},
            "expected image list must identify both services")
    for role, digest in expected.items():
        require(isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                and observation["containers"][role][1] == digest,
                f"unexpected image for {role}")


def compare(a, b):
    for k in ("machine", "engine", "sql", "guest_arch", "image_platforms"):
        require(a[k] and a[k] == b[k], "guest, engine or cluster changed")
    require(a["boot"] != b["boot"], "guest has not rebooted")
    for role in ("postgres", "emulator"):
        x, y = a["containers"][role], b["containers"][role]
        require(x[:2] == y[:2] and x[2] != y[2], "container replaced or not restarted")


def main(mark=idle):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["before", "after"])
    phase = parser.parse_args().phase
    require(platform.system() == "Linux" and os.geteuid() == 0 and
            Path("/etc/key24-disposable-guest").read_text().strip() == "key24trial" and
            run(["systemd-detect-virt", "--vm"]) != "none", "dedicated Linux VM only")
    for k in ("DOCKER_CONTEXT", "DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        require(not os.getenv(k), "unset Docker overrides")
    out = Path(f"key24-{phase}.json")
    require(not out.exists(), "stale output; use fresh guest")
    expected = json.loads(Path("key24-expected-images.json").read_text())
    before = json.loads(Path("key24-before.json").read_text()) if phase == "after" else None
    if before:
        require(before["boot"] != Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                "reboot disposable guest before post-boot probe")
    deadline = time.monotonic() + 100
    while True:
        try:
            observation = sample(mark)
            mark("images")
            check_images(observation, expected)
            time.sleep(11)  # Reject a crash/restart between two successful SQL observations.
            second = sample(mark)
            mark("stability")
            require(observation == second, "unstable runtime")
            break
        except subprocess.SubprocessError:  # Engine or SQL may not be ready yet.
            if time.monotonic() >= deadline:
                raise
            time.sleep(2)
    mark("record")
    if phase == "after":
        compare(before, observation)
    with out.open("x") as f:
        json.dump(observation, f, indent=2)
        f.write("\n")


def cli():
    # Emit only a fixed classification on stdout for the shell wrapper. Never
    # pass SQL, inspected state, paths, or exception messages to guest serial.
    stage = "setup"

    def mark(value):
        nonlocal stage
        stage = value

    try:
        main(mark)
    except Exception:
        print(stage)
        raise


if __name__ == "__main__":
    cli()
