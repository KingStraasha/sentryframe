"""Poll CT112 until the first real detection exercises RAM++ tagging.

Reads one line of JSON per poll from hz_one.py on the appliance. Prints a
heartbeat every poll and TAGGED as soon as ram_tagging.requests > 0.
"""
import json
import subprocess
import sys
import time

POLL_SECONDS = 120
MAX_POLLS = 150                              # ~5 h
CMD = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "root@192.168.5.4",
       "pct exec 112 -- python3 /tmp/hz_one.py"]


def read_once():
    out = subprocess.run(CMD, capture_output=True, text=True, timeout=60)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError((out.stderr or "no output").strip().splitlines()[-1][:120])
    return json.loads(out.stdout.strip().splitlines()[-1])


def main():
    for poll in range(1, MAX_POLLS + 1):
        try:
            d = read_once()
        except Exception as exc:                       # noqa: BLE001 - keep watching
            print(f"poll {poll}: unreadable ({exc})", flush=True)
            time.sleep(POLL_SECONDS)
            continue
        tags = d.get("ram_tagging") or {}
        requests = tags.get("requests", 0)
        print(f"poll {poll}: adopted={d.get('adopted')} connected={d.get('connected')} "
              f"search={d.get('search_connected')} tag_requests={requests} "
              f"tags={tags.get('tags', 0)} failed={tags.get('failed', 0)} "
              f"captions={d.get('captions_admitted')}", flush=True)
        if requests:
            print(f"TAGGED requests={requests} tags={tags.get('tags')} failed={tags.get('failed')}",
                  flush=True)
            return 0
        time.sleep(POLL_SECONDS)
    print("NO_EVENT within the watch window", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
