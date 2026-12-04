"""Fixture transports only: never download, publish or dispatch."""
import hashlib
import io
import json
from pathlib import Path
import stat
import sys
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import hosted_inventory as h
from test_container_install_check import negative, positive
from test_release_source_bundle import fixture  # noqa: F401


def run_info():
    repo = {"id": h.REPO_ID, "full_name": h.REPOSITORY}
    return dict(id=h.RUN, run_attempt=h.ATTEMPT, path=".github/workflows/container-install.yml",
                event="push", head_sha=h.SHA, head_branch="main", status="completed",
                conclusion="success", repository=repo, head_repository=repo)


@pytest.mark.parametrize("change", [{"conclusion": "cancelled"}, {"head_sha": "0"*40},
    {"event": "pull_request"}, {"head_branch": "other"}, {"run_attempt": 2},
    {"head_repository": {"id": 123, "full_name": h.REPOSITORY}}])
def test_run_refusals(change):
    with pytest.raises(ValueError, match="run_subject"):
        h.check_run(run_info() | change)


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


@pytest.mark.parametrize("fault", ["none", "corrupt", "expired", "wrong_nonce", "missing_profile", "unmatched"])
def test_fictional_download_to_real_checker(fixture, monkeypatch, tmp_path, fault):  # noqa: F811
    root, sources, inputs, target, plan = fixture
    h.source.build(root, sources, inputs, target, plan)
    for k, v in {"SHA": plan["source_revision"], "ALPHA": plan["source_revision"],
                 "PIN": plan["source_delivery"]["manifest_sha256"]}.items():
        monkeypatch.setattr(h, k, v)
    blobs, artifacts, assets = {}, [], []

    def store(key, raw, collection):
        pin = len(blobs) + 1, len(raw), hashlib.sha256(raw).hexdigest()
        blobs[key.format(pin[0])] = raw
        collection.append(dict(id=pin[0], digest="sha256:" + pin[2]))
        return pin

    asset_pins, art_pins = {}, {}
    for path in target.iterdir():
        pin = store("releases/assets/{}", path.read_bytes(), assets)
        asset_pins[path.name] = pin
        assets[-1].update(name=path.name, size=pin[1])
    for arch in h.ARTIFACTS:
        d = inputs / ("container-install-" + arch)
        inv = json.loads((d / "image-inventory.json").read_bytes())
        inv["nonce"] = f"{h.RUN}-{h.ATTEMPT}-{arch}" if fault != "wrong_nonce" else "other"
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
            profiles[profile] = {case: positive(profile, case, architecture=arch, revision=h.SHA)
                                 if case in ("create", "reopen") else negative(case) for case in h.CASES}
        if fault == "missing_profile":
            del profiles["aiport"]
        (d / "summary.json").write_text(json.dumps(dict(schema=h.SUMMARY, passed=True, architecture=arch,
            revision=h.SHA, cases_finished=8, release_approved=False, profiles=profiles,
            own_fixture_containers_remaining=0, own_fixture_volumes_remaining=0,
            own_fixture_image_tags_remaining=0)))
        (d / "image-inventory.json").write_text(json.dumps(inv))
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as z:
            for name in h.source.INVENTORY_FILES:
                z.write(d / name, name)
        pin = store("actions/artifacts/{}/zip", data.getvalue(), artifacts)
        art_pins[arch] = pin
        artifacts[-1].update(name=d.name, size_in_bytes=pin[1], expired=fault == "expired",
            workflow_run=dict(id=h.RUN, head_sha=h.SHA, head_branch="main",
                              repository_id=h.REPO_ID, head_repository_id=h.REPO_ID))
    monkeypatch.setattr(h, "ARTIFACTS", art_pins)
    monkeypatch.setattr(h, "ASSETS", asset_pins)
    monkeypatch.setattr(h, "api", {f"actions/runs/{h.RUN}": run_info(),
        f"actions/runs/{h.RUN}/artifacts?per_page=3": dict(total_count=2, artifacts=artifacts),
        "releases/tags/v0.1.0a1": dict(tag_name="v0.1.0a1", draft=False, assets=assets)}.__getitem__)

    def get(path, out, maximum, accept):
        raw = blobs[path]
        if fault == "corrupt":
            raw = raw[:-1] + bytes([raw[-1] ^ 1])
        out.write(raw)
        return len(raw), hashlib.sha256(raw).hexdigest()
    monkeypatch.setattr(h, "get", get)
    stage = tmp_path / "review"
    stage.mkdir()
    if fault not in ("none", "unmatched"):
        with pytest.raises(ValueError):
            h.run(stage, root)
    else:
        findings = h.run(stage, root)
        assert list(findings["candidate_counts"].values()) == [int(fault == "none")]*4
        assert list(findings["unmatched_counts"].values()) == [int(fault == "unmatched")]*4
        assert findings["release_approved"] is findings["complete_corresponding_source"] is False
        expected = [dict(type="python", name="example-package", version="9.0",
                         source="example-package", source_version="9.0")] if fault == "unmatched" else []
        assert findings["unmatched_sample"] == {f"{a}/{p}": expected for a in h.ARTIFACTS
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
