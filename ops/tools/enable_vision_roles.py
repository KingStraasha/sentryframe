"""Enable the local vision server roles in the Key config, with a backup.

Adds find_anything.tag_server (RAM++ tags) and pins embeddings.revision to the
exact artifact digest the server reports, so a later encoder swap cannot be
silently absorbed. Prints only the changed keys.
"""
import json
import shutil
import time
from pathlib import Path

CONFIG = Path("/srv/aikey/deploy/state/key5/config.json")
REVISION = "<E5_REVISION_DIGEST>"
TAG_SERVER = "http://127.0.0.1:8081"


def main():
    config = json.loads(CONFIG.read_text())
    backup = CONFIG.with_suffix(f".json.bak-{time.strftime('%Y%m%dT%H%M%S')}")
    shutil.copy2(CONFIG, backup)
    before = {
        "find_anything.tag_server": config.get("find_anything", {}).get("tag_server"),
        "embeddings.revision": config.get("embeddings", {}).get("revision"),
        "embeddings.base_url": config.get("embeddings", {}).get("base_url"),
        "embeddings.model": config.get("embeddings", {}).get("model"),
        "search.profile": config.get("search", {}).get("profile"),
    }

    config.setdefault("find_anything", {})["tag_server"] = TAG_SERVER
    config.setdefault("embeddings", {})["revision"] = REVISION

    CONFIG.write_text(json.dumps(config, indent=2) + "\n")
    after = {
        "find_anything.tag_server": config["find_anything"]["tag_server"],
        "embeddings.revision": config["embeddings"]["revision"],
        "embeddings.base_url": config.get("embeddings", {}).get("base_url"),
        "embeddings.model": config.get("embeddings", {}).get("model"),
        "search.profile": config.get("search", {}).get("profile"),
    }
    print("backup:", backup.name)
    for key in after:
        if before[key] != after[key]:
            print(f"  {key}: {before[key]!r} -> {after[key]!r}")
        else:
            print(f"  {key}: unchanged ({after[key]!r})")


if __name__ == "__main__":
    main()
