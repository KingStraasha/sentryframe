"""Release-side generator: print a fresh-install Compose project, never run it."""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]


MANAGEMENT = """
  management:
    extends:
      service: emulator
    profiles: ["management"]
    entrypoint: ["local-aikey-control"]
    command: ["run", "--state-dir", "/admin", "--aikey-config", "/state/key/config.json",
              "--aikey-state-dir", "/state/key/state", "--bind", "127.0.0.1", "--port", "8765"]
    volumes:
      - type: bind
        source: ./first-run-admin
        target: /admin
        bind:
          create_host_path: false
"""


def render(image, template, *, management=False):
    if not re.fullmatch(r"ghcr\.io/olli0103/[a-z0-9][a-z0-9._-]*@sha256:[0-9a-f]{64}", image):
        raise ValueError("use the immutable Key index from the verified release")
    source = "    build: .\n    image: local-aikey-first-run:0.1.0\n"
    if template.count(source) != 1:
        raise ValueError("source-build template changed: review the generated project")
    mount = "      - ./first-run-state:/state\n"
    if template.count(mount) != 1:
        raise ValueError("state mount changed: review the generated project")
    project = template.replace(source, f'    image: "{image}"\n').replace(
        mount, "      - type: bind\n        source: ./first-run-state\n"
        "        target: /state\n        bind:\n          create_host_path: false\n"
    )

    return project + MANAGEMENT if management else project


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("verified_key_index")
    parser.add_argument("--management", action="store_true", help="include optional Linux host-loopback admin service")
    args = parser.parse_args()
    try:
        project = render(args.verified_key_index, (ROOT / "compose.first-run.yaml").read_text(),
                         management=args.management)
    except ValueError as exc:
        parser.error(str(exc))
    print(project, end="")
