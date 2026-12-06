"""Fixture transports only: never download, publish or dispatch."""
import hashlib
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hosted_inventory as h
from test_container_install_check import negative, positive
from test_release_source_bundle import fixture  # noqa: F401


PIN_FILE = Path(__file__).resolve().parents[1] / "docs" / "hosted-inventory-2026-12-06.json"


def run_info(pins):
    repo = {"id": h.REPO_ID, "full_name": h.REPOSITORY}
    return dict(id=pins["run"], run_attempt=pins["attempt"], path=".github/workflows/container-install.yml",
                event="push", head_sha=pins["revision"], head_branch="main", status="completed",
                conclusion="success", repository=repo, head_repository=repo)


@pytest.mark.parametrize("change", [{"conclusion": "cancelled"}, {"head_sha": "0"*40},
    {"event": "pull_request"}, {"head_branch": "other"}, {"run_attempt": 2},
    {"head_repository": {"id": 123, "full_name": h.REPOSITORY}}])
def test_run_refusals(change):
    with pytest.raises(ValueError, match="run_subject"):
        pins = h.read_pins(PIN_FILE)
        h.check_run(run_info(pins) | change, pins)


@pytest.mark.parametrize("fault", ["traversal", "link", "missing", "extra"])
def test_zip_refusals(tmp_path, fault):
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w") as z:
        for i, name in enumerate(h.source.INVENTORY_FILES):
            if i == 0 and fault == "missing":
                continue
            entry = zipfile.ZipInfo("../fake" if i == 0 and fault == "traversal" else name)
            if i == 0 and fault == "link":
                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(entry, b"example")
        if fault == "extra":
            z.writestr("extra", b"fixture")
    with pytest.raises(ValueError):
        h.unzip(path, tmp_path / "output")
    assert not (tmp_path / "fake").exists()


@pytest.mark.parametrize("fault", ["none", "multipart", "source_index", "wrong_checkout", "corrupt", "expired",
    "wrong_nonce", "missing_profile", "unmatched"])
def test_fictional_download_to_real_checker(fixture, monkeypatch, tmp_path, fault):  # noqa: F811
    root, sources, inputs, target, plan = fixture
    h.source.build(root, sources, inputs, target, plan, part_limit=6000 if fault == "multipart" else h.source.PART_LIMIT)
    revision = plan["source_revision"]
    run_id, attempt, tag = 542313, 3, "v1.2.3b4"
    raw_pins = dict(run=run_id, attempt=attempt, revision=revision, artifacts={}, source=dict(
        tag=tag, revision=revision, manifest_sha256=plan["source_delivery"]["manifest_sha256"], assets={}))
    blobs, artifacts, assets = {}, [], []

    def store(key, raw, collection):
        pin = len(blobs) + 1, len(raw), hashlib.sha256(raw).hexdigest()
        blobs[key.format(pin[0])] = raw
        collection.append(dict(id=pin[0], digest="sha256:" + pin[2]))
        return dict(id=pin[0], bytes=pin[1], sha256=pin[2])

    asset_pins, art_pins = raw_pins["source"]["assets"], raw_pins["artifacts"]
    for path in target.iterdir():
        pin = store("releases/assets/{}", path.read_bytes(), assets)
        asset_pins[path.name] = pin
        assets[-1].update(name=path.name, size=pin["bytes"])
    for arch in h.ARCHES:
        d = inputs / ("container-install-" + arch)
        inv = json.loads((d / "image-inventory.json").read_bytes())
        inv["nonce"] = f"{run_id}-{attempt}-{arch}" if fault != "wrong_nonce" else "other"
        profiles = {}
        for profile, row in inv["profiles"].items():
            row.update(nonce=inv["nonce"], image_id="sha256:" + ("1" if profile == "aikey" else "2")*64)
            path = d / (profile + "-licenses.json")
            lic = json.loads(path.read_bytes())
            lic.update(nonce=row["nonce"], image_id=row["image_id"])
            path.write_text(json.dumps(lic))
            if fault == "unmatched":
                sb = d / (profile + "-sbom.cdx.json")
                value = json.loads(sb.read_bytes())
                value["components"][0]["version"] = "9.0"
                sb.write_text(json.dumps(value))
                row["sbom_sha256"] = hashlib.sha256(sb.read_bytes()).hexdigest()
                lic["sbom_sha256"] = row["sbom_sha256"]
                lic["packages"][0]["version"] = "9.0"
                path.write_text(json.dumps(lic))
            row["license_review_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            profiles[profile] = {case: positive(profile, case, architecture=arch, revision=revision)
                                 if case in ("create", "reopen") else negative(case) for case in h.CASES}
        if fault == "missing_profile":
            del profiles["aiport"]
        (d / "summary.json").write_text(json.dumps(dict(schema=h.SUMMARY, passed=True, architecture=arch,
            revision=revision, cases_finished=8, release_approved=False, profiles=profiles,
            own_fixture_containers_remaining=0, own_fixture_volumes_remaining=0,
            own_fixture_image_tags_remaining=0)))
        (d / "image-inventory.json").write_text(json.dumps(inv))
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            for name in h.source.INVENTORY_FILES:
                z.write(d / name, name)
        pin = store("actions/artifacts/{}/zip", data.getvalue(), artifacts)
        art_pins[arch] = pin
        artifacts[-1].update(name=d.name, size_in_bytes=pin["bytes"], expired=fault == "expired",
            workflow_run=dict(id=run_id, head_sha=revision, head_branch="main",
                              repository_id=h.REPO_ID, head_repository_id=h.REPO_ID))
    if fault == "source_index":
        asset_pins["corresponding-source.tar.part001"]["bytes"] += 1
    if fault == "wrong_checkout":
        raw_pins["revision"] = "0"*40
    path = tmp_path / "pins.json"
    path.write_text(json.dumps(raw_pins))
    pins = h.read_pins(path)
    monkeypatch.setattr(h, "api", {f"actions/runs/{run_id}": run_info(pins),
        f"actions/runs/{run_id}/artifacts?per_page=3": dict(total_count=2, artifacts=artifacts),
        f"releases/tags/{tag}": dict(tag_name=tag, draft=False, assets=assets)}.__getitem__)

    def get(path, out, maximum, accept):
        raw = blobs[path]
        if fault == "corrupt":
            raw = raw[:-1] + bytes([raw[-1] ^ 1])
        out.write(raw)
        return len(raw), hashlib.sha256(raw).hexdigest()
    monkeypatch.setattr(h, "get", get)
    stage = tmp_path / "review"
    stage.mkdir()
    if fault not in ("none", "multipart", "unmatched"):
        with pytest.raises(ValueError, match={"wrong_checkout": "project_checkout", "source_index": "source_index"}.get(fault)):
            h.run(stage, root, pins)
    else:
        findings = h.run(stage, root, pins)
        assert list(findings["candidate_counts"].values()) == [int(fault != "unmatched")]*4
        assert list(findings["unmatched_counts"].values()) == [int(fault == "unmatched")]*4
        assert findings["release_approved"] is findings["complete_corresponding_source"] is False
        assert (findings["run"], findings["attempt"], findings["source_tag"]) == (run_id, attempt, tag)
        assert findings["verified_source_asset_sha256"] == {k: v["sha256"] for k, v in asset_pins.items()}
        expected = [dict(type="python", name="example-package", version="9.0",
                         source="example-package", source_version="9.0")] if fault == "unmatched" else []
        assert findings["unmatched_sample"] == {f"{a}/{p}": expected for a in h.ARCHES
                                                for p in ("aikey", "aiport")}


def test_diagnostics_bound_and_redact():
    row = dict(status="needs_evidence", type="deb", name="pkg", version="1:9.1~rc1+b1",
               source="/secret/path", source_version="bad\nline", bom_ref="not reportable")
    image = {"packages": [row] * 10, "counts": {"needs_evidence": 10}}
    rows = h.unmatched_sample(image)
    assert rows == [dict(type="deb", name="pkg", version="1:9.1~rc1+b1",
                         source="<redacted>", source_version="<redacted>")] * 8
    image["counts"]["needs_evidence"] = 0
    with pytest.raises(ValueError, match="unmatched_count"):
        h.unmatched_sample(image)


@pytest.mark.parametrize("fault", ["bool", "tag_path", "missing_arch", "duplicate_id", "part_gap"])
def test_invalid_pins_are_refused_before_network(tmp_path, monkeypatch, capsys, fault):
    pins = json.loads(PIN_FILE.read_text())
    if fault == "bool":
        pins["attempt"] = True
    if fault == "tag_path":
        pins["source"]["tag"] = "v1.2.3/../write"
    if fault == "missing_arch":
        del pins["artifacts"]["arm64"]
    if fault == "duplicate_id":
        pins["artifacts"]["arm64"]["id"] = pins["artifacts"]["amd64"]["id"]
    if fault == "part_gap":
        assets = pins["source"]["assets"]
        assets["corresponding-source.tar.part002"] = assets.pop("corresponding-source.tar.part001")
    path = tmp_path / "pins.json"
    path.write_text(json.dumps(pins))
    monkeypatch.setattr(h, "api", lambda *_: pytest.fail("invalid inputs reached network"))
    assert h.main(["--pins", str(path), str(tmp_path)]) == 2
    assert json.loads(capsys.readouterr().out)["error"] in {
        "run_pin", "source_pin", "pin_set", "pin_duplicate_id"}


@pytest.mark.parametrize(("unmatched", "exit_code"), [(0, 0), (2, 1)])
def test_cli_preserves_exit_status(monkeypatch, capsys, tmp_path, unmatched, exit_code):
    report = {"unmatched_counts": {"arm64/aiport": unmatched}, "release_approved": False}
    monkeypatch.setattr(h, "run", lambda *_: report)
    assert h.main(["--pins", str(PIN_FILE), str(tmp_path)]) == exit_code
    assert json.loads(capsys.readouterr().out) == report


@pytest.mark.parametrize(("script", "maximum", "error"), [
    ("print('ab', end='')", 2, None),
    ("print('abc', end='')", 2, "transport_limit"),
    ("import time; print('a', end='', flush=True); time.sleep(20)", 2, "transport_failed"),
    ("import os, time; os.close(1); time.sleep(20)", 2, "transport_failed"),
    ("raise SystemExit(1)", 2, "transport_failed"),
])
def test_transport_is_bounded(monkeypatch, script, maximum, error):
    popen = subprocess.Popen
    children = []

    def fixture_child(command, **kwargs):
        child = popen([sys.executable, "-c", script], **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(h.subprocess, "Popen", fixture_child)
    monkeypatch.setattr(h, "TRANSPORT_TIMEOUT", 1.0)
    out = io.BytesIO()
    if error is None:
        assert h.get("fixture", out, maximum) == (2, hashlib.sha256(b"ab").hexdigest())
        assert out.getvalue() == b"ab"
    else:
        with pytest.raises(ValueError, match=error):
            h.get("fixture", out, maximum)
        assert len(out.getvalue()) <= maximum
    assert len(children) == 1 and children[0].returncode is not None
