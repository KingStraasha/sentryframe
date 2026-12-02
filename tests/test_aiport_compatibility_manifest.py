"""Integrity and honesty rules for the versioned AI Port compatibility manifest.

The AI Port is a separate profile from the AI Key. This module is deliberately
self-contained. Regenerate the Markdown matrix after editing the manifest:
    python tests/test_aiport_compatibility_manifest.py --write
"""

import json
from pathlib import Path
import re
import sys

import pytest

from aikey.aiport_candidate import _OBSERVABLE_FUNCTIONS


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "evidence" / "aiport-compatibility-manifest.json"
KEY_MANIFEST = ROOT / "docs" / "evidence" / "compatibility-manifest.json"
MATRIX = ROOT / "docs" / "evidence" / "aiport-compatibility-matrix.md"
FIXTURES = ROOT / "tests" / "fixtures" / "aiport-compatibility"
STATUSES = {"native-verified", "fixture-tested", "implemented", "unsupported", "needs_evidence"}
LIVE_RESULTS = {"native-verified", "indirect", "not_observed"}
ACTIVATIONS = {"default", "explicit_opt_in", "experimental_opt_in"}
ONVIF_UNPROVEN = {"onvif.ingest", "onvif.ptz", "onvif.edge_recording",
                  "control.onvif_stream_control"}


def load(path=MANIFEST):
    return json.loads(path.read_text())


def sources_by_id(manifest):
    return {source["id"]: source for source in manifest["evidence_sources"]}


def fixture_paths():
    return sorted(FIXTURES.glob("*.json"))


def test_header_is_a_separate_ai_port_profile():
    manifest, key = load(), load(KEY_MANIFEST)
    assert manifest["schema"] == "aikey-compatibility-manifest/1"
    assert re.fullmatch(r"ai-port/\d{4}-\d{2}-\d{2}\.\d+", manifest["manifest_version"])
    assert manifest["processor_profile"] == "ai-port"
    assert manifest["emulated_identity"]["type"] == "aiport"
    assert manifest["emulated_identity"]["sysid"] != key["emulated_identity"]["sysid"]
    assert manifest["manifest_version"] != key["manifest_version"]
    assert set(manifest["statuses"]) == STATUSES
    assert set(manifest["live_results"]) == LIVE_RESULTS
    assert manifest["statuses"] == key["statuses"]
    assert manifest["live_results"] == key["live_results"]


def test_evidence_sources_keep_live_static_and_synthetic_separate():
    manifest = load()
    sources = sources_by_id(manifest)
    assert len(sources) == len(manifest["evidence_sources"])
    assert {source["kind"] for source in sources.values()} == {
        "live", "static", "vendor_documentation", "synthetic"}
    for source in sources.values():
        for record in source["records"]:
            assert (ROOT / record).is_file(), (source["id"], record)
        if source["kind"] == "live":
            assert source["observed"] and source["not_observed"], source["id"]
            assert source["raw_traces_public"] is False
        if source["kind"] == "static":
            assert source["artifacts"]
            assert all(re.fullmatch(r"[0-9a-f]{64}", item["sha256"])
                       for item in source["artifacts"])
    live_versions = {s["protect_version"] for s in sources.values() if s["kind"] == "live"}
    static_versions = {s["protect_version"] for s in sources.values() if s["kind"] == "static"}
    assert live_versions.isdisjoint(static_versions)


def _test_exists(node):
    path, *names = node.split("::")
    source = (ROOT / path).read_text()
    assert names, node
    if len(names) == 2:
        assert re.search(rf"^class {re.escape(names[0])}\b", source, re.M), node
    assert re.search(rf"^\s*(async )?def {re.escape(names[-1])}\(", source, re.M), node


def test_every_feature_obeys_status_rules():
    manifest = load()
    sources = sources_by_id(manifest)
    ids = [feature["id"] for feature in manifest["features"]]
    assert len(ids) == len(set(ids))
    for feature in manifest["features"]:
        name = feature["id"]
        assert re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+)+", name), name
        assert feature["status"] in STATUSES, name
        assert feature["activation"] in ACTIVATIONS, name
        for source_id, result in feature["live"].items():
            assert sources[source_id]["kind"] == "live", (name, source_id)
            assert result in LIVE_RESULTS, name
        for source_id in feature["static"]:
            assert sources[source_id]["kind"] in {"static", "vendor_documentation"}, (name, source_id)
        for node in feature["tests"]:
            _test_exists(node)
        for path in feature["implementation"]:
            assert (ROOT / path).is_file(), (name, path)
        verified = [s for s, result in feature["live"].items() if result == "native-verified"]
        status = feature["status"]
        # A live observation is the only route to native-verified, and it cannot be understated.
        assert (status == "native-verified") == bool(verified), name
        if status in {"native-verified", "fixture-tested"}:
            assert feature["tests"], name
        if status == "unsupported":
            assert feature.get("rejection"), name
        if status == "needs_evidence":
            assert feature["missing_evidence"], name


def test_onvif_stays_unproven_until_a_native_contract_is_recorded():
    features = {feature["id"]: feature for feature in load()["features"]}
    for name in ONVIF_UNPROVEN:
        feature = features[name]
        assert feature["status"] in {"unsupported", "needs_evidence"}, name
        assert feature["live"] == {} or "native-verified" not in feature["live"].values(), name
        assert feature["missing_evidence"], name
    controls = (ROOT / "src" / "aikey" / "onvif_controls.py").read_text()
    # If ingest is implemented, this fails so that the manifest is updated deliberately.
    assert "'ingest': 'not_implemented'" in controls
    assert "'ptz': 'not_implemented'" in controls
    assert "'recording': 'not_implemented'" in controls
    assert features["onvif.metadata_catalog"]["status"] == "fixture-tested"


def test_contradictions_and_native_tests_reference_known_items():
    manifest = load()
    sources = sources_by_id(manifest)
    features = {feature["id"] for feature in manifest["features"]}
    ids = [item["id"] for item in manifest["contradictions"]]
    assert len(ids) == len(set(ids)) and len(ids) >= 2
    for item in manifest["contradictions"]:
        assert item["statement"] and item["resolution"]
        for source in item["sources"]:
            assert source in sources or (ROOT / source).is_file(), (item["id"], source)
    test_ids = [test["id"] for test in manifest["remaining_native_tests"]]
    assert len(test_ids) == len(set(test_ids))
    for test in manifest["remaining_native_tests"]:
        assert set(test["features"]) <= features, test["id"]
        assert test["procedure"]
    activation = manifest["trial_activation"]
    assert activation["rule"]
    for entry in activation["recorded"] + activation["not_recorded"]:
        assert sources[entry["source"]]["kind"] == "live"


def test_fixture_features_exist_and_ids_are_unique():
    manifest = load()
    features = {feature["id"] for feature in manifest["features"]}
    assert fixture_paths()
    for path in fixture_paths():
        fixture = json.loads(path.read_text())
        assert fixture["schema"] == "aiport-compatibility-fixture/1"
        assert fixture["manifest"] == manifest["manifest_version"]
        assert fixture["provenance"]["kind"] == "synthetic"
        assert fixture["provenance"]["captured_from_device"] is False
        assert fixture["identity"]["sysid"] == manifest["emulated_identity"]["sysid"]
        ids = []
        for case in fixture["exchanges"] + fixture["negative_cases"]:
            assert case["feature"] in features, case["id"]
            assert case["request"]["functionName"] in _OBSERVABLE_FUNCTIONS, case["id"]
            ids.append(case["id"])
        assert len(ids) == len(set(ids))
    synthetic = sources_by_id(manifest)["aiport-synthetic-lab"]
    for path in fixture_paths():
        assert str(path.relative_to(ROOT)) in synthetic["records"]


_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_ALLOWED_IP = re.compile(r"^(127\.0\.0\.1|192\.0\.2\.\d+|198\.51\.100\.\d+|203\.0\.113\.\d+)$")
_FORBIDDEN = [re.compile(p, re.I) for p in (
    r"BEGIN [A-Z ]*PRIVATE KEY", r"\bBearer\s", r"sk-[A-Za-z0-9]{8}",
    r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}",
    r"\.ts\.net\b", r"/Users/", r"\b[0-9a-f]{24}\b", r"\bset-cookie\b", r"\bTOKEN=")]


def _strings(value, key=None):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _strings(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item, key)
    elif isinstance(value, str):
        yield key, value


@pytest.mark.parametrize("path", fixture_paths() + [MANIFEST], ids=lambda p: p.name)
def test_public_artifacts_are_sanitized(path):
    text = path.read_text()
    for pattern in _FORBIDDEN:
        assert not pattern.search(text), (path.name, pattern.pattern)
    for mac in _MAC.findall(text):
        # Only locally administered, unicast test identities.
        assert int(mac[:2], 16) & 0b11 == 0b10, mac
    for address in _IPV4.findall(text):
        if address.startswith("0."):
            continue  # Not a host address; matches version strings such as 0.1.0.1.
        assert _ALLOWED_IP.match(address), address
    if path.parent == FIXTURES:
        for key, value in _strings(json.loads(text)):
            if key and re.search(r"token|password|passwordOld|passwordNew", key, re.I):
                assert value == "ui" or value.startswith("synthetic"), key
            if key == "uri":
                assert value.startswith("synthetic"), key


def render_matrix(manifest):
    sources = sources_by_id(manifest)
    live_ids = [s["id"] for s in manifest["evidence_sources"] if s["kind"] == "live"]
    lines = [
        "# AI Port compatibility matrix",
        "",
        f"<!-- Generated from aiport-compatibility-manifest.json ({manifest['manifest_version']}). "
        "Run `python tests/test_aiport_compatibility_manifest.py --write`; do not edit by hand. -->",
        "",
        f"Manifest `{manifest['manifest_version']}` for the `{manifest['processor_profile']}` profile, "
        f"based on commit `{manifest['base_commit']}`. {manifest['scope']}",
        "",
        *(f"- `{k}`: {v}" for k, v in manifest["statuses"].items()),
        "",
        "Live columns show each live trial separately. `indirect` means the behavior was necessarily "
        "exercised by another verified workflow but not individually recorded. Static references are "
        "source inspection of other versions and never count as native evidence.",
        "",
        "| Feature | Status | " + " | ".join(f"Live {sources[i]['protect_version']}" for i in live_ids)
        + " | Static references | Activation |",
        "| --- | --- | " + " | ".join("---" for _ in live_ids) + " | --- | --- |",
    ]
    static_label = {s["id"]: s.get("protect_version") and f"Protect {s['protect_version']}"
                    or "vendor docs" for s in manifest["evidence_sources"]}
    area = None
    for feature in manifest["features"]:
        if feature["area"] != area:
            area = feature["area"]
            lines.append(f"| **{area}** | | " + " | ".join("" for _ in live_ids) + " | | |")
        lives = " | ".join(feature["live"].get(i, "—") for i in live_ids)
        statics = ", ".join(static_label[s] for s in feature["static"]) or "—"
        lines.append(f"| `{feature['id']}`: {feature['title']} | {feature['status']} | {lives} | "
                     f"{statics} | {feature['activation']} |")
    lines += ["", "## Missing evidence", ""]
    for feature in manifest["features"]:
        for item in feature["missing_evidence"]:
            marker = " (needs_evidence)" if feature["status"] == "needs_evidence" else ""
            lines.append(f"- `{feature['id']}`{marker}: {item}")
    lines += ["", "## Refused or unsupported behavior", ""]
    for feature in manifest["features"]:
        if feature["status"] == "unsupported":
            lines.append(f"- `{feature['id']}`: {feature['rejection']}")
    lines += ["", "## Contradictions and stale records", ""]
    for item in manifest["contradictions"]:
        lines.append(f"- **{item['id']}** ({item['type']}): {item['statement']} "
                     f"Resolution: {item['resolution']}")
    activation = manifest["trial_activation"]
    lines += ["", "## Experimental activation during live trials", "", activation["rule"], ""]
    for entry in activation["recorded"]:
        lines.append(f"- `{entry['source']}`: `{entry['activation']}`: {entry['state']}.")
    for entry in activation["not_recorded"]:
        lines.append(f"- `{entry['source']}`: `{entry['activation']}`: not in public records "
                     f"({entry['state']}).")
    lines += ["", "## Remaining native tests for the integration owner", ""]
    for test in manifest["remaining_native_tests"]:
        names = ", ".join(f"`{f}`" for f in test["features"])
        lines.append(f"- **{test['id']}** ({names}): {test['procedure']}")
    return "\n".join(lines) + "\n"


def test_markdown_matrix_is_generated_from_manifest():
    assert MATRIX.read_text() == render_matrix(load()), (
        "Run: python tests/test_aiport_compatibility_manifest.py --write")


if __name__ == "__main__":
    if sys.argv[1:] != ["--write"]:
        raise SystemExit("usage: python tests/test_aiport_compatibility_manifest.py --write")
    MATRIX.write_text(render_matrix(load()))
