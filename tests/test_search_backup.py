"""Search-index backup and scratch-restore verification (#18)."""

import hashlib
import json
import subprocess
import time as _time

import pytest

from aikey import search_backup
from aikey.search_backup import BackupError, backup, main, prune, verify

COUNTS = {"tables": {"ramDetections": 2, "migrations": 8}, "embeddings": 2, "dimensions": [768]}


class FakeContainer:
    """Plays `container exec` for psql, pg_dump, createdb, pg_restore and dropdb."""

    def __init__(self):
        self.databases = {"unifi-protect": dict(COUNTS)}
        self.calls = []
        self.restore_counts = None             # what a restore yields, when overridden
        self.change_during_dump = False

    def __call__(self, command, *, stdin=None, stdout=None, stderr=None, timeout=None, check=False):
        assert command[:2] == ["container", "exec"]
        args = [a for a in command[2:] if a != "-i"][1:]
        self.calls.append(args[0] if args[0] != "psql" else "psql:" + args[args.index("-d") + 1])

        def ok(out=b""):
            return subprocess.CompletedProcess(command, 0, out, b"")
        database = args[args.index("-d") + 1] if "-d" in args else None
        if args[0] == "psql":
            return ok(json.dumps(self.databases[database]).encode())
        if args[0] == "pg_dump":
            assert database == "unifi-protect"
            stdout.write(b"PGDMP-fixture")
            if self.change_during_dump:
                self.databases["unifi-protect"] = {**COUNTS, "embeddings": 3}
            return ok()
        if args[0] == "createdb":
            assert args[-1] not in self.databases
            self.databases[args[-1]] = None
            return ok()
        if args[0] == "pg_restore":
            assert database != "unifi-protect" and stdin.read() == b"PGDMP-fixture"
            self.databases[database] = self.restore_counts or dict(COUNTS)
            return ok()
        if args[0] == "dropdb":
            assert args[-1] != "unifi-protect"
            self.databases.pop(args[-1], None)
            return ok()
        raise AssertionError(args)


def test_backup_then_verify_round_trips_through_a_scratch_database(tmp_path):
    fake = FakeContainer()
    profile = tmp_path / "search-profile.json"
    profile.write_text(json.dumps({"revision": "a" * 64}))
    manifest = backup(fake, "pg", tmp_path / "out", profile)
    assert manifest["counts"] == COUNTS and manifest["profile"]["revision"] == "a" * 64
    dump = tmp_path / "out" / manifest["dump"]
    assert dump.read_bytes() == b"PGDMP-fixture" and oct(dump.stat().st_mode)[-3:] == "600"
    result = verify(fake, "pg", tmp_path / "out" / f"search-{manifest['created']}.json")
    assert result["verified"] and result["counts"] == COUNTS
    saved = json.loads((tmp_path / "out" / f"search-{manifest['created']}.json").read_text())
    assert saved["verified"]["restore_counts_match"] is True
    assert set(fake.databases) == {"unifi-protect"}          # scratch database dropped
    assert fake.databases["unifi-protect"] == COUNTS          # live database untouched
    assert "pg_restore" in fake.calls and fake.calls[-1] == "dropdb"


def test_a_restore_with_different_counts_fails_and_still_drops_the_scratch_database(tmp_path):
    fake = FakeContainer()
    manifest = backup(fake, "pg", tmp_path)
    fake.restore_counts = {**COUNTS, "embeddings": 1}
    with pytest.raises(BackupError, match="differ"):
        verify(fake, "pg", tmp_path / f"search-{manifest['created']}.json")
    assert set(fake.databases) == {"unifi-protect"}


def test_a_tampered_dump_is_refused_before_any_restore(tmp_path):
    fake = FakeContainer()
    manifest = backup(fake, "pg", tmp_path)
    (tmp_path / manifest["dump"]).write_bytes(b"other")
    with pytest.raises(BackupError, match="digest"):
        verify(fake, "pg", tmp_path / f"search-{manifest['created']}.json")
    assert "createdb" not in fake.calls


def test_a_backup_taken_while_the_index_changes_is_discarded(tmp_path):
    fake = FakeContainer()
    fake.change_during_dump = True
    with pytest.raises(BackupError, match="changed"):
        backup(fake, "pg", tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_the_cli_prints_counts_and_digests_only(tmp_path, capsys):
    fake = FakeContainer()
    assert main(["--container", "pg", "backup", "--out", str(tmp_path)], run=fake) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"manifest", "bytes", "sha256", "counts"} and len(report["sha256"]) == 12
    assert main(["--container", "pg", "verify", str(tmp_path / report["manifest"])], run=fake) == 0
    assert json.loads(capsys.readouterr().out)["verified"] is True


def test_failures_report_only_the_first_error_line(tmp_path, capsys):
    def failing(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, b"", b"psql: error: connection refused\nsecond line")
    assert main(["backup", "--out", str(tmp_path)], run=failing) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["detail"] == "psql failed: psql: error: connection refused"


def test_invalid_container_names_are_refused():
    with pytest.raises(SystemExit):
        main(["--container", "pg; rm -rf", "verify", "x"], run=None)
    assert search_backup._NAME.match("local-postgres-search")


# --- #5 backup expiry ------------------------------------------------------


def _stamp_time(stamp):
    return _time.mktime(_time.strptime(stamp, "%Y%m%dT%H%M%S"))


def _backup(directory, stamp, *, verified=False):
    (directory / f"search-{stamp}.dump").write_bytes(b"PGDMP-fixture")
    value = {"dump": f"search-{stamp}.dump", "sha256": hashlib.sha256(b"PGDMP-fixture").hexdigest(), "counts": COUNTS}
    if verified:
        value["verified"] = {"at": stamp, "restore_counts_match": True}
    (directory / f"search-{stamp}.json").write_text(json.dumps(value))


STAMPS = ["20260801T010000", "20260805T010000", "20260810T010000",
          "20260901T010000", "20260920T010000", "20260926T010000"]
NOW = _stamp_time("20260927T010000")


def test_prune_is_a_dry_run_and_keeps_recent_and_newest_verified(tmp_path):
    for stamp in STAMPS:
        _backup(tmp_path, stamp, verified=stamp == "20260801T010000")
    before = sorted(p.name for p in tmp_path.iterdir())
    plan = prune(tmp_path, keep=2, max_age_days=30, now=NOW)
    # Older than 30 days and beyond the newest two: 05 Aug and 10 Aug. 01 Aug is
    # the only verified backup, and 01 Sep is under 30 days old, so both stay.
    assert plan == {"applied": False, "kept": 4, "newest_verified": "search-20260801T010000",
                    "expired": ["search-20260810T010000", "search-20260805T010000"]}
    assert sorted(p.name for p in tmp_path.iterdir()) == before       # nothing deleted
    applied = prune(tmp_path, keep=2, max_age_days=30, now=NOW, apply=True)
    assert applied["expired"] == plan["expired"]
    left = sorted(p.name for p in tmp_path.iterdir())
    assert "search-20260805T010000.dump" not in left and "search-20260810T010000.json" not in left
    assert "search-20260801T010000.dump" in left and len(left) == 8     # four pairs remain
    assert prune(tmp_path, keep=2, max_age_days=30, now=NOW)["expired"] == []   # converged


def test_prune_never_goes_below_keep_even_when_everything_is_old(tmp_path):
    for stamp in STAMPS[:3]:
        _backup(tmp_path, stamp)
    plan = prune(tmp_path, keep=3, max_age_days=1, now=NOW, apply=True)
    assert plan["expired"] == [] and len(list(tmp_path.iterdir())) == 6


@pytest.mark.parametrize("damage", ["orphan_dump", "symlink", "stray", "bad_manifest", "wrong_dump"])
def test_prune_refuses_an_ambiguous_directory_untouched(tmp_path, damage):
    for stamp in STAMPS:
        _backup(tmp_path, stamp)
    if damage == "orphan_dump":
        (tmp_path / "search-20260701T010000.dump").write_bytes(b"PGDMP")
    elif damage == "symlink":
        (tmp_path / "search-20260702T010000.json").symlink_to(tmp_path / "search-20260801T010000.json")
    elif damage == "stray":
        (tmp_path / "search-notes.txt").write_text("x")
    elif damage == "bad_manifest":
        (tmp_path / "search-20260801T010000.json").write_text("{not json")
    else:
        (tmp_path / "search-20260801T010000.json").write_text(json.dumps({"dump": "search-other.dump"}))
    before = sorted(p.name for p in tmp_path.iterdir())
    with pytest.raises(BackupError, match="review it first|does not name"):
        prune(tmp_path, keep=1, max_age_days=1, now=NOW, apply=True)
    assert sorted(p.name for p in tmp_path.iterdir()) == before


@pytest.mark.parametrize("keep,age", [(0, 30), (2, 0), (True, 30)])
def test_prune_rejects_unsafe_bounds(tmp_path, keep, age):
    with pytest.raises(BackupError):
        prune(tmp_path, keep=keep, max_age_days=age)


def test_prune_cli_is_dry_by_default(tmp_path, capsys):
    for stamp in STAMPS:
        _backup(tmp_path, stamp)
    assert main(["prune", "--out", str(tmp_path), "--keep", "1", "--max-age-days", "1"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["applied"] is False and report["expired"] and len(list(tmp_path.iterdir())) == 12


# --- #10 read-only schema check against the pinned profile -------------------

from aikey.search_backup import schema_check  # noqa: E402

PROFILE = {"profile": "clip-basic-v1", "model": "clip-ViT-L-14", "dimensions": 768}


class SchemaDouble:
    """Answers the two catalog queries; records every command it is asked to run."""

    def __init__(self, *, extension="0.8.6", embedding_type="vector(768)", widths=(768,),
                 rows=5, others=()):
        self.schema = {"extension": extension, "embedding_type": embedding_type,
                       "vector_columns": ([{"table": "ramDetections", "column": "embedding",
                                            "type": embedding_type}] if embedding_type else [])
                       + list(others)}
        self.stored = {"rows_with_embedding": rows, "stored_dimensions": list(widths)}
        self.sql = []

    def __call__(self, command, *, stdin=None, stdout=None, stderr=None, timeout=None, check=False):
        sql = command[-1]
        self.sql.append(sql)
        reply = self.schema if "pg_extension" in sql else self.stored
        return subprocess.CompletedProcess(command, 0, json.dumps(reply).encode(), b"")


def test_a_matching_store_is_compatible_and_only_read():
    double = SchemaDouble(others=[
        {"table": "sessionEmbeddings", "column": "vector", "type": "vector(384)", "kind": "table"},
        {"table": "sessionEmbeddings_hnsw", "column": "vector", "type": "vector(384)", "kind": "index"}])
    report = schema_check(double, "fixture", PROFILE)
    assert report["compatible"] is True and report["problems"] == []
    assert (report["embedding_type"], report["stored_dimensions"], report["rows_with_embedding"]) == (
        "vector(768)", [768], 5)
    # Another profile's vectors are reported, not treated as a failure.
    assert report["other_vector_columns"] == [                    # indexes are not columns
        {"table": "sessionEmbeddings", "column": "vector", "type": "vector(384)", "kind": "table"}]
    assert all(sql.lstrip().lower().startswith("select") for sql in double.sql)
    import re as _re
    assert not any(_re.search(r"\b(insert|update|delete|alter|drop|create|truncate|grant)\b", sql, _re.I)
                   for sql in double.sql)


@pytest.mark.parametrize("double,problem", [
    (SchemaDouble(embedding_type="vector(384)", widths=(384,)), "declared vector(384)"),
    (SchemaDouble(widths=(768, 384)), "widths [384, 768]"),
    (SchemaDouble(embedding_type="vector", widths=(512,)), "widths [512]"),
    (SchemaDouble(extension=None), "pgvector extension"),
    (SchemaDouble(embedding_type=None), "does not exist"),
    (SchemaDouble(embedding_type="text"), "not a vector column"),
])
def test_a_mismatched_store_is_refused(double, problem):
    report = schema_check(double, "fixture", PROFILE)
    assert report["compatible"] is False and any(problem in p for p in report["problems"])


def test_an_untyped_vector_column_is_judged_by_what_it_stores():
    assert schema_check(SchemaDouble(embedding_type="vector", widths=(768,)), "f", PROFILE)["compatible"]
    empty = schema_check(SchemaDouble(widths=(), rows=0), "f", PROFILE)
    assert empty["compatible"] is True and empty["stored_dimensions"] == []


@pytest.mark.parametrize("profile", [{}, {"dimensions": "768"}, {"dimensions": 0}, None])
def test_a_profile_without_valid_dimensions_is_refused(profile):
    with pytest.raises(BackupError, match="valid dimensions"):
        schema_check(SchemaDouble(), "fixture", profile)


def test_the_schema_check_cli_exits_nonzero_on_a_mismatch(tmp_path, capsys):
    profile = tmp_path / "search-profile.json"
    profile.write_text(json.dumps(PROFILE))
    assert main(["schema-check", "--profile", str(profile)], run=SchemaDouble()) == 0
    assert json.loads(capsys.readouterr().out)["compatible"] is True
    assert main(["schema-check", "--profile", str(profile)],
                run=SchemaDouble(embedding_type="vector(384)", widths=(384,))) == 2
    assert json.loads(capsys.readouterr().out)["compatible"] is False


def test_failed_dump_does_not_block_retention_or_retry(tmp_path, monkeypatch):
    fake = FakeContainer()
    _backup(tmp_path, STAMPS[0], verified=True)
    monkeypatch.setattr(search_backup.time, "strftime", lambda fmt: STAMPS[-1])

    def disk_full(command, **kwargs):
        if "pg_dump" in command:
            kwargs["stdout"].write(b"partial")
            return subprocess.CompletedProcess(command, 1, b"", b"out of space")
        return fake(command, **kwargs)

    with pytest.raises(BackupError, match="pg_dump failed"):
        backup(disk_full, "pg", tmp_path)
    assert prune(tmp_path, now=NOW)["newest_verified"] == "search-" + STAMPS[0]
    assert backup(fake, "pg", tmp_path)["counts"] == COUNTS


def test_killed_dump_writer_does_not_block_completed_backups(tmp_path):
    import os
    from pathlib import Path
    import signal
    import sys

    child = """
import os, signal, sys
from pathlib import Path
from aikey import search_backup
search_backup.counts = lambda *args: {}
def interrupted(*args, stdout, **kwargs):
    stdout.write(b'partial')
    stdout.flush()
    os.kill(os.getpid(), signal.SIGKILL)
search_backup.backup(interrupted, 'pg', Path(sys.argv[1]))
"""
    _backup(tmp_path, STAMPS[0], verified=True)
    env = {**os.environ, "PYTHONPATH": str(Path(search_backup.__file__).resolve().parents[1])}
    result = subprocess.run([sys.executable, "-c", child, str(tmp_path)], env=env, timeout=10)
    assert result.returncode == -signal.SIGKILL
    assert prune(tmp_path, apply=True, now=NOW)["newest_verified"] == "search-" + STAMPS[0]
    assert backup(FakeContainer(), "pg", tmp_path)["counts"] == COUNTS


@pytest.mark.parametrize("phase", ["before_commit", "after_commit"])
def test_sigkill_at_manifest_link_is_none_or_a_complete_pair(tmp_path, monkeypatch, phase):
    import os
    from pathlib import Path
    import signal
    import sys

    child = """
import os, signal, sys
from pathlib import Path
from aikey import search_backup as mod
from test_search_backup import FakeContainer
out, stamp, phase = sys.argv[1:]
mod.time.strftime = lambda fmt: stamp
link = os.link
def interrupted(src, dst):
    if phase == 'after_commit':
        link(src, dst)
    os.kill(os.getpid(), signal.SIGKILL)
mod.os.link = interrupted
mod.backup(FakeContainer(), 'pg', Path(out))
"""
    prior, current = STAMPS[0], STAMPS[-1]
    _backup(tmp_path, prior, verified=True)
    prior_bytes = {p: p.read_bytes() for p in tmp_path.iterdir()}
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(map(str, [
        Path(search_backup.__file__).resolve().parents[1], Path(__file__).parent.resolve()]))}
    result = subprocess.run([sys.executable, "-c", child, str(tmp_path), current, phase],
                            env=env, timeout=10)
    assert result.returncode == -signal.SIGKILL
    after = phase == "after_commit"
    manifest = tmp_path / f"search-{current}.json"
    assert manifest.exists() == after
    assert not manifest.with_suffix(".dump").exists()
    assert prune(tmp_path, apply=True, now=NOW)["kept"] == 1 + after
    assert all(p.read_bytes() == raw for p, raw in prior_bytes.items())
    fake = FakeContainer()
    assert verify(fake, "pg", tmp_path / f"search-{prior}.json")["verified"]
    monkeypatch.setattr(search_backup.time, "strftime", lambda fmt: current)
    if after:
        before = {p: p.read_bytes() for p in tmp_path.iterdir()}
        with pytest.raises(FileExistsError):
            backup(fake, "pg", tmp_path)
        assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}
    else:
        backup(fake, "pg", tmp_path)  # even the same timestamp can retry
    assert verify(fake, "pg", manifest)["verified"]


def test_prune_v2_only_unlinks_referenced_expired_payload(tmp_path, monkeypatch):
    stamps = iter(STAMPS)
    monkeypatch.setattr(search_backup.time, "strftime", lambda fmt: next(stamps))
    first = backup(FakeContainer(), "pg", tmp_path)
    second = backup(FakeContainer(), "pg", tmp_path)
    unrelated = tmp_path / (".index-v2-" + STAMPS[0] + "-" + "0" * 32 + ".dump")
    unrelated.write_bytes(b"interrupted")
    assert prune(tmp_path, keep=1, max_age_days=1, now=NOW, apply=True)["expired"] == ["search-" + STAMPS[0]]
    assert not (tmp_path / first["dump"]).exists()
    assert unrelated.exists() and (tmp_path / second["dump"]).is_file()


def test_v2_manifest_never_claims_an_unrelated_legacy_dump(tmp_path, monkeypatch):
    stamp = STAMPS[0]
    monkeypatch.setattr(search_backup.time, "strftime", lambda fmt: stamp)
    backup(FakeContainer(), "pg", tmp_path)
    (tmp_path / f"search-{stamp}.dump").write_bytes(b"unknown legacy orphan")
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(BackupError, match="legacy dump"):
        prune(tmp_path, apply=True, now=NOW)
    with pytest.raises(BackupError, match="legacy dump"):
        backup(FakeContainer(), "pg", tmp_path)
    assert before == {p: p.read_bytes() for p in tmp_path.iterdir()}


def test_index_readiness_accepts_only_the_verified_same_stamp_v2_payload(tmp_path):
    from aikey.index_rebuild import _latest_backup

    manifest = backup(FakeContainer(), "pg", tmp_path)
    path = tmp_path / f"search-{manifest['created']}.json"
    verify(FakeContainer(), "pg", path)
    assert _latest_backup(tmp_path, 2, NOW)["verified"]
    value = json.loads(path.read_text())
    value["dump"] = value["dump"].replace(manifest["created"], STAMPS[0])
    path.write_text(json.dumps(value))
    assert not _latest_backup(tmp_path, 2, NOW)["verified"]


def test_directory_sync_error_after_publication_never_removes_referenced_bytes(tmp_path, monkeypatch):
    sync = search_backup._sync_directory

    def fail_after_link(directory):
        if any(directory.glob("search-*.json")):
            raise OSError("directory sync failed")
        sync(directory)

    monkeypatch.setattr(search_backup, "_sync_directory", fail_after_link)
    with pytest.raises(OSError, match="directory sync failed"):
        backup(FakeContainer(), "pg", tmp_path)
    monkeypatch.setattr(search_backup, "_sync_directory", sync)
    assert verify(FakeContainer(), "pg", next(tmp_path.glob("search-*.json")))["verified"]


@pytest.mark.parametrize("apply", [False, True])
def test_prune_preserves_older_verified_dump_if_newest_verified_bytes_changed(tmp_path, apply):
    for stamp in STAMPS[:2]:
        _backup(tmp_path, stamp, verified=True)
    (tmp_path / f"search-{STAMPS[1]}.dump").write_bytes(b"PGDMP-damaged")
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(BackupError, match="digest"):
        prune(tmp_path, keep=1, max_age_days=1, now=NOW, apply=apply)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_leading_dash_container_name_is_refused_before_runner(tmp_path):
    called = []

    def forbidden_runner(command, **kwargs):
        called.append(command)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    with pytest.raises(SystemExit):
        main(["--container", "-bad", "backup", "--out", str(tmp_path)], run=forbidden_runner)
    with pytest.raises(BackupError, match="invalid container name"):
        search_backup._exec(forbidden_runner, "-bad", ["psql", "-c", "select 1"])
    assert called == []


def test_backup_refuses_non_private_existing_output_directory(tmp_path):
    out_dir = tmp_path / "public-out"
    out_dir.mkdir(mode=0o755)
    out_dir.chmod(0o755)
    fake = FakeContainer()
    with pytest.raises(BackupError, match="private directory"):
        backup(fake, "pg", out_dir)
    assert fake.calls == []


def test_verify_and_sha256_refuse_symlinked_manifest_and_dump(tmp_path):
    fake = FakeContainer()
    manifest = backup(fake, "pg", tmp_path)
    manifest_path = tmp_path / f"search-{manifest['created']}.json"
    real_manifest = tmp_path / "real-manifest.json"
    manifest_path.rename(real_manifest)
    manifest_path.symlink_to(real_manifest)
    with pytest.raises(BackupError):
        verify(fake, "pg", manifest_path)
    manifest_path.unlink()
    real_manifest.rename(manifest_path)

    dump_path = tmp_path / manifest["dump"]
    real_dump = tmp_path / "real.dump"
    dump_path.rename(real_dump)
    dump_path.symlink_to(real_dump)
    with pytest.raises(BackupError):
        verify(fake, "pg", manifest_path)
    assert "createdb" not in fake.calls
