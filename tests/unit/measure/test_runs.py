import json

import pytest

from helpers import det_samples, make_card
from legacy_names import other_name
from mlverify.core.errors import IntegrityError, PlanMismatchError, ValidationFailed
from mlverify.core.legacy import FUSE_FRAMEWORKS
from mlverify.data.dataset import Dataset
from mlverify.measure.predictions import write_predictions
from mlverify.measure.runs import (
    FUSE_FRAMEWORK,
    append_history,
    assert_run_matches,
    load_run,
    prediction_path,
    replacements,
    run_dir,
    save_run,
    verify_prediction,
)
from mlverify.measure.schema import Prediction, PredictionFile, RunCard, RunSource


def _card(**kw):
    base = dict(
        run_id="r1",
        dataset="ds",
        samples_hash="h",
        plan_id="p",
        trained_on=["train"],
        source=RunSource(framework="t"),
        created_at="2026-09-04T00:00:00.000Z",
    )
    return RunCard(**{**base, **kw})


def test_save_load_and_verify(roots):
    card = _card()
    save_run(roots.data, card)
    assert run_dir(roots.data, "r1") == roots.data / "runs" / "r1"
    assert load_run(roots.data, "r1") == card
    with pytest.raises(ValidationFailed, match="^not_found: run not found"):
        load_run(roots.data, "nope")
    path = prediction_path(roots.data, "r1", "valA")
    sha = write_predictions(path, [Prediction(sample_id="a", boxes=[])])
    card = card.model_copy(
        update={
            "predictions": {
                "valA": PredictionFile(
                    path="predictions/valA.jsonl",
                    sha256=sha,
                    samples=1,
                    empty=0,
                    format_in="jsonl",
                    ingested_at="2026-09-04T00:00:00.000Z",
                )
            }
        }
    )
    save_run(roots.data, card)
    assert verify_prediction(roots.data, card, "valA") == path
    with pytest.raises(ValidationFailed, match="no predictions for subset"):
        verify_prediction(roots.data, card, "valB")
    path.write_text('{"sample_id": "a", "boxes": []}\n\n', encoding="utf-8", newline="\n")
    with pytest.raises(IntegrityError):
        verify_prediction(roots.data, card, "valA")
    # The clock wins over a caller-supplied ts: this log's timestamps prove ordering.
    append_history(
        roots.data,
        "r1",
        {"event": "replace", "subset": "valA", "old_sha": sha, "ts": "1999-01-01T00:00:00.000Z"},
    )
    lines = (roots.data / "runs" / "r1" / "history.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["event"] == "replace" and row["old_sha"] == sha
    assert row["ts"].endswith("Z") and row["ts"] != "1999-01-01T00:00:00.000Z"


def test_replacements_lists_only_subset_replacements(tmp_path):
    append_history(tmp_path, "r1", {"event": "replace", "subset": "valA", "old_sha256": "a"})
    append_history(tmp_path, "r1", {"event": "replace", "field": "weights_hash", "old_sha256": "b"})
    got = replacements(tmp_path, "r1")
    assert [(s, old) for s, _, old in got] == [("valA", "a")] and got[0][1]
    assert replacements(tmp_path, "absent") == []


def test_replacements_refuses_a_subset_replace_without_old_sha(tmp_path):
    append_history(tmp_path, "r1", {"event": "replace", "subset": "valA"})
    with pytest.raises(ValidationFailed, match="bad ledger row") as seen:
        replacements(tmp_path, "r1")
    assert seen.value.location == "history.jsonl:1"


def test_replacements_refuses_a_row_that_is_not_json(tmp_path):
    append_history(tmp_path, "r1", {"event": "replace", "subset": "valA", "old_sha256": "a"})
    path = run_dir(tmp_path, "r1") / "history.jsonl"
    path.write_bytes(path.read_bytes() + b"not json\n")
    with pytest.raises(ValidationFailed, match="bad ledger row") as seen:
        replacements(tmp_path, "r1")
    assert seen.value.location == "history.jsonl:2"


def test_replacements_refuses_an_event_this_mlverify_does_not_know(tmp_path):
    append_history(tmp_path, "r1", {"event": "replace", "subset": "valA", "old_sha256": "a"})
    append_history(tmp_path, "r1", {"event": "future_event", "subset": "valA"})
    with pytest.raises(
        ValidationFailed, match="^newer_format: history row has event 'future_event' that"
    ) as seen:
        replacements(tmp_path, "r1")
    assert seen.value.location == "history.jsonl:2"


def test_replacements_refuses_a_row_without_an_event(tmp_path):
    append_history(tmp_path, "r1", {"subset": "valA", "old_sha256": "a"})
    with pytest.raises(ValidationFailed, match="^bad ledger row: no event") as seen:
        replacements(tmp_path, "r1")
    assert seen.value.location == "history.jsonl:1"


def test_replacements_refuses_a_history_file_that_is_not_utf8(tmp_path):
    path = run_dir(tmp_path, "r1") / "history.jsonl"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\n")
    with pytest.raises(ValidationFailed, match="bad ledger row") as seen:
        replacements(tmp_path, "r1")
    assert seen.value.location == "history.jsonl:1"


def test_assert_run_matches_dataset_name_and_hash(roots):
    """Task 5 ruling 4: the run-vs-dataset check lives here once so Task 9 can reuse it."""
    ds = Dataset.from_parts(make_card("det", name="tiny"), det_samples(5, seed=0))
    card = _card(run_id="r1", dataset="tiny", samples_hash=ds.card.samples_hash)
    assert_run_matches(card, ds.card)  # no error: name and hash both agree

    wrong_name = _card(run_id="r1", dataset="other", samples_hash=ds.card.samples_hash)
    with pytest.raises(PlanMismatchError, match="dataset"):
        assert_run_matches(wrong_name, ds.card)

    wrong_hash = _card(run_id="r1", dataset="tiny", samples_hash="stale-hash")
    with pytest.raises(PlanMismatchError, match="samples_hash"):
        assert_run_matches(wrong_hash, ds.card)


@pytest.mark.parametrize(
    ("framework", "expected"),
    [
        (FUSE_FRAMEWORK, True),  # what ``fuse build`` writes now
        (other_name(FUSE_FRAMEWORKS, FUSE_FRAMEWORK), True),  # the other spelling of it
        ("fake", False),
        (f"{FUSE_FRAMEWORK}x", False),
    ],
)
def test_is_fused_takes_both_names(framework, expected):
    from mlverify.measure.runs import is_fused

    assert is_fused(_card(source=RunSource(framework=framework))) is expected


def test_no_reader_compares_the_fuse_framework_directly():
    import ast
    from pathlib import Path

    import mlverify

    offenders = []
    for path in Path(mlverify.__file__).parent.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Compare):
                continue
            if not all(isinstance(op, (ast.Eq, ast.NotEq)) for op in node.ops):
                continue
            sides = [node.left, *node.comparators]
            if any(
                isinstance(s, ast.Name) and s.id in {"FUSE_FRAMEWORK", "FRAMEWORK"} for s in sides
            ):
                offenders.append(f"{path.name}:{node.lineno}")
    assert offenders == []
