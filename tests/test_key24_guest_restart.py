"""Synthetic acceptance-contract tests: no Docker/SQL/system calls."""
from contextlib import redirect_stdout
import io
import copy
import json
import unittest
from unittest.mock import patch
from tools import key24_guest_restart as qa


class Trial(unittest.TestCase):
    def observation(self, tls="t", policy="unless-stopped", pg_mode=None, split=False, guest_arch="x86_64", pg_arch="amd64",
                    host_ns="net:[8]", entered="net:[7]", mark=qa.idle, key_later_ns=None, link_failure=None):
        ids = ["a"*64, "b"*64]
        rows = [dict(Id=i, Image="image/"+r,
                     Config={"Labels": {"com.docker.compose.service": r,
                                        "com.docker.compose.project": "key24trial"},
                             "Entrypoint": ["local-aikey"], "Cmd": ["run", "--config", "/state/config.json"]},
                     HostConfig={"NetworkMode": "none" if n == 99 else (pg_mode or "container:"+ids[0]), "RestartPolicy": {"Name": policy}},
                     State={"Pid": n, "Running": True, "StartedAt": "t1"})
                for n, (i, r) in enumerate(zip(ids, ["emulator", "postgres"]), start=99)]
        sql = "1234|unifi-protect|unifi-protect|0.8.6"

        def run(argv, **kwargs):
            if argv[:len(qa.DOCKER)] == qa.DOCKER:
                a = argv[len(qa.DOCKER):]
                if a[:2] == ["image", "inspect"]:
                    return "linux/" + (pg_arch if a[-1] == "image/postgres" else "amd64")
                if a[0] == "ps":
                    return "\n".join(ids)
                if a == ["inspect", *ids]:
                    return json.dumps(rows)
                if a[:2] == ["inspect", "--format"]:
                    return json.dumps(rows[ids.index(a[-1])]["State"])
                if a[:2] == ["exec", ids[1]] and a[-1] == qa.SQL:
                    return sql
                if a[0] == "info":
                    return "engine"
            self.assertEqual(argv[:5], ["nsenter", "--target", "99", "--net", "--"])
            if argv[5] == "readlink":
                if isinstance(entered, Exception):
                    raise entered
                return entered
            self.assertEqual(argv[5], "psql")
            self.assertEqual(argv[argv.index("-h")+1], "127.0.0.1")
            self.assertEqual(kwargs["env"]["PGSSLMODE"], "verify-full")
            self.assertEqual(argv[-4:], ["-c", qa.SQL, "-c", qa.TCP])
            return sql + "\n127.0.0.1|127.0.0.1|" + tls

        key_observations = iter(["net:[7]", key_later_ns or "net:[7]"])

        def readlink(path):
            if link_failure and link_failure[0] == path:
                raise link_failure[1]()
            if path == "/proc/99/ns/net":
                return next(key_observations)
            if path == "/proc/100/ns/net":
                return "net:[8]" if split else "net:[7]"
            self.assertEqual(path, "/proc/1/ns/net")
            return host_ns

        with patch.object(qa.platform, "machine", return_value=guest_arch), patch.object(qa, "run", run), patch.object(qa.os, "readlink", side_effect=readlink), \
                patch.object(qa.Path, "resolve", return_value="/mock/device.crt"), \
                patch.object(qa.Path, "read_text", return_value="fixture"):
            return qa.sample(mark)

    def test_cli_classifies_failure_without_exposing_exception_to_stdout(self):
        output = io.StringIO()

        def fail(mark):
            mark("socket-sql")
            raise ValueError("private diagnostic")

        with patch.object(qa, "main", fail), redirect_stdout(output), self.assertRaises(ValueError):
            qa.cli()
        self.assertEqual(output.getvalue(), "socket-sql\n")

    def test_architecture_scope(self):
        self.assertTrue(self.observation()["nas_arch_match"])
        self.assertFalse(self.observation(guest_arch="aarch64")["nas_arch_match"])
        self.assertFalse(self.observation(pg_arch="arm64")["nas_arch_match"])

    def test_independent_image_ids(self):
        expected = {"emulator": "sha256:" + "a"*64, "postgres": "sha256:" + "b"*64}
        obs = self.observation()
        for role, digest in expected.items():
            obs["containers"][role][1] = digest
        qa.check_images(obs, expected)
        for bad in ({}, dict(expected, postgres=expected["emulator"]), dict(expected, emulator="latest")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                qa.check_images(obs, bad)

    def test_compare(self):
        a = self.observation()
        b = copy.deepcopy(a)
        b["boot"] = "new-boot"
        for c in b["containers"].values():
            c[2] = "t2"
        qa.compare(a, b)
        for k in ("engine", "machine", "sql", "boot"):
            c = copy.deepcopy(b)
            c[k] = a[k] if k == "boot" else "different"
            with self.subTest(k=k), self.assertRaises(ValueError):
                qa.compare(a, c)
        for role in b["containers"]:
            for index in range(3):
                c = copy.deepcopy(b)
                c["containers"][role][index] = "t1" if index == 2 else "recreated"
                with self.subTest(role=role, index=index), self.assertRaises(ValueError):
                    qa.compare(a, c)

    def test_rejects_plaintext(self):
        with self.assertRaisesRegex(ValueError, "TLS"):
            self.observation(tls="f")

    def test_rejects_wrong_policy(self):
        with self.assertRaisesRegex(ValueError, "policy"):
            self.observation(policy="always")

    def test_rejects_host_network(self):
        with self.assertRaisesRegex(ValueError, "owner"):
            self.observation(pg_mode="host")

    def test_rejects_different_runtime_namespaces(self):
        with self.assertRaisesRegex(ValueError, "private network"):
            self.observation(split=True)

    def test_missing_and_denied_links_are_distinct_from_mismatch(self):
        for role, pid in (("key", 99), ("pg", 100), ("host", 1)):
            for exc, suffix in ((FileNotFoundError, "missing"), (PermissionError, "denied")):
                stages = []
                with self.subTest(role=role, suffix=suffix), self.assertRaises(exc):
                    self.observation(link_failure=(f"/proc/{pid}/ns/net", exc), mark=stages.append)
                self.assertEqual(stages[-1], f"net-{role}-{suffix}")

    def test_namespace_proofs_fail_independently(self):
        for opts, expected, error in [
            ({"pg_mode": "container:key24trial-emulator-1"}, "namespace-mode", ValueError),
            ({"pg_mode": "container:" + "b"*64}, "namespace-mode", ValueError),
            ({"pg_mode": "container:" + "a"*12}, "namespace-mode", ValueError),
            ({"split": True}, "net-split", ValueError),
            ({"host_ns": "net:[7]"}, "net-host-shared", ValueError),
            ({"entered": qa.subprocess.CalledProcessError(1, ["nsenter"])}, "namespace-enter", qa.subprocess.SubprocessError),
            ({"entered": "net:[9]", "key_later_ns": "net:[9]"}, "namespace-match", ValueError),
        ]:
            stages = []
            with self.subTest(stage=expected, opts=opts), self.assertRaises(error):
                self.observation(mark=stages.append, **opts)
            self.assertEqual(stages[-1], expected)
        self.assertEqual(self.observation()["netns"], "net:[7]")
