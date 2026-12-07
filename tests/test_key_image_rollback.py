"""Negative controls: never invoke an engine for an invalid pair of pins."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "tools/key_rollback/qualify.py"
spec = importlib.util.spec_from_file_location("qualify", path)
qualify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qualify)


class RollbackPins(unittest.TestCase):
    def test_require_distinct_digests_even_across_repositories(self):
        pin = "@sha256:" + "1" * 64
        for a, b in [("fixture:v1", "fixture" + pin),
                     ("fixture" + pin, "other" + pin),
                     ("fixture@sha256:123", "fixture" + pin)]:
            with self.subTest(a=a, b=b), patch("subprocess.check_output") as engine:
                with self.assertRaisesRegex(SystemExit, "two distinct"):
                    qualify.qualify(a, b)
                engine.assert_not_called()


phase_spec = importlib.util.spec_from_file_location("phase", path.with_name("phase.py"))
phase = importlib.util.module_from_spec(phase_spec)
phase_spec.loader.exec_module(phase)


def test_shutdown_config_mutation_rejected(tmp_path):
    import pytest
    cfg = tmp_path / "config.json"
    cfg.write_text('{"model":"b","enabled":true}')
    with pytest.raises(SystemExit, match="service changed"):
        phase.check_stable(cfg, lambda: cfg.write_text('{"model":"b","enabled":false}'))


def test_loose_or_linked_private_files_rejected(tmp_path):
    import pytest
    key = tmp_path / "key"
    key.write_bytes(b"fixture")
    key.chmod(0o600)
    assert phase.protected_digest(key) == phase.digest(key)
    link = tmp_path / "link"
    link.symlink_to(key)
    with pytest.raises(SystemExit, match="unsafe"):
        phase.protected_digest(link)
    key.chmod(0o644)
    with pytest.raises(SystemExit, match="unsafe"):
        phase.protected_digest(key)


def test_version_order_requires_different_products():
    import pytest
    phase.require_newer("1.0", "1.1")
    for a, b in [("1.0", "1.0.0"), ("2", "1"), ("1+qa", "2"), ("1", "2+qa")]:
        with pytest.raises(SystemExit, match="newer distinct"):
            phase.require_newer(a, b)
