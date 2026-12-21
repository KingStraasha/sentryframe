"""Private last observation per retroactive job/refusal; never a request log."""
import hashlib
import json
import math
import os
import re
import stat
import time


def token(value, maximum=128):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,%d}" % maximum, value) else None


def project(body, outcome, reason, normalized, when):
    camera, event = token(body.get("camera")), token(body.get("event"))
    received, selected, ties = [], [], 0
    if normalized:
        body = normalized[3]
        groups = {}
        for item in body["images"]:
            conf = item.get("confidence")
            raw = conf if type(conf) in (int, float) and math.isfinite(conf) else None
            row = {key: item[key] for key in ("imageId", "trackerId", "keyMoment")}
            row.update(confidence=raw, objectType=token(item.get("objectType"), 64))
            received.append(row)
            groups.setdefault((row["trackerId"], row["keyMoment"]), []).append((float(raw or 0), row))
        for group in groups.values():
            best = max(x[0] for x in group)
            ties += sum(x[0] == best for x in group) > 1
        for key, (_, url) in zip(body["_crops"], normalized[6], strict=True):
            score, row = max(groups[tuple(key)], key=lambda pair: pair[0])
            if row["imageId"] != url.rsplit("/", 1)[1]:
                raise ValueError("intake_selection_mismatch")
            selected.append(row)
    def bound(key):
        v = body.get(key)
        return v if type(v) is int and 0 <= v < 2**53 else 0
    return dict(schema=1, receivedAt=when, camera=camera, event=event, start=bound("start"),
                end=bound("end"), outcome=outcome, reason=reason,
                jobId=normalized[0] if normalized else None, received=received, selected=selected, ties=ties)


def write(directory, row):
    directory.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise PermissionError("intake_directory_not_private")
        key = row["jobId"]
        if row["outcome"] == "refused":
            digest = ":".join(str(row[k]) for k in ("camera", "event", "reason"))
            key = "refused-" + hashlib.sha256(digest.encode()).hexdigest()
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key):
            raise ValueError("intake_invalid_job_id")
        # Use directory-relative operations, even if the path is replaced.
        import secrets
        tmp = ".intake-" + secrets.token_hex(16)
        tmpfd = os.open(tmp, os.O_EXCL | os.O_CREAT | os.O_WRONLY, 0o600, dir_fd=fd)
        try:
            with os.fdopen(tmpfd, "wb") as out:
                out.write(json.dumps(row, allow_nan=False, separators=(",", ":")).encode())
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, key + ".json", src_dir_fd=fd, dst_dir_fd=fd)
        finally:
            try:
                os.unlink(tmp, dir_fd=fd)
            except FileNotFoundError:
                pass
        os.fsync(fd)
        # A directory fd reused for dir-relative rename/replace can keep a
        # non-zero readdir position on some filesystems (observed on btrfs),
        # hiding the new trace file from the count below. Rewind first.
        os.lseek(fd, 0, os.SEEK_SET)
        rows = sorted((os.stat(n, dir_fd=fd, follow_symlinks=False).st_mtime, n)
                      for n in os.listdir(fd) if n.endswith(".json"))
        cutoff = time.time() - 7 * 86400
        for i, (mtime, name) in enumerate(rows):
            if mtime >= cutoff and i >= len(rows) - 2000:
                break
            os.unlink(name, dir_fd=fd)
        os.fsync(fd)
    finally:
        os.close(fd)
