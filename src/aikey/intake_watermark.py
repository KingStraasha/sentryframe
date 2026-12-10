"""Durable restart intake gap watermark; records timestamps and counts only."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import secrets
import stat
import time

FILENAME = "intake-watermark.json"
SCHEMA = 1
MAX_BYTES = 4096
SCOPE = "interval_since_last_accepted_task_not_a_loss_count"
UNREADABLE_REASON = "watermark_unreadable"
_MAX_FUTURE_SKEW_S = 300.0
_FIELDS = frozenset({
    "schema",
    "starts",
    "started_at",
    "last_task_at",
    "last_gap_seconds",
    "max_gap_seconds",
    "clean_stop",
    "reset",
})


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise ValueError("non_finite_json_constant")


def _finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("non_finite_json_float")
    return parsed


def _parse_json(raw: bytes) -> dict[str, object]:
    value = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=_unique_pairs,
        parse_constant=_reject_constant,
        parse_float=_finite_float,
    )
    if not isinstance(value, dict):
        raise ValueError("watermark_not_object")
    return value


def _is_valid_timestamp(value: object, reference_now: float) -> bool:
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and 0 <= value <= reference_now + _MAX_FUTURE_SKEW_S
    )


def _is_valid_non_negative(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _validate_record(value: dict[str, object], reference_now: float) -> dict[str, object]:
    if set(value) != _FIELDS:
        raise ValueError("watermark_fields_mismatch")
    if type(value["schema"]) is not int or value["schema"] != SCHEMA:
        raise ValueError("watermark_schema_mismatch")
    if type(value["starts"]) is not int or value["starts"] < 0:
        raise ValueError("watermark_invalid_starts")
    if type(value["clean_stop"]) is not bool or type(value["reset"]) is not bool:
        raise ValueError("watermark_invalid_bool")
    for ts_key in ("started_at", "last_task_at"):
        ts = value[ts_key]
        if ts is not None and not _is_valid_timestamp(ts, reference_now):
            raise ValueError("watermark_invalid_timestamp")
    for gap_key in ("last_gap_seconds", "max_gap_seconds"):
        gap = value[gap_key]
        if gap is not None and not _is_valid_non_negative(gap):
            raise ValueError("watermark_invalid_gap")
    return value


def _resolve_now(now: float | None) -> float:
    if now is None:
        return time.time()
    if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
        raise ValueError("invalid_timestamp")
    return float(now)


def _fresh_record(
    *,
    starts: int = 0,
    started_at: float | None = None,
    reset: bool = False,
) -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "starts": starts,
        "started_at": started_at,
        "last_task_at": None,
        "last_gap_seconds": None,
        "max_gap_seconds": None,
        "clean_stop": False,
        "reset": reset,
    }


class IntakeWatermark:
    """Persist and report the elapsed interval since the last accepted worker task."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._record: dict[str, object] = _fresh_record()
        self._observed = False
        self._reason: str | None = None
        self._begun = False

    def _open_dir(self, *, create: bool) -> int:
        if create:
            if self.root.is_symlink():
                raise PermissionError("watermark_directory_symlink")
            self.root.mkdir(mode=0o700, exist_ok=True)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        if hasattr(os, "O_NONBLOCK"):
            flags |= os.O_NONBLOCK
        dir_fd = os.open(self.root, flags)
        try:
            info = os.fstat(dir_fd)
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise PermissionError("watermark_directory_not_private")
            return dir_fd
        except BaseException:
            os.close(dir_fd)
            raise

    def _read(self, dir_fd: int, reference_now: float) -> dict[str, object] | None:
        flags = os.O_RDONLY | os.O_NOFOLLOW
        if hasattr(os, "O_NONBLOCK"):
            flags |= os.O_NONBLOCK
        try:
            fd = os.open(FILENAME, flags, dir_fd=dir_fd)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or info.st_size > MAX_BYTES
            ):
                raise ValueError("watermark_unreadable")
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("watermark_unreadable")
        return _validate_record(_parse_json(raw), reference_now)

    def _write(self, dir_fd: int, record: dict[str, object]) -> None:
        payload = (json.dumps(record, allow_nan=False, separators=(",", ":")) + "\n").encode(
            "utf-8"
        )
        tmp = ".intake-watermark-" + secrets.token_hex(16)
        flags = os.O_EXCL | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW
        tmp_fd = os.open(tmp, flags, 0o600, dir_fd=dir_fd)
        try:
            with os.fdopen(tmp_fd, "wb") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(payload)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, FILENAME, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        finally:
            try:
                os.unlink(tmp, dir_fd=dir_fd)
            except FileNotFoundError:
                pass
        os.fsync(dir_fd)

    def begin(self, now: float | None = None) -> dict[str, object]:
        try:
            now_ts = _resolve_now(now)
        except ValueError:
            now_ts = time.time()

        try:
            dir_fd = self._open_dir(create=True)
        except (OSError, ValueError, PermissionError):
            self._record = _fresh_record(starts=1, started_at=now_ts, reset=True)
            self._observed = False
            self._reason = UNREADABLE_REASON
            self._begun = False
            return self.status()

        try:
            previous: dict[str, object] | None = None
            unreadable = False
            try:
                previous = self._read(dir_fd, max(now_ts, time.time()))
            except (OSError, ValueError, TypeError, OverflowError, UnicodeError, RecursionError):
                unreadable = True

            if unreadable:
                record = _fresh_record(starts=1, started_at=now_ts, reset=True)
                observed = False
                reason: str | None = UNREADABLE_REASON
            elif previous is None:
                record = _fresh_record(starts=1, started_at=now_ts, reset=False)
                observed = False
                reason = None
            else:
                prev_last_task = previous["last_task_at"]
                prev_max_gap = previous["max_gap_seconds"]
                if prev_last_task is not None:
                    last_gap: float | None = max(0.0, now_ts - float(prev_last_task))
                    max_gap: float | None = (
                        last_gap if prev_max_gap is None else max(float(prev_max_gap), last_gap)
                    )
                    observed = True
                else:
                    last_gap = None
                    max_gap = float(prev_max_gap) if prev_max_gap is not None else None
                    observed = False
                record = {
                    "schema": SCHEMA,
                    "starts": int(previous["starts"]) + 1,
                    "started_at": now_ts,
                    "last_task_at": float(prev_last_task) if prev_last_task is not None else None,
                    "last_gap_seconds": last_gap,
                    "max_gap_seconds": max_gap,
                    "clean_stop": False,
                    "reset": False,
                }
                reason = None

            try:
                self._write(dir_fd, record)
            except (OSError, ValueError, TypeError):
                record = _fresh_record(starts=1, started_at=now_ts, reset=True)
                observed = False
                reason = UNREADABLE_REASON

            self._record = record
            self._observed = observed
            self._reason = reason
            self._begun = True
            return self.status()
        finally:
            os.close(dir_fd)

    def observe(self, now: float | None = None) -> None:
        try:
            now_ts = _resolve_now(now)
        except ValueError:
            return
        updated = dict(self._record)
        updated["last_task_at"] = now_ts
        self._record = updated
        try:
            dir_fd = self._open_dir(create=True)
        except (OSError, ValueError, PermissionError):
            return
        try:
            self._write(dir_fd, updated)
        except (OSError, ValueError, TypeError):
            pass
        finally:
            os.close(dir_fd)

    def finish(self, now: float | None = None) -> None:
        if not self._begun:
            return
        updated = dict(self._record)
        updated["clean_stop"] = True
        self._record = updated
        try:
            dir_fd = self._open_dir(create=False)
        except (OSError, ValueError, PermissionError):
            return
        try:
            self._write(dir_fd, updated)
        except (OSError, ValueError, TypeError):
            pass
        finally:
            os.close(dir_fd)

    def status(self) -> dict[str, object]:
        return {
            **self._record,
            "observed": self._observed,
            "scope": SCOPE,
            "reason": self._reason,
        }
