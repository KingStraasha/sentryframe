"""Static private worksheet: every synthetic matrix slot starts unqualified."""

import csv
from itertools import product
from pathlib import Path


def test_private_template_is_blank_for_each_matrix_slot():
    path = (Path(__file__).resolve().parents[1] / "docs" / "planning"
            / "issue-21-private-witness-worksheet.csv")
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [(r["camera"], r["row"]) for r in rows] == list(
        product(("C1", "C2", "C3"), ("T2", "T3", "T4"))
    )
    for r in rows:
        for stage, moment in (("declared", "declared_at"), ("rechecked", "rechecked_at")):
            assert moment in r
            for field in ("target_check", "witness_ref", "witness_camera",
                          "witness_time", "witness_score"):
                assert f"{stage}_{field}" in r
        assert {"submitted_at", "decision", "native_count", "ui_behavior", "broadening"} <= r.keys()
        assert all(v == "" for k, v in r.items() if k not in {"camera", "row"})
