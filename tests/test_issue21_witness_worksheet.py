"""Static private worksheets: every synthetic matrix slot starts unqualified.

The filled copies stay outside the repository. These tests cover the committed
blank templates and the rule checker that reads a filled private copy.
"""
import csv
import importlib.util
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ABSENCE_PATH = ROOT / "docs" / "planning" / "issue-21-private-witness-worksheet.csv"
BASELINE_PATH = ROOT / "docs" / "planning" / "issue-21-private-baseline-worksheet.csv"

ABSENCE_ADDED = (
    "row_kind", "recheck_console_get", "charged_camera",
    "witness_similarity_source", "session_epoch", "effective_threshold", "ui_count",
)
BASELINE_COLUMNS = (
    "camera", "window_ref", "query_ref", "threshold", "declared_at",
    "returned_count", "target_position", "target_similarity", "navigation_ok",
    "submitted_at", "identity_revision", "identity_fingerprint", "broadening",
    "session_epoch", "decision",
)


def _checker():
    spec = importlib.util.spec_from_file_location(
        "issue21_witness_check", ROOT / "tools" / "issue21_witness_check.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_private_template_is_blank_for_each_matrix_slot():
    with ABSENCE_PATH.open(newline="") as stream:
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
        assert set(ABSENCE_ADDED) <= r.keys()
        assert all(v == "" for k, v in r.items() if k not in {"camera", "row"})


def test_baseline_template_is_blank_for_each_camera():
    with BASELINE_PATH.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["camera"] for r in rows] == ["C1", "C2", "C3"]
    for r in rows:
        assert tuple(r.keys()) == BASELINE_COLUMNS
        assert all(v == "" for k, v in r.items() if k != "camera")


def test_blank_templates_are_not_accepted_as_filled():
    check = _checker()
    with ABSENCE_PATH.open(newline="") as stream:
        absence = list(csv.DictReader(stream))
    with BASELINE_PATH.open(newline="") as stream:
        baseline = list(csv.DictReader(stream))
    assert check.validate(absence, "absence")
    assert check.validate(baseline, "baseline")


def _absence_row(camera, row, **overrides):
    next_camera = {"C1": "C2", "C2": "C3", "C3": "C1"}.get(camera, "C2")
    if row == "T4":
        target, witness = camera, camera
    elif row == "T3":
        target, witness = next_camera, camera
    else:
        target, witness = camera, next_camera
    witness = overrides.get("charged_camera") or witness
    filled = {
        "camera": camera, "row": row, "target_camera": target, "row_kind": "class-discrimination",
        "declared_target_check": "checked", "declared_at": "t0",
        "declared_witness_ref": "w1", "declared_witness_camera": witness,
        "declared_witness_time": "t1", "declared_witness_score": "31",
        "rechecked_at": "t2", "rechecked_target_check": "checked", "rechecked_witness_ref": "w1",
        "rechecked_witness_camera": witness, "rechecked_witness_time": "t3",
        "rechecked_witness_score": "30", "recheck_console_get": "yes",
        "charged_camera": witness, "witness_similarity_source": "console", "submitted_at": "t4",
        "native_count": "0", "ui_count": "0", "ui_behavior": "no results", "broadening": "no",
        "decision": "pass", "session_epoch": "e1", "effective_threshold": "30",
    }
    filled.update(overrides)
    return filled


def test_conforming_absence_row_passes_the_checker():
    check = _checker()
    assert check.validate([_absence_row("C1", "T2")], "absence") == []


def test_broadening_cannot_be_recorded_as_a_filter_pass():
    check = _checker()
    violations = check.validate([_absence_row("C1", "T2", broadening="yes")], "absence")
    assert any("inconclusive" in v for v in violations)


def test_broadened_absence_requires_and_charges_a_submission():
    check = _checker()
    row = _absence_row("C1", "T2", decision="inconclusive", broadening="yes",
                       submitted_at="", recheck_console_get="no")
    failures = check.validate([row], "absence")
    assert any("broadening needs a submission time" in failure for failure in failures)
    row["submitted_at"] = "t4"
    assert check.validate([row], "absence") == []
    failures = check.validate([row], "absence", cap=2)
    assert any("C1: 3 charged submissions" in failure for failure in failures)
    row.update(submitted_at="", broadening="no", rechecked_witness_ref="")
    assert check.validate([row], "absence") == []


def test_preflight_allows_balanced_matrix_camera_t3_witnesses():
    rows = [_absence_row(camera, label, decision="not-run", submitted_at="")
            for camera, label in product(("C1", "C2", "C3"), ("T2", "T3", "T4"))]
    assert _checker().validate(rows, "absence", planned=True) == []


def test_local_only_witness_cannot_carry_a_pass():
    check = _checker()
    violations = check.validate(
        [_absence_row("C2", "T4", recheck_console_get="no",
                      witness_similarity_source="local-diagnostic")], "absence")
    assert any("local diagnostic" in v for v in violations)


def test_console_recheck_must_record_which_camera_is_charged():
    check = _checker()
    violations = check.validate([_absence_row("C1", "T2", charged_camera="")], "absence")
    assert any("which camera is charged" in v for v in violations)


def test_charges_over_the_cap_are_rejected():
    check = _checker()
    rows = [
        _absence_row("C2", "T2"), _absence_row("C2", "T3"),
        _absence_row("C2", "T4", charged_camera="C2"),
        _absence_row("C1", "T2", charged_camera="C2"),
        _absence_row("C3", "T2", charged_camera="C2"),
    ]
    violations = check.validate(rows, "absence", cap=7)
    assert any("C2: 8 charged submissions exceed the cap of 7" in v for v in violations)


def test_balanced_assignment_fits_a_raised_cap():
    check = _checker()
    rows = []
    for camera, next_camera, after_next in (("C1", "C2", "C3"), ("C2", "C3", "C1"),
                                            ("C3", "C1", "C2")):
        rows.append(_absence_row(camera, "T2", charged_camera=next_camera))
        rows.append(_absence_row(camera, "T3", charged_camera=after_next))
        rows.append(_absence_row(camera, "T4", charged_camera=camera))
    assert check.validate(rows, "absence", cap=8) == []
    assert check.validate(rows, "absence") == []  # ledger A is the default


def test_ledger_a_assignment_does_not_fit_the_old_seven_cap():
    check = _checker()
    rows = []
    for camera, next_camera, after_next in (("C1", "C2", "C3"), ("C2", "C3", "C1"),
                                            ("C3", "C1", "C2")):
        rows.append(_absence_row(camera, "T2", charged_camera=next_camera))
        rows.append(_absence_row(camera, "T3", charged_camera=after_next))
        rows.append(_absence_row(camera, "T4", charged_camera=camera))
    violations = check.validate(rows, "absence", cap=7)
    assert len([v for v in violations if "exceed the cap of 7" in v]) == 3


def test_checker_does_not_echo_an_unrecognized_camera_value():
    check = _checker()
    leaked = "64aa11bb22cc33dd44ee55ff"
    violations = check.validate([_absence_row(leaked, "T2")], "absence")
    assert any("unrecognized" in v for v in violations)
    assert all(leaked not in v for v in violations)


def test_duplicate_slots_and_unknown_cameras_are_rejected():
    check = _checker()
    rows = [_absence_row("C1", "T2"), _absence_row("C1", "T2")]
    assert any("duplicate slot" in v for v in check.validate(rows, "absence"))
    assert any("not a declared matrix slot" in v for v in
               check.validate([_absence_row("C4", "T2")], "absence"))


def test_absence_pass_requires_a_zero_native_count():
    check = _checker()
    violations = check.validate([_absence_row("C3", "T3", native_count="2")], "absence")
    assert any("zero native count" in v for v in violations)


def _baseline_row(camera, **overrides):
    filled = {
        "camera": camera, "window_ref": "w", "query_ref": "q", "threshold": "30",
        "declared_at": "t0", "returned_count": "3", "target_position": "2",
        "target_similarity": "42", "navigation_ok": "yes", "submitted_at": "t1",
        "identity_revision": "a" * 64, "identity_fingerprint": "b" * 64,
        "broadening": "no", "session_epoch": "e1", "decision": "pass",
    }
    filled.update(overrides)
    return filled


def test_conforming_baseline_row_passes_the_checker():
    check = _checker()
    assert check.validate([_baseline_row("C1")], "baseline") == []


def test_baseline_pass_requires_event_navigation():
    check = _checker()
    violations = check.validate([_baseline_row("C2", navigation_ok="no")], "baseline")
    assert any("open the recorded event" in v for v in violations)


def test_baseline_rejects_a_target_outside_the_returned_set():
    check = _checker()
    violations = check.validate(
        [_baseline_row("C3", returned_count="2", target_position="4")], "baseline")
    assert any("outside the first five" in v for v in violations)



def test_absence_decisions_need_threshold_and_placement():
    check = _checker()
    assert check.validate([_absence_row("C1", "T2", rechecked_witness_score="29")], "absence")
    assert check.validate([_absence_row("C1", "T2", rechecked_witness_score="inf")], "absence")
    assert check.validate([_absence_row("C1", "T2", broadening="yes", decision="fail")], "absence")
    assert check.validate([_absence_row("C1", "T4", rechecked_witness_camera="C2")], "absence")
    assert check.validate([_absence_row("C1", "T2", rechecked_witness_ref="", decision="inconclusive")],
                          "absence") == []


def test_actual_camera_receives_both_types_of_charges():
    check = _checker()
    row = _absence_row("C1", "T2", target_camera="C3")
    result = check.validate([row], "absence", cap=2)
    assert any(v.startswith("C3: 3 ") for v in result)
    assert any(v.startswith("C2: 3 ") for v in result)
    assert not any(v.startswith("C1: ") for v in result)
    row["charged_camera"] = "C1"
    assert any("actual witness camera" in v for v in check.validate([row], "absence"))


def test_baseline_privacy_threshold_and_rank():
    check = _checker()
    assert check.validate([_baseline_row("C1", returned_count="7")], "baseline") == []
    assert check.validate([_baseline_row("C1", returned_count="7", target_position="6")], "baseline")
    assert check.validate([_baseline_row("C1", target_similarity="0")], "baseline")
    assert check.validate([_baseline_row("C1", broadening="yes")], "baseline")
    leaked = "private-camera-identifier"
    result = check.validate([_baseline_row(leaked)], "baseline")
    assert result and all(leaked not in violation for violation in result)


def test_planned_unsubmitted_rows_still_charge_actual_queried_camera():
    check = _checker()
    rows = [
        _absence_row(camera, slot, target_camera="C3", charged_camera="C2",
                     decision="not-run", submitted_at="")
        for camera, slot in (("C1", "T2"), ("C1", "T3"), ("C2", "T2"))
    ]
    actual = check.validate(rows, "absence", cap=4)
    assert any("C2: 5 charged submissions" in failure for failure in actual)
    assert not any("C3: " in failure for failure in actual)
    failures = check.validate(rows, "absence", cap=4, planned=True)
    assert any("C3: 5 charged submissions" in failure for failure in failures)
    assert any("C2: 5 charged submissions" in failure for failure in failures)


def test_not_run_cannot_hide_a_submission():
    check = _checker()
    row = _absence_row("C1", "T2", decision="not-run")
    for planned in (False, True):
        failures = check.validate([row], "absence", cap=2, planned=planned)
        assert any("submitted row cannot be marked not-run" in f for f in failures)
        assert any("C1: 3 charged submissions" in f for f in failures)
        assert any("C2: 3 charged submissions" in f for f in failures)
    assert check.validate([{"camera": "C1", "row": "T2", "decision": "not-run",
                           **dict.fromkeys(check.ABSENCE_REQUIRED - {"camera", "row", "decision"}, "")}],
                          "absence") == []


def test_console_score_without_charged_recheck_cannot_pass():
    check = _checker()
    failures = check.validate(
        [_absence_row("C1", "T2", recheck_console_get="no")], "absence")
    assert any("needs a charged console recheck" in failure for failure in failures)

def test_planned_mode_rejects_an_incomplete_matrix():
    assert "preflight requires all nine declared matrix slots" in _checker().validate(
        [], "absence", planned=True)


def test_absence_result_requires_verified_effective_threshold():
    check = _checker()
    for threshold in ("", "29"):
        failures = check.validate(
            [_absence_row("C1", "T2", effective_threshold=threshold)], "absence")
        assert any("verified effective threshold 30" in failure for failure in failures)


def test_target_camera_must_match_the_row_kind():
    check = _checker()
    assert any("must query the matrix camera" in v for v in
               check.validate([_absence_row("C1", "T2", target_camera="C2")], "absence"))
    assert any("must query the matrix camera" in v for v in
               check.validate([_absence_row("C3", "T4", target_camera="C1")], "absence"))
    assert any("other than the matrix camera" in v for v in
               check.validate([_absence_row("C1", "T3", target_camera="C1")], "absence"))
    assert check.validate([_absence_row("C1", "T3")], "absence") == []


def test_definitive_outcome_requires_the_recorded_target_checks():
    check = _checker()
    for field in ("declared_target_check", "rechecked_target_check"):
        failures = check.validate([_absence_row("C1", "T2", **{field: ""})], "absence")
        assert failures, field
    # Inconclusive rows stay recordable with incomplete witness observations.
    assert check.validate(
        [_absence_row("C1", "T2", decision="inconclusive", declared_target_check="",
                      rechecked_target_check="", declared_at="", rechecked_at="")],
        "absence") == []


def test_a_t2_pass_needs_an_explicit_zero_ui_count():
    check = _checker()
    for count in ("", "1", "unknown"):
        row = _absence_row("C1", "T2", ui_count=count, ui_behavior="not empty; 10 results")
        assert any("recorded zero UI count" in v for v in check.validate([row], "absence"))
    assert check.validate([_absence_row("C1", "T2", ui_count="0", ui_behavior="")], "absence") == []


def test_a_broadened_positive_row_always_fails():
    check = _checker()
    for decision in ("inconclusive", "pass"):
        failures = check.validate(
            [_baseline_row("C1", broadening="yes", decision=decision)], "baseline")
        assert any("broadened positive row fails" in f for f in failures), decision
    # A row explicitly recorded as a failure is admissible.
    assert check.validate(
        [_baseline_row("C1", broadening="yes", decision="fail")], "baseline") == []


def test_definitive_absence_outcome_requires_both_witness_times():
    check = _checker()
    for field in ("declared_witness_time", "rechecked_witness_time"):
        for decision in ("pass", "fail"):
            assert check.validate(
                [_absence_row("C1", "T2", decision=decision, **{field: ""})], "absence")
        assert check.validate(
            [_absence_row("C1", "T2", decision="inconclusive", **{field: ""})], "absence") == []


def test_observed_navigation_failure_is_not_inconclusive():
    check = _checker()
    def validate(**fields):
        return check.validate([_baseline_row("C1", **fields)], "baseline")

    assert any("is a failure" in v for v in validate(navigation_ok="no", decision="inconclusive"))
    assert validate(navigation_ok="no", decision="fail") == []
    assert validate(navigation_ok="", decision="inconclusive") == []


def test_baseline_rejects_non_decimal_digits_without_echoing_them():
    check = _checker()
    for field in ("returned_count", "target_position"):
        violations = check.validate([_baseline_row("C1", **{field: "²"})], "baseline")
        assert any("must be integers" in v for v in violations)
        assert all("²" not in v for v in violations)
