"""Read-only threshold-0 presence check for Find Anything acceptance rows.

Uses the pinned native session builder from ``aikey.index_commands._native`` and
issues a single ``presence(...)`` read at ``minSimilarity=0``. Never writes to
disk and never prints queries, camera IDs, event IDs, hosts, credentials, or
detections.

Note: ``--query`` and ``--event`` are passed on the command line (visible to
local process listings such as ``ps``), so run only on an operator-controlled
host.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys

from aikey.index_commands import _native
from aikey.index_native import _valid_query_text
from aikey.index_sources import _ID

EXIT_PRESENT = 0
EXIT_USAGE = 2
EXIT_ABSENT = 3
EXIT_UNVERIFIABLE = 4

_MAX_MS = 2**53 - 1
_MFA_METHODS = ("totp", "push", "email", "sms")
_EXIT_BY_VERDICT = {
    "present": EXIT_PRESENT,
    "absent": EXIT_ABSENT,
    "unverifiable": EXIT_UNVERIFIABLE,
}
_ALLOWED_REASONS = frozenset({
    "ok",
    "window_echo_mismatch",
    "camera_scope_mismatch",
    "event_identity_unavailable",
    "other_events_only",
})
_REQUIRED_NATIVE_ATTRS = (
    "native_host",
    "native_username_file",
    "native_password_file",
    "native_trust_file",
    "native_cert_file",
)


class UsageError(ValueError):
    """Fixed CLI usage error; never echoes query, camera, event, host, or credentials."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only threshold-0 native presence check for an acceptance window.",
    )
    parser.add_argument("--native-host", required=True)
    parser.add_argument("--native-username-file", type=Path, required=True)
    parser.add_argument("--native-password-file", type=Path, required=True)
    parser.add_argument("--native-trust-file", type=Path, required=True)
    parser.add_argument("--native-cert-file", type=Path, required=True)
    parser.add_argument(
        "--native-mfa",
        choices=_MFA_METHODS,
        help="Explicit interactive MFA; code only from hidden TTY, never argv",
    )
    parser.add_argument("--camera", required=True)
    parser.add_argument("--event", required=True, help="Expected controlled event ID")
    parser.add_argument("--start", type=int, required=True, help="Window start (epoch ms)")
    parser.add_argument("--end", type=int, required=True, help="Window end (epoch ms, half-open)")
    parser.add_argument("--query", required=True)
    return parser


def validate_args(args: argparse.Namespace) -> None:
    """Validate CLI arguments without echoing sensitive values."""
    for name in _REQUIRED_NATIVE_ATTRS:
        value = getattr(args, name, None)
        if value is None or value == "":
            raise UsageError("missing required native session option")
    if getattr(args, "native_mfa", None) not in {None, *_MFA_METHODS}:
        raise UsageError("unsupported native MFA method")
    if not isinstance(args.camera, str) or not _ID.fullmatch(args.camera):
        raise UsageError("invalid camera identifier")
    if not isinstance(args.event, str) or not _ID.fullmatch(args.event):
        raise UsageError("invalid event identifier")
    if not _valid_query_text(args.query):
        raise UsageError("invalid query")
    if (
        type(args.start) is not int
        or type(args.end) is not int
        or not 0 <= args.start <= args.end <= _MAX_MS
    ):
        raise UsageError("invalid time window")


def _sha256_prefix(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:12]


def evaluate_presence(
    *,
    camera: str,
    event: str,
    start_ms: int,
    end_ms: int,
    query: str,
    outcome: dict[str, object] | None,
) -> tuple[dict[str, object], int]:
    """Map a presence outcome (or None on error) to a redacted payload and exit code."""
    verdict = "unverifiable"
    reason = "request_failed"
    matched: int | None = None
    returned: int | None = None
    exit_code = EXIT_UNVERIFIABLE
    if isinstance(outcome, dict):
        raw_verdict = outcome.get("verdict")
        raw_reason = outcome.get("reason")
        raw_matched = outcome.get("matched")
        raw_returned = outcome.get("returned")
        if (
            isinstance(raw_verdict, str)
            and raw_verdict in _EXIT_BY_VERDICT
            and isinstance(raw_reason, str)
            and raw_reason in _ALLOWED_REASONS
            and type(raw_matched) is int
            and type(raw_returned) is int
            and 0 <= raw_matched <= raw_returned
        ):
            verdict = raw_verdict
            reason = raw_reason
            matched = raw_matched
            returned = raw_returned
            exit_code = _EXIT_BY_VERDICT[raw_verdict]
    payload: dict[str, object] = {
        "camera_sha256": _sha256_prefix(camera),
        "event_sha256": _sha256_prefix(event),
        "window": {"start": start_ms, "end": end_ms},
        "query_sha256": _sha256_prefix(query),
        "verdict": verdict,
        "reason": reason,
        "matched": matched,
        "returned": returned,
    }
    return payload, exit_code


async def _query_presence(args: argparse.Namespace) -> dict[str, object]:
    session = _native(args)
    async with session:
        return await session.presence(
            args.query,
            camera_id=args.camera,
            start_ms=args.start,
            end_ms=args.end,
            event_id=args.event,
        )


def run_check(
    args: argparse.Namespace,
    *,
    fetch_presence=None,
) -> tuple[dict[str, object], int]:
    """Validate arguments, execute one presence check, and return (payload, exit_code)."""
    validate_args(args)
    runner = _query_presence if fetch_presence is None else fetch_presence
    try:
        outcome = asyncio.run(runner(args))
    except Exception:
        outcome = None
    return evaluate_presence(
        camera=args.camera,
        event=args.event,
        start_ms=args.start,
        end_ms=args.end,
        query=args.query,
        outcome=outcome,
    )


def main(argv: list[str] | None = None, *, fetch_presence=None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        payload, exit_code = run_check(args, fetch_presence=fetch_presence)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    except UsageError as exc:
        print(f"usage error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(json.dumps(payload, allow_nan=False, separators=(",", ":")))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
