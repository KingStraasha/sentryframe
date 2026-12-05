"""Check a filled Issue #21 witness worksheet against the contract's rules.

The filled worksheet stays outside the repository: this tool takes its path as an
argument and never writes, uploads or copies it. Output names only the row slot
and the broken rule -- it never echoes witness references, event/object ids,
queries, timestamps or decisions taken from the file.

A pass here means "this private record does not contradict the contract". It is
not acceptance evidence and does not by itself tick any issue checkbox.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

CAMERAS = ("C1", "C2", "C3")
ABSENCE_ROWS = ("T2", "T3", "T4")
DECISIONS = frozenset({"pass", "fail", "inconclusive", "not-run"})
ROW_KINDS = frozenset({"class-discrimination", "scope-isolation"})
BROADENED = frozenset({"yes", "true", "1"})

ABSENCE_REQUIRED = frozenset({
    "camera", "row", "row_kind", "declared_target_check", "declared_at",
    "declared_witness_ref", "declared_witness_camera", "declared_witness_time",
    "declared_witness_score", "rechecked_target_check", "rechecked_at",
    "rechecked_witness_ref", "rechecked_witness_camera", "rechecked_witness_time",
    "rechecked_witness_score", "recheck_console_get", "witness_similarity_source",
    "submitted_at", "native_count", "ui_behavior", "broadening", "decision",
})

BASELINE_REQUIRED = frozenset({
    "camera", "window_ref", "query_ref", "threshold", "declared_at",
    "returned_count", "target_position", "target_similarity", "navigation_ok",
    "submitted_at", "identity_revision", "identity_fingerprint", "broadening",
    "decision",
})


def _blank(row: dict[str, str], *fields: str) -> list[str]:
    return [f for f in fields if not (row.get(f) or "").strip()]


def validate_absence_rows(rows: list[dict[str, str]]) -> list[str]:
    """Return human-readable violations; an empty list means the record is admissible."""
    violations: list[str] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        slot = f"{row.get('camera', '?')} {row.get('row', '?')}"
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
        if decision == "not-run":
            continue

        if _blank(row, "declared_at", "declared_witness_ref", "declared_witness_camera"):
            violations.append(f"{slot}: predeclared witness is incomplete")
        if _blank(row, "rechecked_at", "rechecked_witness_ref", "rechecked_witness_camera"):
            violations.append(f"{slot}: witness was not rechecked at submission")
        if (row.get("recheck_console_get") or "").strip() not in {"yes"}:
            violations.append(
                f"{slot}: the pre-submission recheck must be a console request at the frozen threshold")
        if (row.get("witness_similarity_source") or "").strip() not in {"console", "local-diagnostic"}:
            violations.append(f"{slot}: witness similarity source must be recorded")
        if (row.get("row_kind") or "").strip() not in ROW_KINDS:
            violations.append(f"{slot}: row_kind must be class-discrimination or scope-isolation")
        if key[1] == "T3" and (row.get("row_kind") or "").strip() == "scope-isolation":
            if not (row.get("ui_behavior") or "").strip():
                violations.append(f"{slot}: scope-isolation row must state the boundaries it covers")

        broadened = (row.get("broadening") or "").strip().lower() in BROADENED
        if decision == "pass":
            if broadened:
                violations.append(
                    f"{slot}: a threshold broadening is inconclusive, never a filter pass")
            if _blank(row, "submitted_at"):
                violations.append(f"{slot}: pass without a submission time")
            if (row.get("native_count") or "").strip() != "0":
                violations.append(f"{slot}: an absence row passes only with a zero native count")
            if (row.get("broadening") or "").strip().lower() not in {"no", "none"}:
                violations.append(f"{slot}: pass requires broadening recorded as no")
            if (row.get("witness_similarity_source") or "").strip() == "local-diagnostic":
                violations.append(
                    f"{slot}: a local diagnostic reading cannot carry a passing absence row")
    return violations


def validate_baseline_rows(rows: list[dict[str, str]]) -> list[str]:
    """Return violations for the positive-baseline rows (R0, one per camera)."""
    violations: list[str] = []
    seen: set[str] = set()
    for row in rows:
        slot = f"{row.get('camera', '?')} R0"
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
        if decision != "pass":
            continue

        if _blank(row, "submitted_at", "window_ref", "query_ref", "identity_revision",
                  "identity_fingerprint"):
            violations.append(f"{slot}: pass is missing identity, scope or submission time")
        if (row.get("threshold") or "").strip() != "30":
            violations.append(f"{slot}: the frozen text threshold is 30")
        if (row.get("navigation_ok") or "").strip() != "yes":
            violations.append(f"{slot}: a text hit that does not open the recorded event is a failure")
        count = (row.get("returned_count") or "").strip()
        position = (row.get("target_position") or "").strip()
        if not count.isdigit() or not position.isdigit():
            violations.append(f"{slot}: returned_count and target_position must be integers")
        else:
            if int(count) > 5:
                violations.append(f"{slot}: more than five returned detections -- top five undefined")
            if not 1 <= int(position) <= int(count):
                violations.append(f"{slot}: target position is outside the returned set")
    return violations


def validate(rows: list[dict[str, str]], kind: str) -> list[str]:
    if kind == "absence":
        return validate_absence_rows(rows)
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
    args = parser.parse_args(argv)
    violations = validate(load(args.worksheet), args.kind)
    for violation in violations:
        print(violation)
    print(f"{len(violations)} violation(s)")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
