"""Read-only acceptance of one independently selected main CI subject."""
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

import release_sources as source
from container_install_check import CASES, SUMMARY, record
from release_prepare import REPOSITORY, require

RUN = 47445755216
SHA = "c106fec6b09f5e71b9ab5f97f9c036d268162118"
ATTEMPT = 1
REPO_ID = 1381681843
# Never substitute a digest computed from a just-downloaded file.
ARTIFACTS = {
    "amd64": (15900500263, 5353272, "e5bdec141d7e1552957fe6f6f200ec910394abf4638bdcbe1aaca2139d6d4132"),
    "arm64": (15899114768, 5337324, "9cf0ae5e735568f5ee9d176c174ef211704f6ce3b02f7afa05c868818d41aab8"),
}
ALPHA = "a3da9c21715dade37fbe3a25529fa85fd17dc430"
PIN = "e97fc8ea5f02166fe9d7280c7b16dc5f3ceed911077ddb191c7e5cea7d38bdb8"
ASSETS = {
    "source-bundle.json": (755953366, 457, "13ac915b518d9cb9a7dcab028a47506f83a32a4e19b21102848e750da8fd7b4f"),
    "corresponding-source.tar.part001": (755953292, 1343856640, "361d6ada4626ecfb6e3cb341c4e1a09e71c3397770a0f47284e47f31e6bfb689"),
}


def get(path, output, maximum, accept="application/vnd.github+json"):
    # Do not log gh stderr, which may contain a private redirect URL.
    cmd = ["gh", "api", "--hostname", "github.com", "-H", "Accept: " + accept,
           "repos/" + REPOSITORY + "/" + path]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        count, digest = 0, hashlib.sha256()
        try:
            while data := proc.stdout.read(1024**2):
                count += len(data)
                require(count <= maximum, "transport_limit")
                digest.update(data)
                output.write(data)
            require(proc.wait() == 0, "transport_failed")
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


def check_run(r):
    require(all(r[k] == v for k, v in {
        "id": RUN, "run_attempt": ATTEMPT, "path": ".github/workflows/container-install.yml",
        "event": "push", "head_sha": SHA, "head_branch": "main", "status": "completed",
        "conclusion": "success"}.items()) and all(
            (r[k]["id"], r[k]["full_name"]) == (REPO_ID, REPOSITORY)
            for k in ("repository", "head_repository")), "run_subject")


def receipts(directory, arch):
    inv = source.gate.load(source.gate.read(directory / "image-inventory.json", 128 * 1024))
    summary = source.gate.load(source.gate.read(directory / "summary.json", 128 * 1024))
    require(inv["architecture"] == arch and inv["revision"] == SHA
            and inv["nonce"] == f"{RUN}-{ATTEMPT}-{arch}"
            and set(inv["profiles"]) == {"aikey", "aiport"}
            and len({r["image_id"] for r in inv["profiles"].values()}) == 2,
            "inventory_subject")
    require(summary["schema"] == SUMMARY and summary["passed"] is True
            and summary["architecture"] == arch and summary["revision"] == SHA
            and summary["cases_finished"] == 8 and summary["release_approved"] is False
            and all(summary["own_fixture_" + key + "_remaining"] == 0
                    for key in ("containers", "volumes", "image_tags"))
            and set(summary["profiles"]) == {"aikey", "aiport"}
            and all(set(cases) == set(CASES) for cases in summary["profiles"].values()),
            "installation_summary")
    for profile, cases in summary["profiles"].items():
        for case, response in cases.items():
            record(response, 0 if case in ("create", "reopen") else 2, profile, case, arch, SHA)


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


def run(stage, checkout):
    check_run(api(f"actions/runs/{RUN}"))
    listing = api(f"actions/runs/{RUN}/artifacts?per_page=3")
    rows = {r["name"]: r for r in listing["artifacts"]}
    require(listing["total_count"] == len(listing["artifacts"]) == 2
            and set(rows) == {"container-install-" + a for a in ARTIFACTS}, "artifact_set")
    for arch, pin in ARTIFACTS.items():
        row = rows["container-install-" + arch]
        subject = row["workflow_run"]
        require(row["expired"] is False and all(subject[k] == v for k, v in {
            "id": RUN, "repository_id": REPO_ID, "head_repository_id": REPO_ID,
            "head_branch": "main", "head_sha": SHA}.items()), "artifact_subject")
        archive = stage / (arch + ".zip")
        download(f"actions/artifacts/{pin[0]}/zip", row, pin, "size_in_bytes", archive,
                 "application/vnd.github+json")
        unzip(archive, stage / arch)
        receipts(stage / arch, arch)

    release = api("releases/tags/v0.1.0a1")
    require(release["tag_name"] == "v0.1.0a1" and release["draft"] is False, "source_release")
    for name, pin in ASSETS.items():
        matches = [r for r in release["assets"] if r["name"] == name]
        require(len(matches) == 1, "source_asset")
        download(f"releases/assets/{pin[0]}", matches[0], pin, "size", stage / name,
                 "application/octet-stream")
    index = source.metadata(stage, {"source_revision": ALPHA, "source_delivery": {"manifest_sha256": PIN}})
    part = "corresponding-source.tar.part001"
    _, size, digest = ASSETS[part]
    require(index["sha256"] == digest and index["parts"] == [
        {"name": part, "bytes": size, "sha256": digest}], "source_index")
    source.unpack_regular(stage / part, stage / "old")
    # Old inventories and old project.tar are NOT inputs to the new review.
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout).decode().strip()
            == SHA, "project_checkout")
    project = stage / "project.tar"
    project_sha = source.project_archive(checkout, project)
    result = source.checked_inventory(stage / "old/sources", PIN,
                                      [stage / a for a in ARTIFACTS], SHA, project, project_sha, allow_gaps=True)
    images = {(i["architecture"], i["profile"]): i["counts"] for i in result["images"]}
    require(result["current_revision"] is True and result["release_approved"] is False
            and result["complete_corresponding_source"] is False and len(result["images"]) == 4
            and set(images) == {(a, p) for a in ARTIFACTS for p in ("aikey", "aiport")}
            and all(set(c) <= {"archive_candidate", "needs_evidence"} and sum(c.values()) > 0
                    and all(type(n) is int and n >= 0 for n in c.values()) for c in images.values()), "incomplete_matrix")
    return {"run": RUN, "revision": SHA, "manifest_sha256": PIN, "project_sha256": project_sha,
            "verified_artifact_sha256": {a: v[2] for a, v in ARTIFACTS.items()},
            "sources_verified": result["source_files_verified"],
            "candidate_counts": {"/".join(k): v.get("archive_candidate", 0) for k, v in images.items()},
            "unmatched_sample": {i["architecture"] + "/" + i["profile"]: unmatched_sample(i)
                                 for i in result["images"]},
            "unmatched_counts": {"/".join(k): v.get("needs_evidence", 0) for k, v in images.items()},
            "release_approved": False, "complete_corresponding_source": False}


if __name__ == "__main__":
    try:
        with tempfile.TemporaryDirectory() as tmp:
            result = run(Path(tmp), Path(sys.argv[1]))
            print(json.dumps(result, sort_keys=True))
            sys.exit(int(any(result["unmatched_counts"].values())))
    except Exception as exc:
        # Only known local codes, never raw provider/ZIP text, paths or file content.
        code = str(exc) if isinstance(exc, source.gate.PreparationError) else "input_or_transport_error"
        print(json.dumps({"error": code, "release_approved": False}))
        sys.exit(1)
