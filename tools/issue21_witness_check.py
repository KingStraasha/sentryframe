"""Check a filled Issue #21 witness worksheet against the contract's rules.

The filled worksheet stays outside the repository: this tool takes its path as an
argument and never writes, uploads or copies it. Output names only the row slot
and the broken rule -- it never echoes witness references, event/object ids,
queries, timestamps or decisions taken from the file, and an unrecognised camera
or row value is reported by position only, never by its contents.

A pass here means "this private record does not contradict the contract". It is
not acceptance evidence and does not by itself tick any issue checkbox.
"""
from __future__ import annotations

import argparse
import csv
import math
from collections import Counter
from pathlib import Path

CAMERAS = ("C1", "C2", "C3")
ABSENCE_ROWS = ("T2", "T3", "T4")
DECISIONS = frozenset({"pass", "fail", "inconclusive", "not-run"})
ROW_KINDS = frozenset({"class-discrimination", "scope-isolation"})
BROADENED = frozenset({"yes", "true", "1"})
DEFAULT_CAP = 8  # ledger A, adopted 2026-12-05: console rechecks, cap raised from 7
DEFAULT_RESTART_READBACKS = 1
DEFAULT_BASELINE_ROWS = 1

ABSENCE_REQUIRED = frozenset({
    "camera", "row", "target_camera", "row_kind", "declared_target_check", "declared_at",
    "declared_witness_ref", "declared_witness_camera", "declared_witness_time",
    "declared_witness_score", "rechecked_target_check", "rechecked_at",
    "rechecked_witness_ref", "rechecked_witness_camera", "rechecked_witness_time",
    "rechecked_witness_score", "recheck_console_get", "charged_camera",
    "witness_similarity_source", "submitted_at", "native_count", "ui_behavior",
    "broadening", "effective_threshold", "decision", "ui_count",
})

BASELINE_REQUIRED = frozenset({
    "camera", "window_ref", "query_ref", "threshold", "declared_at",
    "returned_count", "target_position", "target_similarity", "navigation_ok",
    "submitted_at", "identity_revision", "identity_fingerprint", "broadening",
    "decision",
})


def _blank(row: dict[str, str], *fields: str) -> list[str]:
    return [f for f in fields if not (row.get(f) or "").strip()]


def _slot(index: int, row: dict[str, str]) -> str:
    """Label a row without echoing anything the operator typed.

    Only whitelisted camera and row identifiers are printed. Anything else is
    reported by position, so a real camera id pasted into the sheet cannot leak
    into the terminal, a log or a pasted transcript.
    """
    camera = (row.get("camera") or "").strip()
    label = (row.get("row") or "").strip()
    if camera in CAMERAS and label in ABSENCE_ROWS:
        return f"{camera} {label}"
    if camera in CAMERAS:
        return f"{camera} row {index + 1} (unrecognized row label)"
    return f"row {index + 1} (unrecognized slot)"


def _at_threshold(value: str | None) -> bool:
    try:
        score = float(value or "")
    except ValueError:
        return False
    return math.isfinite(score) and score >= 30


def validate_absence_rows(rows: list[dict[str, str]], cap: int = DEFAULT_CAP,
                          restart_readbacks: int = DEFAULT_RESTART_READBACKS,
                          baseline_rows: int = DEFAULT_BASELINE_ROWS,
                          *, planned: bool = False) -> list[str]:
    """Return human-readable violations; an empty list means the record is admissible."""
    violations: list[str] = []
    seen: set[tuple[str, str]] = set()
    charges: Counter[str] = Counter()
    for index, row in enumerate(rows):
        slot = _slot(index, row)
        missing = ABSENCE_REQUIRED - row.keys()
        if missing:
            violations.append(f"{slot}: template is missing columns {sorted(missing)}")
            continue
        key = ((row.get("camera") or "").strip(), (row.get("row") or "").strip())
        if key in seen:
            violations.append(f"{slot}: duplicate slot")
            continue
        seen.add(key)
        if key[0] not in CAMERAS or key[1] not in ABSENCE_ROWS:
            violations.append(f"{slot}: not a declared matrix slot")
            continue

        decision = (row.get("decision") or "").strip()
        if decision not in DECISIONS:
            violations.append(f"{slot}: decision must be one of {sorted(DECISIONS)}")
            continue
        submitted = not _blank(row, "submitted_at")
        broadened = (row.get("broadening") or "").strip().lower() in BROADENED
        if broadened and not submitted:
            violations.append(f"{slot}: observed threshold broadening needs a submission time")
        recheck_is_console = (row.get("recheck_console_get") or "").strip() == "yes"
        if decision == "not-run" and submitted:
            violations.append(f"{slot}: a submitted row cannot be marked not-run")
        if decision == "not-run" and not (planned or submitted or recheck_is_console):
            continue

        target = (row.get("target_camera") or "").strip()
        witness = (row.get("declared_witness_camera") or "").strip()
        rechecked = (row.get("rechecked_witness_camera") or "").strip()
        if target not in CAMERAS:
            violations.append(f"{slot}: submission needs a declared target camera")
        else:
            if key[1] == "T3" and target == key[0]:
                violations.append(f"{slot}: a T3 row must query a camera other than the matrix camera")
            if key[1] != "T3" and target != key[0]:
                violations.append(f"{slot}: a {key[1]} row must query the matrix camera")
            if planned or submitted:
                charges[target] += 1
        if recheck_is_console:
            charged = (row.get("charged_camera") or "").strip()
            if charged not in CAMERAS:
                violations.append(
                    f"{slot}: a console witness recheck must record which camera is charged")
            else:
                charges[charged] += 1
                if charged != witness or (rechecked and charged != rechecked):
                    violations.append(f"{slot}: charge the actual witness camera")

        if planned and not recheck_is_console:
            violations.append(f"{slot}: ledger A requires a planned console witness recheck")
        if decision == "not-run":
            if planned and (witness not in CAMERAS or (witness == target) != (key[1] == "T4")):
                violations.append(f"{slot}: planned witness placement does not test the stated filter")
            continue

        if decision != "inconclusive" and _blank(
                row, "declared_at", "declared_witness_ref", "declared_witness_camera",
                "declared_target_check", "declared_witness_time"):
            violations.append(f"{slot}: predeclared witness is incomplete")
        if decision != "inconclusive" and _blank(
                row, "rechecked_at", "rechecked_witness_ref", "rechecked_witness_camera",
                "rechecked_target_check", "rechecked_witness_time"):
            violations.append(f"{slot}: witness was not rechecked at submission")
        if (row.get("recheck_console_get") or "").strip() not in {"yes", "no"}:
            violations.append(
                f"{slot}: record whether the pre-submission recheck was a console request")
        if (row.get("witness_similarity_source") or "").strip() not in {"console", "local-diagnostic"}:
            violations.append(f"{slot}: witness similarity source must be recorded")
        if (row.get("row_kind") or "").strip() not in ROW_KINDS:
            violations.append(f"{slot}: row_kind must be class-discrimination or scope-isolation")
        if key[1] == "T3" and (row.get("row_kind") or "").strip() == "scope-isolation":
            if not (row.get("ui_behavior") or "").strip():
                violations.append(f"{slot}: scope-isolation row must state the boundaries it covers")

        if broadened and decision != "inconclusive":
            violations.append(f"{slot}: a threshold broadening is inconclusive")
        if decision in {"pass", "fail"}:
            if not recheck_is_console or (row.get("witness_similarity_source") or "").strip() != "console":
                violations.append(f"{slot}: a definitive outcome needs a charged console recheck")
            if (row.get("effective_threshold") or "").strip() != "30":
                violations.append(f"{slot}: a definitive outcome needs verified effective threshold 30")
            if not all(_at_threshold(row.get(field)) for field in
                       ("declared_witness_score", "rechecked_witness_score")):
                violations.append(f"{slot}: both witness scores must meet threshold 30")
            same_camera = key[1] == "T4"
            if (witness not in CAMERAS or rechecked != witness
                    or (witness == target) != same_camera):
                violations.append(f"{slot}: witness placement does not test the stated filter")
            if row.get("declared_witness_ref") != row.get("rechecked_witness_ref"):
                violations.append(f"{slot}: the recheck must identify the same witness")
            if _blank(row, "submitted_at") or (row.get("broadening") or "").strip().lower() not in {"no", "none"}:
                violations.append(f"{slot}: a decision needs an unbroadened submission")
        if decision == "pass":
            if _blank(row, "submitted_at"):
                violations.append(f"{slot}: pass without a submission time")
            if (row.get("native_count") or "").strip() != "0":
                violations.append(f"{slot}: an absence row passes only with a zero native count")
            if key[1] == "T2" and (row.get("ui_count") or "").strip() != "0":
                violations.append(
                    f"{slot}: a T2 pass needs a recorded zero UI count, not only a zero native count")
            if (row.get("broadening") or "").strip().lower() not in {"no", "none"}:
                violations.append(f"{slot}: pass requires broadening recorded as no")
            if (row.get("witness_similarity_source") or "").strip() == "local-diagnostic":
                violations.append(
                    f"{slot}: a local diagnostic reading cannot carry a passing absence row")

    if planned and seen != {(camera, label) for camera in CAMERAS for label in ABSENCE_ROWS}:
        violations.append("preflight requires all nine declared matrix slots")
    for camera in CAMERAS:
        total = charges[camera] + baseline_rows + restart_readbacks
        if total > cap:
            violations.append(
                f"{camera}: {total} charged submissions exceed the cap of {cap} "
                f"({charges[camera]} absence-row/recheck charges, {baseline_rows} positive "
                f"baseline, {restart_readbacks} restart readback)")
    return violations


def validate_baseline_rows(rows: list[dict[str, str]]) -> list[str]:
    """Return violations for the positive-baseline rows (R0, one per camera)."""
    violations: list[str] = []
    seen: set[str] = set()
    for index, row in enumerate(rows):
        camera = (row.get("camera") or "").strip()
        slot = f"{camera} R0" if camera in CAMERAS else f"baseline row {index + 1}"
        missing = BASELINE_REQUIRED - row.keys()
        if missing:
            violations.append(f"{slot}: template is missing columns {sorted(missing)}")
            continue
        camera = (row.get("camera") or "").strip()
        if camera not in CAMERAS:
            violations.append(f"{slot}: not a declared matrix camera")
            continue
        if camera in seen:
            violations.append(f"{slot}: duplicate camera")
            continue
        seen.add(camera)

        decision = (row.get("decision") or "").strip()
        if decision not in DECISIONS:
            violations.append(f"{slot}: decision must be one of {sorted(DECISIONS)}")
            continue
        if (row.get("broadening") or "").strip().lower() in BROADENED and decision != "fail":
            violations.append(f"{slot}: a broadened positive row fails and stops the camera")
            continue
        if ((row.get("navigation_ok") or "").strip() == "no" and decision != "fail"):
            violations.append(f"{slot}: a text hit that does not open the recorded event is a failure")
            continue
        if decision != "pass":
            continue

        if _blank(row, "submitted_at", "window_ref", "query_ref", "identity_revision",
                  "identity_fingerprint"):
            violations.append(f"{slot}: pass is missing identity, scope or submission time")
        if (row.get("threshold") or "").strip() != "30":
            violations.append(f"{slot}: the frozen text threshold is 30")
        if (row.get("broadening") or "").strip().lower() not in {"no", "none"}:
            violations.append(f"{slot}: a pass must not broaden the search")
        if not _at_threshold(row.get("target_similarity")):
            violations.append(f"{slot}: the target similarity must meet threshold 30")
        if (row.get("navigation_ok") or "").strip() != "yes":
            violations.append(f"{slot}: a text hit that does not open the recorded event is a failure")
        count = (row.get("returned_count") or "").strip()
        position = (row.get("target_position") or "").strip()
        try:
            if not count.isdecimal() or not position.isdecimal():
                raise ValueError
            returned_count, target_position = int(count), int(position)
        except ValueError:
            violations.append(f"{slot}: returned_count and target_position must be integers")
        else:
            if not 1 <= target_position <= min(5, returned_count):
                violations.append(f"{slot}: target position is outside the first five of the returned set")
    return violations


def validate(rows: list[dict[str, str]], kind: str, cap: int = DEFAULT_CAP,
             restart_readbacks: int = DEFAULT_RESTART_READBACKS,
             baseline_rows: int = DEFAULT_BASELINE_ROWS,
             *, planned: bool = False) -> list[str]:
    if kind == "absence":
        return validate_absence_rows(rows, cap=cap, restart_readbacks=restart_readbacks,
                                     baseline_rows=baseline_rows, planned=planned)
    if kind == "baseline":
        return validate_baseline_rows(rows)
    raise ValueError(f"unknown worksheet kind: {kind}")


def load(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a filled Issue #21 worksheet.")
    parser.add_argument("worksheet", type=Path)
    parser.add_argument("--kind", choices=("absence", "baseline"), default="absence")
    parser.add_argument("--cap", type=int, default=DEFAULT_CAP,
                        help="per-camera submission cap to enforce (contract default 8)")
    parser.add_argument("--restart-readbacks", type=int, default=DEFAULT_RESTART_READBACKS,
                        help="post-restart positive readbacks planned per camera (1 in the contract)")
    parser.add_argument("--baseline-rows", type=int, default=DEFAULT_BASELINE_ROWS,
                        help="positive baseline rows planned per camera (R0, 1 in the contract)")
    parser.add_argument("--planned", action="store_true",
                        help="count planned absence submissions even without timestamps")
    args = parser.parse_args(argv)
    if args.planned and args.kind != "absence":
        parser.error("--planned requires --kind absence")
    violations = validate(load(args.worksheet), args.kind, cap=args.cap,
                          restart_readbacks=args.restart_readbacks,
                          baseline_rows=args.baseline_rows, planned=args.planned)
    for violation in violations:
        print(violation)
    print(f"{len(violations)} violation(s)")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
