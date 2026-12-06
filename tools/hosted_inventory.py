"""Read-only acceptance of one independently selected main CI subject."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import selectors
import stat
import subprocess
import sys
import tempfile
import time
import zipfile

import release_sources as source
from container_install_check import CASES, SUMMARY, record
from release_prepare import REPOSITORY, require

REPO_ID = 1381681843
ARCHES = ("amd64", "arm64")
INDEX = "source-bundle.json"
TRANSPORT_TIMEOUT = 300  # Wall-clock limit, including redirects and large downloads.
TAG = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?\Z")


def read_pins(path):
    def fields(row, keys):
        require(isinstance(row, dict) and set(row) == set(keys.split()), "pin_fields")

    def positive(number):
        return type(number) is int and number > 0

    def matches(pattern, value):
        return isinstance(value, str) and pattern.fullmatch(value) is not None

    def pin_set(rows, limits):
        require(isinstance(rows, dict) and set(rows) == set(limits), "pin_set")
        for name, row in rows.items():
            fields(row, "id bytes sha256")
            require(positive(row["id"]) and positive(row["bytes"]) and row["bytes"] <= limits[name]
                    and matches(source.gate.HASH, row["sha256"]), "pin_value")
        require(len({row["id"] for row in rows.values()}) == len(rows), "pin_duplicate_id")
        return {name: (row["id"], row["bytes"], row["sha256"]) for name, row in rows.items()}

    value = source.gate.load(source.gate.read(path, 16 * 1024))
    fields(value, "run attempt revision artifacts source")
    require(positive(value["run"]) and positive(value["attempt"])
            and matches(source.gate.SHA, value["revision"]), "run_pin")
    value["artifacts"] = pin_set(value["artifacts"], {arch: 196 * 1024**2 for arch in ARCHES})
    bundle = value["source"]
    fields(bundle, "tag revision manifest_sha256 assets")
    require(matches(TAG, bundle["tag"]) and matches(source.gate.SHA, bundle["revision"])
            and matches(source.gate.HASH, bundle["manifest_sha256"]), "source_pin")
    assets = bundle["assets"]
    require(isinstance(assets, dict) and 2 <= len(assets) <= 9, "source_asset_pins")
    bundle["assets"] = pin_set(assets, {INDEX: 65536} | {
        f"{source.NAME}.part{i:03d}": source.PART_LIMIT for i in range(1, len(assets))})
    require(sum(pin[1] for name, pin in bundle["assets"].items() if name != INDEX) <= source.TOTAL_LIMIT,
            "source_asset_size")
    return value


def get(path, output, maximum, accept="application/vnd.github+json"):
    # Do not log gh stderr, which may contain a private redirect URL.
    cmd = ["gh", "api", "--method", "GET", "--hostname", "github.com", "-H", "Accept: " + accept,
           "repos/" + REPOSITORY + "/" + path]
    deadline = time.monotonic() + TRANSPORT_TIMEOUT
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        count, digest = 0, hashlib.sha256()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    require(remaining > 0 and selector.select(remaining), "transport_failed")
                    data = os.read(proc.stdout.fileno(), min(1024**2, maximum - count + 1))
                    if not data:
                        break
                    count += len(data)
                    require(count <= maximum, "transport_limit")
                    digest.update(data)
                    output.write(data)
            require(proc.wait(timeout=max(0, deadline - time.monotonic())) == 0, "transport_failed")
        except subprocess.TimeoutExpired:
            raise ValueError("transport_failed") from None
        finally:
            if proc.poll() is None:
                proc.kill()
    return count, digest.hexdigest()


def api(path):
    out = io.BytesIO()
    get(path, out, 2 * 1024**2)
    return source.gate.load(out.getvalue())


def download(path, row, pin, size_key, target, accept):
    item, size, digest = pin
    require((row["id"], row[size_key], row["digest"]) == (item, size, "sha256:" + digest),
            "provider_pin_mismatch")
    with target.open("xb") as out:
        require(get(path, out, size, accept) == (size, digest), "download_digest_mismatch")


def unzip(archive, destination):
    destination.mkdir(mode=0o700)
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(len(entries) == len(source.INVENTORY_FILES)
                and {i.orig_filename for i in entries} == set(source.INVENTORY_FILES),
                "zip_member_set")
        for i in entries:
            require(stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)
                    and not i.flag_bits & 1 and 0 < i.file_size <= 32 * 1024**2
                    and i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                    "zip_regular_member")
            # zipfile verifies CRC, limits output to file_size; names are allowlisted.
            data = z.read(i)
            require(len(data) == i.file_size, "zip_size")
            with (destination / i.filename).open("xb") as out:
                out.write(data)


def check_run(r, pins):
    require(all(r[k] == v for k, v in {
        "id": pins["run"], "run_attempt": pins["attempt"], "path": ".github/workflows/container-install.yml",
        "event": "push", "head_sha": pins["revision"], "head_branch": "main", "status": "completed",
        "conclusion": "success"}.items()) and all(
            (r[k]["id"], r[k]["full_name"]) == (REPO_ID, REPOSITORY)
            for k in ("repository", "head_repository")), "run_subject")


def receipts(directory, arch, pins):
    revision = pins["revision"]
    nonce = f'{pins["run"]}-{pins["attempt"]}-{arch}'
    inv = source.gate.load(source.gate.read(directory / "image-inventory.json", 128 * 1024))
    summary = source.gate.load(source.gate.read(directory / "summary.json", 128 * 1024))
    require(inv["architecture"] == arch and inv["revision"] == revision
            and inv["nonce"] == nonce
            and set(inv["profiles"]) == {"aikey", "aiport"}
            and len({r["image_id"] for r in inv["profiles"].values()}) == 2,
            "inventory_subject")
    require(summary["schema"] == SUMMARY and summary["passed"] is True
            and summary["architecture"] == arch and summary["revision"] == revision
            and summary["cases_finished"] == 8 and summary["release_approved"] is False
            and all(summary["own_fixture_" + key + "_remaining"] == 0
                    for key in ("containers", "volumes", "image_tags"))
            and set(summary["profiles"]) == {"aikey", "aiport"}
            and all(set(cases) == set(CASES) for cases in summary["profiles"].values()),
            "installation_summary")
    for profile, cases in summary["profiles"].items():
        for case, response in cases.items():
            record(response, 0 if case in ("create", "reopen") else 2, profile, case, arch, revision)


def unmatched_sample(image):
    """Expose only bounded package coordinates, never paths, refs or raw scanner text."""
    gaps = [p for p in image["packages"] if p["status"] == "needs_evidence"]
    require(len(gaps) == image["counts"].get("needs_evidence", 0), "unmatched_count")
    def token(value):
        if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+~: -]{0,95}", value):
            return value
        return "<redacted>"
    return [{k: token(row.get(k)) for k in ("type", "name", "version", "source", "source_version")}
            for row in gaps[:8]]


def run(stage, checkout, pins):
    run_id, revision = pins["run"], pins["revision"]
    artifacts = pins["artifacts"]
    bundle = pins["source"]
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout,
                                    stderr=subprocess.DEVNULL, timeout=30).decode().strip()
            == revision, "project_checkout")
    check_run(api(f"actions/runs/{run_id}"), pins)
    listing = api(f"actions/runs/{run_id}/artifacts?per_page=3")
    rows = {r["name"]: r for r in listing["artifacts"]}
    require(listing["total_count"] == len(listing["artifacts"]) == 2
            and set(rows) == {"container-install-" + a for a in artifacts}, "artifact_set")
    for arch, pin in artifacts.items():
        row = rows["container-install-" + arch]
        subject = row["workflow_run"]
        require(row["expired"] is False and all(subject[k] == v for k, v in {
            "id": run_id, "repository_id": REPO_ID, "head_repository_id": REPO_ID,
            "head_branch": "main", "head_sha": revision}.items()), "artifact_subject")
        archive = stage / (arch + ".zip")
        download(f"actions/artifacts/{pin[0]}/zip", row, pin, "size_in_bytes", archive,
                 "application/vnd.github+json")
        unzip(archive, stage / arch)
        receipts(stage / arch, arch, pins)

    tag, manifest = bundle["tag"], bundle["manifest_sha256"]
    release = api(f"releases/tags/{tag}")
    require(release["tag_name"] == tag and release["draft"] is False, "source_release")

    def fetch_asset(name):
        pin = bundle["assets"][name]
        matches = [r for r in release["assets"] if r["name"] == name]
        require(len(matches) == 1, "source_asset")
        download(f"releases/assets/{pin[0]}", matches[0], pin, "size", stage / name,
                 "application/octet-stream")

    fetch_asset(INDEX)
    index = source.metadata(stage, {"source_revision": bundle["revision"],
                                    "source_delivery": {"manifest_sha256": manifest}})
    require({part["name"] for part in index["parts"]} == set(bundle["assets"]) - {INDEX}
            and all((part["bytes"], part["sha256"]) == bundle["assets"][part["name"]][1:]
                    for part in index["parts"]), "source_index")
    for part in index["parts"]:
        fetch_asset(part["name"])
    if len(index["parts"]) == 1:
        part = index["parts"][0]
        require(index["sha256"] == part["sha256"], "source_index")
        archive = stage / part["name"]
    else:
        archive = stage / source.NAME
        source.join_parts(stage, index, archive)
    source.unpack_regular(archive, stage / "bundle")
    # Bundled inventories and project.tar are NOT inputs to the new review.
    project = stage / "project.tar"
    project_sha = source.project_archive(checkout, project, revision=revision)
    result = source.checked_inventory(stage / "bundle/sources", manifest,
                                      [stage / a for a in artifacts], revision, project, project_sha, allow_gaps=True)
    images = {(i["architecture"], i["profile"]): i["counts"] for i in result["images"]}
    require(result["current_revision"] is True and result["release_approved"] is False
            and result["complete_corresponding_source"] is False and len(result["images"]) == 4
            and set(images) == {(a, p) for a in artifacts for p in ("aikey", "aiport")}
            and all(set(c) <= {"archive_candidate", "needs_evidence"} and sum(c.values()) > 0
                    and all(type(n) is int and n >= 0 for n in c.values()) for c in images.values()), "incomplete_matrix")
    return {"run": run_id, "attempt": pins["attempt"], "revision": revision, "manifest_sha256": manifest,
            "source_tag": tag, "source_revision": bundle["revision"],
            "verified_source_asset_sha256": {name: v[2] for name, v in bundle["assets"].items()},
            "project_sha256": project_sha, "verified_artifact_sha256": {a: v[2] for a, v in artifacts.items()},
            "sources_verified": result["source_files_verified"],
            "candidate_counts": {"/".join(k): v.get("archive_candidate", 0) for k, v in images.items()},
            "unmatched_sample": {i["architecture"] + "/" + i["profile"]: unmatched_sample(i)
                                 for i in result["images"]},
            "unmatched_counts": {"/".join(k): v.get("needs_evidence", 0) for k, v in images.items()},
            "release_approved": False, "complete_corresponding_source": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pins", type=Path, required=True, help="independently reviewed pin file")
    parser.add_argument("checkout", type=Path, help="checkout at the subject revision")
    args = parser.parse_args(argv)
    try:
        pins = read_pins(args.pins)
        with tempfile.TemporaryDirectory() as tmp:
            result = run(Path(tmp), args.checkout, pins)
        print(json.dumps(result, sort_keys=True))
        return int(any(result["unmatched_counts"].values()))
    except Exception as exc:
        # Only known local codes, never raw provider/ZIP text, paths or file content.
        code = str(exc) if isinstance(exc, source.gate.PreparationError) else "input_or_transport_error"
        print(json.dumps({"error": code, "release_approved": False}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
