"""Back up the Find Anything search index and prove the backup restores (#18).

``backup`` writes a ``pg_dump -Fc`` of the search database plus a manifest of
table row counts, embedding counts, vector dimensions and the pinned encoder
profile. ``verify`` restores a dump into a scratch database in the same
PostgreSQL container, compares it with the manifest and drops the scratch
database. Neither step writes to the live database. Only counts, dimensions
and digests are printed; no row content leaves the database.

``schema_check`` reads, and only reads, the storage Protect uses for basic
search: the pgvector version, the declared type of ``ramDetections.embedding``,
the widths actually stored, and any other vector columns. It fails when they
disagree with the pinned encoder profile, so vectors of two widths are never
mixed (#10).

``prune`` expires old backups (#5). A dump holds captions, embeddings and
search rows, so it must not be kept forever. It is a dry run unless
``apply`` is set, and it always keeps the newest verified backup.

Restoring over the live index is a manual rollback step (see
docs/evidence/find-anything-contract.md), taken only with Protect's search
host disconnected.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import time
from typing import Callable, Sequence

USER = DATABASE = "unifi-protect"
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_MANIFEST_MAX_BYTES = 1024 * 1024
_DUMP_MAX_BYTES = 16 * 1024 * 1024 * 1024
_COUNTS_SQL = r"""
select json_build_object(
  'tables', (select coalesce(json_object_agg(t.relname, t.n), '{}'::json) from (
      select c.relname, (xpath('/row/n/text()', query_to_xml(
          format('select count(*) as n from %I.%I', n.nspname, c.relname), false, true, '')))[1]::text::bigint as n
      from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where c.relkind = 'r' and n.nspname = 'public' order by c.relname) t),
  'embeddings', (select count(*) from "ramDetections" where embedding is not null),
  'session_embeddings', case when to_regclass('public."smartDetectSessionsSearch"') is null then null else
    (xpath('/row/n/text()',query_to_xml('select count(*) as n from public."smartDetectSessionsSearch" '
      'where "descEmbedding" is not null',false,true,'')))[1]::text::bigint end,
  'dimensions', (select coalesce(json_agg(distinct vector_dims(embedding)), '[]'::json)
                 from "ramDetections" where embedding is not null))
"""

_SCHEMA_SQL = r"""
select json_build_object(
  'extension', (select extversion from pg_extension where extname = 'vector'),
  'embedding_type', (select format_type(a.atttypid, a.atttypmod)
      from pg_attribute a join pg_class c on c.oid = a.attrelid
      join pg_namespace n on n.oid = c.relnamespace
      where n.nspname = 'public' and c.relname = 'ramDetections'
        and a.attname = 'embedding' and not a.attisdropped),
  'vector_columns', (select coalesce(json_agg(json_build_object(
          'table', c.relname, 'column', a.attname, 'type', format_type(a.atttypid, a.atttypmod),
          'kind', case c.relkind when 'i' then 'index' else 'table' end)
          order by c.relname, a.attname), '[]'::json)
      from pg_attribute a join pg_class c on c.oid = a.attrelid
      join pg_namespace n on n.oid = c.relnamespace join pg_type t on t.oid = a.atttypid
      where n.nspname = 'public' and t.typname = 'vector' and a.attnum > 0 and not a.attisdropped))
"""
_STORED_SQL = r"""
select json_build_object(
  'rows_with_embedding', (select count(*) from "ramDetections" where embedding is not null),
  'stored_dimensions', (select coalesce(json_agg(distinct vector_dims(embedding)), '[]'::json)
                        from "ramDetections" where embedding is not null))
"""
_VECTOR_TYPE = re.compile(r"vector(?:\((\d{1,5})\))?\Z")

Runner = Callable[..., subprocess.CompletedProcess]


class BackupError(RuntimeError):
    """The search index could not be backed up or its backup did not verify."""


def _open_regular(path: Path, max_bytes: int | None = None):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise BackupError(f"Refusing to open {Path(path).name}: {exc.strerror or type(exc).__name__}") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise BackupError("Backup file must be a regular file")
        if max_bytes is not None and info.st_size > max_bytes:
            raise BackupError("Backup file exceeds maximum allowed size")
        return os.fdopen(fd, "rb")
    except Exception:
        os.close(fd)
        raise


def _read_regular_bytes(path: Path, max_bytes: int) -> bytes:
    with _open_regular(path, max_bytes) as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise BackupError("Backup file exceeds maximum allowed size")
    return data


def _exec(run: Runner, container: str, args: Sequence[str], *, stdin=None, stdout=None,
          timeout: float = 600) -> subprocess.CompletedProcess:
    if not isinstance(container, str) or not _NAME.fullmatch(container):
        raise BackupError("invalid container name")
    command = ["container", "exec", *(["-i"] if stdin is not None else []), container, *args]
    result = run(command, stdin=stdin, stdout=stdout if stdout is not None else subprocess.PIPE,
                 stderr=subprocess.PIPE, timeout=timeout, check=False)
    if result.returncode != 0:
        # PostgreSQL errors name objects, never row content; keep only the first line.
        detail = (result.stderr or b"").decode(errors="replace").strip().splitlines()[:1]
        raise BackupError(f"{args[0]} failed: {detail[0] if detail else result.returncode}")
    return result


def counts(run: Runner, container: str, database: str = DATABASE) -> dict:
    result = _exec(run, container, ["psql", "-X", "-U", USER, "-d", database, "-Atq", "-c", _COUNTS_SQL])
    value = json.loads(result.stdout)
    if not isinstance(value, dict) or not isinstance(value.get("tables"), dict):
        raise BackupError("Unexpected count reply")
    return value


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def valid_dump_reference(manifest_name: str, dump: object) -> bool:
    """Bind both supported dump layouts to one timestamp, never a path."""
    match = re.fullmatch(r"search-([0-9]{8}T[0-9]{6})\.json", manifest_name)
    return bool(match and isinstance(dump, str) and (
        dump == manifest_name[:-5] + ".dump" or
        re.fullmatch(rf"\.index-v2-{match[1]}-[0-9a-f]{{32}}\.dump", dump)))


def _read_profile(path: Path) -> dict:
    from .startup_configuration import read_snapshot
    raw, _ = read_snapshot(path, limit=16384)
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Profile must be a JSON object")
    return value


def backup(run: Runner, container: str, out_dir: Path, profile_path: Path | None = None) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    out_info = out_dir.lstat()
    if (not stat.S_ISDIR(out_info.st_mode) or out_info.st_uid != os.geteuid()
            or out_info.st_mode & 0o077):
        raise BackupError("Backup directory must be a private directory owned by this user")
    stamp = time.strftime("%Y%m%dT%H%M%S")
    path = out_dir / f"search-{stamp}.json"
    if os.path.lexists(path.with_suffix(".dump")):
        raise BackupError("This timestamp already has a legacy dump; refusing to publish")
    before = counts(run, container)
    dump = out_dir / f".index-v2-{stamp}-{secrets.token_hex(16)}.dump"
    fd = os.open(dump, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    discard = True
    try:
        with os.fdopen(fd, "wb") as output:
            _exec(run, container, ["pg_dump", "-U", USER, "-d", DATABASE, "-Fc", "--no-owner"], stdout=output)
            output.flush()
            os.fsync(output.fileno())
        if before != counts(run, container):
            raise BackupError("The index changed during the backup; retry")
        manifest = {"dump": dump.name, "sha256": _sha256(dump), "bytes": dump.stat().st_size,
                    "created": stamp, "counts": before}
        if profile_path is not None and Path(profile_path).is_file():
            manifest["profile"] = _read_profile(Path(profile_path))
            session_profile = Path(profile_path).parent/'session-search'/'search-profile.json'
            if session_profile.is_file():
                manifest["session_profile"] = _read_profile(session_profile)
        with tempfile.NamedTemporaryFile(dir=out_dir, prefix=".incomplete-index-", mode="wb") as staged:
            staged.write((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
            staged.flush()
            os.fsync(staged.fileno())
            _sync_directory(out_dir)  # persist the payload name before the commit record
            discard = False  # never roll back a possibly published manifest's payload
            try:
                os.link(staged.name, path)  # single no-replacement commit point
            except FileExistsError:
                discard = True
                raise
            _sync_directory(out_dir)
        return manifest
    finally:
        if discard:
            dump.unlink()


def verify(run: Runner, container: str, manifest_path: Path) -> dict:
    manifest = json.loads(_read_regular_bytes(Path(manifest_path), _MANIFEST_MAX_BYTES).decode())
    if not isinstance(manifest, dict) or not valid_dump_reference(Path(manifest_path).name, manifest.get("dump")):
        raise BackupError("A backup manifest does not name its own dump")
    dump = Path(manifest_path).parent / manifest["dump"]
    if _sha256(dump) != manifest["sha256"]:
        raise BackupError("Dump digest does not match its manifest")
    scratch = f"aikey_restore_check_{secrets.token_hex(6)}"
    if not _NAME.match(scratch) or scratch == DATABASE:
        raise BackupError("Invalid scratch database name")
    _exec(run, container, ["createdb", "-U", USER, scratch])
    try:
        with _open_regular(dump, _DUMP_MAX_BYTES) as source:
            _exec(run, container, ["pg_restore", "-U", USER, "-d", scratch, "--no-owner", "--exit-on-error"],
                  stdin=source)
        restored = counts(run, container, scratch)
    finally:
        try:
            _exec(run, container, ["dropdb", "-U", USER, "--if-exists", scratch])
        except BackupError:
            if sys.exc_info()[0] is None:
                raise
    if restored != manifest["counts"]:
        raise BackupError("Restored counts differ from the manifest")
    # Record the outcome so readiness checks can tell a verified backup from
    # one that merely exists (#18).
    manifest["verified"] = {"at": time.strftime("%Y%m%dT%H%M%S"), "restore_counts_match": True}
    # A kill while recording verification leaves the previous complete record,
    # never a visible search-*.tmp that would poison strict legacy retention.
    directory = Path(manifest_path).parent
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".incomplete-index-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, manifest_path)
        _sync_directory(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return {"verified": True, "counts": restored, "sha256": manifest["sha256"]}


def schema_check(run: Runner, container: str, profile: dict) -> dict:
    """Compare Protect's search storage with the pinned encoder; read-only."""
    expected = profile.get("dimensions") if isinstance(profile, dict) else None
    if type(expected) is not int or not 1 <= expected <= 16000:
        raise BackupError("The encoder profile has no valid dimensions")
    query = ["psql", "-X", "-U", USER, "-d", DATABASE, "-Atq", "-c"]
    schema = json.loads(_exec(run, container, [*query, _SCHEMA_SQL]).stdout)
    if not isinstance(schema, dict) or not isinstance(schema.get("vector_columns"), list):
        raise BackupError("Unexpected schema reply")
    problems, stored = [], {"rows_with_embedding": None, "stored_dimensions": None}
    if not schema.get("extension"):
        problems.append("pgvector extension is not installed")
    declared = schema.get("embedding_type")
    match = _VECTOR_TYPE.fullmatch(declared) if isinstance(declared, str) else None
    if declared is None:
        problems.append("ramDetections.embedding does not exist")
    elif match is None:
        problems.append("ramDetections.embedding is not a vector column")
    elif match.group(1) is not None and int(match.group(1)) != expected:
        problems.append(f"ramDetections.embedding is declared {declared}, the profile needs {expected}")
    if declared is not None:
        stored = json.loads(_exec(run, container, [*query, _STORED_SQL]).stdout)
        widths = stored.get("stored_dimensions") if isinstance(stored, dict) else None
        if not isinstance(widths, list) or any(type(w) is not int for w in widths):
            raise BackupError("Unexpected stored-dimension reply")
        if any(width != expected for width in widths):
            problems.append(f"stored vectors have widths {sorted(widths)}, the profile needs {expected}")
    others = [column for column in schema["vector_columns"]
              if column.get("kind", "table") == "table"
              and (column.get("table"), column.get("column")) != ("ramDetections", "embedding")]
    return {"compatible": not problems, "problems": problems, "profile_dimensions": expected,
            "profile_model": profile.get("model"), "extension": schema.get("extension"),
            "embedding_type": declared, **stored, "other_vector_columns": others}


_STAMP = re.compile(r"search-(\d{8}T\d{6})\Z")


def prune(out_dir: Path, *, keep: int = 3, max_age_days: float = 30, apply: bool = False,
          now: float | None = None) -> dict:
    """Expire backups beyond ``keep`` newest that are older than ``max_age_days``.

    Only manifests with a matching legacy or v2 payload are considered; the
    newest verified backup is always kept, so a rollback path survives. Any
    symlink, unmatched file or unreadable manifest stops the run untouched.
    """
    if type(keep) is not int or keep < 1:
        raise BackupError("keep must be at least 1")
    if not isinstance(max_age_days, (int, float)) or isinstance(max_age_days, bool) or not math.isfinite(max_age_days) or max_age_days < 1:
        raise BackupError("max_age_days must be at least 1")
    out_dir = Path(out_dir)
    if out_dir.is_symlink() or not out_dir.is_dir():
        raise BackupError("Backup directory must be a real directory")
    now = time.time() if now is None else now
    stems: dict[str, set[str]] = {}
    for path in out_dir.iterdir():
        if not path.name.startswith("search-"):
            continue
        if path.is_symlink() or not path.is_file():
            raise BackupError("Backup directory holds a symlink or non-file; review it first")
        if path.suffix not in {".dump", ".json"} or not _STAMP.fullmatch(path.stem):
            raise BackupError("Backup directory holds an unexpected search-* file; review it first")
        stems.setdefault(path.stem, set()).add(path.suffix)
    if any(".json" not in suffixes for suffixes in stems.values()):
        raise BackupError("A backup is missing its dump or manifest; review it first")
    backups = []
    for stem in sorted(stems, reverse=True):
        try:
            manifest = json.loads(_read_regular_bytes(out_dir / f"{stem}.json", _MANIFEST_MAX_BYTES).decode())
        except (ValueError, BackupError) as exc:
            raise BackupError("A backup manifest is unreadable; review it first") from exc
        if not isinstance(manifest, dict) or not valid_dump_reference(f"{stem}.json", manifest.get("dump")):
            raise BackupError("A backup manifest does not name its own dump")
        dump = out_dir / manifest["dump"]
        if dump.is_symlink() or not dump.is_file():
            raise BackupError("A backup is missing its regular dump; review it first")
        if ".dump" in stems[stem] and dump.name != f"{stem}.dump":
            raise BackupError("A legacy dump has no matching manifest; review it first")
        created = time.mktime(time.strptime(_STAMP.fullmatch(stem).group(1), "%Y%m%dT%H%M%S"))
        verified = (isinstance(manifest.get("verified"), dict)
                    and manifest["verified"].get("restore_counts_match") is True)
        backups.append({"stem": stem, "dump": dump, "age_days": (now - created) / 86400,
                        "verified": verified, "sha256": manifest.get("sha256")})
    newest_verified = next((b["stem"] for b in backups if b["verified"]), None)
    expire = [b["stem"] for index, b in enumerate(backups)
              if index >= keep and b["age_days"] > max_age_days and b["stem"] != newest_verified]
    if expire and newest_verified is not None:
        retained = next(b for b in backups if b["stem"] == newest_verified)
        if _sha256(retained["dump"]) != retained["sha256"]:
            raise BackupError("Retained backup digest differs from its manifest; review it first")
    if apply:
        for entry in backups:
            if entry["stem"] in expire:
                (out_dir / f"{entry['stem']}.json").unlink()
                _sync_directory(out_dir)
                entry["dump"].unlink()
    return {"applied": apply, "kept": len(backups) - len(expire), "expired": expire,
            "newest_verified": newest_verified}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with _open_regular(Path(path), _DUMP_MAX_BYTES) as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv: list[str] | None = None, run: Runner = subprocess.run) -> int:
    parser = argparse.ArgumentParser(prog="aikey-search-backup")
    parser.add_argument("--container", default="local-postgres-search")
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("backup")
    make.add_argument("--out", required=True, type=Path)
    make.add_argument("--profile", type=Path, help="search-profile.json to record with the dump")
    check = sub.add_parser("verify")
    check.add_argument("manifest", type=Path)
    shape = sub.add_parser("schema-check", help="compare search storage with the pinned profile")
    shape.add_argument("--profile", required=True, type=Path)
    expire = sub.add_parser("prune", help="expire old backups (dry run unless --apply)")
    expire.add_argument("--out", required=True, type=Path)
    expire.add_argument("--keep", type=int, default=3)
    expire.add_argument("--max-age-days", type=float, default=30)
    expire.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if not _NAME.fullmatch(args.container):
        parser.error("invalid container name")
    try:
        if args.command == "backup":
            manifest = backup(run, args.container, args.out, args.profile)
            report = {"manifest": f"search-{manifest['created']}.json", "bytes": manifest["bytes"],
                      "sha256": manifest["sha256"][:12], "counts": manifest["counts"]}
        elif args.command == "schema-check":
            report = schema_check(run, args.container, _read_profile(args.profile))
            print(json.dumps(report, sort_keys=True))
            return 0 if report["compatible"] else 2
        elif args.command == "prune":
            report = prune(args.out, keep=args.keep, max_age_days=args.max_age_days, apply=args.apply)
        else:
            result = verify(run, args.container, args.manifest)
            report = {"verified": True, "sha256": result["sha256"][:12], "counts": result["counts"]}
    except (BackupError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": type(exc).__name__, "detail": str(exc)}))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
