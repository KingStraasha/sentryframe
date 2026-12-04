"""Stage only pinned upstream bytes in the flat directory layout consumed by CI.

Requires a trusted, quiescent local cache and a private output parent. Never uploads.
"""
import argparse
import json
from pathlib import Path
import shutil
import stat

import release_sources as delivery


def stage(cache, pin, dest):
    if cache.is_symlink() or cache.resolve() in (dest.resolve(), *dest.resolve().parents):
        raise ValueError("use a separate private destination")
    names = delivery.archive_paths(cache, pin)
    if any("\\" in n or any(s.startswith(".") for s in n.split("/")) for n in names):
        raise ValueError("nonportable source name")
    dest.mkdir(mode=0o700)  # Exclusive; never reuse an old output directory.
    try:
        for name in names:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with (cache / name).open("rb") as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        verify(dest, pin)
    except BaseException:
        shutil.rmtree(dest)
        raise
    return len(names) - 1


def verify(root, pin):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("invalid root")
    names = set(delivery.archive_paths(root, pin))
    seen = set()
    for path in root.rglob("*"):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("unexpected link or special file")
        seen.add(path.relative_to(root).as_posix())
    if names != seen:
        raise ValueError("unexpected file set")
    return len(names) - 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--stage-to", type=Path, help="exclusive output; omit to verify only")
    args = parser.parse_args()
    count = (stage(args.root, args.manifest_sha256, args.stage_to) if args.stage_to
             else verify(args.root, args.manifest_sha256))
    print(json.dumps({"originals_verified": count, "manifest_sha256": args.manifest_sha256}))
