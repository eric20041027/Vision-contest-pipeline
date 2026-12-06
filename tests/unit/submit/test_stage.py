import json

import pytest
from typer.testing import CliRunner

from mlverify.cli import app
from mlverify.core.config import dump_yaml_model
from mlverify.core.errors import IntegrityError, PlanMismatchError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.data.access.access import DatasetAccess
from mlverify.data.access.receipt import read_receipt
from mlverify.measure.provenance import attach_receipts
from mlverify.measure.runs import load_run, save_run
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.profile import init_profile, load_profile
from mlverify.submit.schema import LedgerRow, PlatformProfile, Quota
from mlverify.submit.stage import StageSpec, load_staged, stage, verify
from submit_fixtures import (
    EVAL,
    STAMP,
    TEST,
    ingest_run,
    log_claim,
    random_scores,
    seed_eval_runs,
    seed_judgements,
    seed_test_runs,
)

cli_runner = CliRunner()


def _profile(**over) -> PlatformProfile:
    base = dict(
        dataset=TEST,
        eval_dataset=EVAL,
        plan_id="fixed-v1",
        sealed_subset="holdout",
        platform="manual",
        board_rule="last",
        metric="accuracy",
        writer="scores_csv",
        writer_opts={"id_field": "view_stem"},
        quota=Quota(per_day=3, day_tz="Asia/Taipei"),
        created_at=STAMP,
    )
    return PlatformProfile(**{**base, **over})


def _ready(pair, *, bad_claim):
    seed_eval_runs(pair)
    seed_judgements(pair, bad_claim=bad_claim)
    init_profile(_profile(), data_root=pair.roots.data, configs_root=pair.roots.configs)
    seed_test_runs(pair)
    return pair


@pytest.fixture
def ready(pair):
    return _ready(pair, bad_claim=False)


@pytest.fixture
def ready_bad_claim(pair):
    return _ready(pair, bad_claim=True)


def test_a_failed_candidate_cannot_be_staged_as_a_baseline(ready_bad_claim):
    ready = ready_bad_claim
    with pytest.raises(ValidationFailed, match="^failed_candidate: ") as seen:
        stage(_spec(ready, "B1", "bad", "bad.test", kind="baseline", reason="first"))
    assert seen.value.fields == {"run": "bad"} and "--kind probe" in str(seen.value)
    assert not ready.test_paths.submit_dir.exists()
    probe = stage(_spec(ready, "P1", "bad", "bad.test", kind="probe", reason="look"))
    assert probe.staged.gate.admission == "waived"


def test_a_measured_candidate_nobody_judged_cannot_be_staged_as_a_baseline(ready):
    """`ready` measured `bad` and judged nothing about it; a claim naming it is still open."""
    log_claim(ready, "p-open", "bad", "good")
    with pytest.raises(ValidationFailed, match="^unjudged_candidate: ") as seen:
        stage(_spec(ready, "B1", "bad", "bad.test", kind="baseline", reason="first"))
    assert seen.value.fields == {"run": "bad"} and "['p-open']" in str(seen.value)
    assert not ready.test_paths.submit_dir.exists()
    probe = stage(_spec(ready, "P1", "bad", "bad.test", kind="probe", reason="look"))
    assert probe.staged.gate.admission == "waived"


def _spec(pair, sid, eval_run, test_run, **over) -> StageSpec:
    return StageSpec(
        dataset=TEST,
        submission_id=sid,
        eval_run=eval_run,
        test_run=test_run,
        data_root=pair.roots.data,
        configs_root=pair.roots.configs,
        **over,
    )


def test_stage_candidate_writes_file_snapshot_and_row(ready):
    res = stage(_spec(ready, "S1", "good", "good.test"))
    st = res.staged
    assert res.warnings == ["config_hash unchecked (missing on one side)"]
    assert st.kind == "candidate" and st.gate.admission == "PASS"
    assert st.gate.judgements == ["p-good"] and st.pairing.mode == "single"
    art = res.path / "submission.csv"
    assert art.is_file() and sha256_file(art) == st.artifact.sha256
    assert st.artifact.rows == 50 and st.artifact.samples == 50 and st.artifact.missing == 0
    assert st.artifact.writer_opts == {"id_field": "view_stem"}
    header = art.read_text(encoding="utf-8").splitlines()[0]
    assert header == "id,cat,dog,bird"
    assert load_staged(ready.test_paths, "S1") == st
    rows = SubmissionLedger(ready.test_paths.configs_submissions_log).rows
    assert len(rows) == 1 and rows[0].event == "staged" and rows[0].sha256 == st.artifact.sha256
    assert rows[0].profile_sha256 == st.profile_sha256
    with pytest.raises(ValidationFailed, match="exists"):
        stage(_spec(ready, "S1", "good", "good.test"))


def test_failed_stage_leaves_nothing_behind(ready):
    with pytest.raises(ValidationFailed, match="not_admitted"):
        stage(_spec(ready, "S2", "bad", "bad.test"))
    with pytest.raises(ValidationFailed, match="identity: weights_hash differs"):
        stage(_spec(ready, "S3", "bad", "bad.mismatch", kind="baseline", reason="x"))
    with pytest.raises(ValidationFailed, match="reason_required"):
        stage(_spec(ready, "S4", "bad", "bad.test", kind="probe"))
    with pytest.raises(PlanMismatchError):
        stage(_spec(ready, "S5", "good.test", "good.test"))
    assert not ready.test_paths.submit_dir.exists()
    assert not ready.test_paths.configs_submissions_log.exists()


def test_probe_and_baseline(ready):
    probe = stage(_spec(ready, "P1", "bad", "bad.mismatch", kind="probe", reason="explore"))
    assert probe.staged.pairing.checks == ["identity=skipped"]
    assert probe.staged.gate.admission == "waived" and probe.staged.gate.reason == "explore"
    base = stage(_spec(ready, "B1", "bad", "bad.test", kind="baseline", reason="first"))
    assert base.staged.gate.admission == "waived" and base.staged.pairing.mode == "single"


def test_trained_on_sealed_is_refused(ready):
    card = load_run(ready.roots.data, "good")
    save_run(ready.roots.data, card.model_copy(update={"trained_on": ["train", "holdout"]}))
    with pytest.raises(ValidationFailed, match="trained_on_sealed"):
        stage(_spec(ready, "S1", "good", "good.test"))
    save_run(ready.roots.data, card)


def test_bad_sealed_subset_is_fail_not_abort(ready):
    profile, _ = load_profile(ready.test_paths)
    dump_yaml_model(
        profile.model_copy(update={"sealed_subset": "nope"}), ready.test_paths.submit_yaml
    )
    with pytest.raises(ValidationFailed, match="sealed_subset"):
        stage(_spec(ready, "S1", "good", "good.test"))
    r = cli_runner.invoke(
        app,
        [
            "submit",
            "stage",
            "--dataset",
            TEST,
            "--id",
            "S1",
            "--eval-run",
            "good",
            "--test-run",
            "good.test",
        ],
    )
    assert r.exit_code == 1, r.output


def test_locked_and_deadline_and_long_id(ready):
    led = SubmissionLedger(ready.test_paths.configs_submissions_log)
    led.append(LedgerRow(event="lock", ts=STAMP, reason="r0"))
    with pytest.raises(ValidationFailed, match="locked"):
        stage(_spec(ready, "S1", "good", "good.test"))
    led.append(LedgerRow(event="unlock", ts=STAMP, reason="go"))
    with pytest.raises(ValidationFailed, match="longer than 31"):
        stage(_spec(ready, "S" * 32, "good", "good.test"))
    ready.test_paths.submit_yaml.unlink()
    init_profile(
        _profile(deadline="2020-01-01T00:00:00Z"),
        data_root=ready.roots.data,
        configs_root=ready.roots.configs,
    )
    with pytest.raises(ValidationFailed, match="past_deadline"):
        stage(_spec(ready, "S1", "good", "good.test"))


def test_the_ledgers_name_is_not_a_submission_id(ready):
    """Final review M8: ``ledger: shared`` keeps the ledger at ``submit/<test>/submissions.jsonl``
    beside the submission directories (and backup's ``.bak-*`` copies next to it); an id of that
    name, in any case, would put a directory in its place."""
    for sid in ("submissions.jsonl", "Submissions.JSONL", "submissions.jsonl.bak-1"):
        with pytest.raises(ValidationFailed, match=r"^invalid: submission id .* is reserved"):
            stage(_spec(ready, sid, "good", "good.test"))
    assert not ready.test_paths.submit_dir.exists()
    assert not ready.test_paths.configs_submissions_log.exists()
    assert stage(_spec(ready, "submissions.jsonl2", "good", "good.test")).path.is_dir()


def test_kernel_options_on_a_file_profile_are_refused(ready):
    with pytest.raises(ValidationFailed, match="kernel_options"):
        stage(_spec(ready, "S1", "good", "good.test", kernel="u/nb"))
    with pytest.raises(ValidationFailed, match="kernel_options"):
        stage(_spec(ready, "S1", "good", "good.test", version=3))
    with pytest.raises(ValidationFailed, match="kernel_options"):
        stage(_spec(ready, "S1", "good", "good.test", weights=["good"]))


def test_test_run_on_a_kernel_profile_is_refused(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    init_profile(
        _profile(platform="kaggle", competition="c1", submission_kind="kernel", writer=None),
        data_root=pair.roots.data,
        configs_root=pair.roots.configs,
    )
    # The check fires before any run is loaded, so an unknown --test-run name is fine here.
    with pytest.raises(ValidationFailed, match="test_run"):
        stage(_spec(pair, "K1", "good", "no-such-run", kernel="u/nb", version=3))


def test_kernel_stage(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    init_profile(
        _profile(platform="kaggle", competition="c1", submission_kind="kernel", writer=None),
        data_root=pair.roots.data,
        configs_root=pair.roots.configs,
    )
    res = stage(_spec(pair, "K1", "good", None, kernel="u/nb", version=3))
    st = res.staged
    assert st.test_run is None and st.pairing.mode == "kernel"
    assert st.artifact.kind == "kernel" and st.artifact.weights[0].run == "good"
    assert (res.path / "stage.json").is_file() and not (res.path / "submission.csv").exists()
    with pytest.raises(ValidationFailed, match="kernel submissions need"):
        stage(_spec(pair, "K2", "good", None))
    assert verify(TEST, "K1", data_root=pair.roots.data, configs_root=pair.roots.configs) == [
        "weights:good=ok"
    ]


def test_verify_rebuilds_and_detects_tampering(ready):
    res = stage(_spec(ready, "S1", "good", "good.test"))
    checks = verify(TEST, "S1", data_root=ready.roots.data, configs_root=ready.roots.configs)
    assert checks[0].startswith("sha256=") and "rebuild=ok" in checks
    art = res.path / "submission.csv"
    art.write_bytes(art.read_bytes() + b"x")
    with pytest.raises(IntegrityError, match="artifact sha256"):
        verify(TEST, "S1", data_root=ready.roots.data, configs_root=ready.roots.configs)
    art.write_bytes(art.read_bytes()[:-1])
    ingest_run(
        ready,
        "good.test",
        ready.test_ds,
        "all-v1",
        "test",
        random_scores(list(ready.test_ds.samples), seed=99),
        weights=ready.weights["good"],
        replace=True,
    )
    with pytest.raises(IntegrityError, match="rebuilt artifact"):
        verify(TEST, "S1", data_root=ready.roots.data, configs_root=ready.roots.configs)
    with pytest.raises(ValidationFailed, match="not_staged"):
        verify(TEST, "S9", data_root=ready.roots.data, configs_root=ready.roots.configs)


def test_stage_json_is_plain_json(ready):
    res = stage(_spec(ready, "S1", "good", "good.test"))
    doc = json.loads((res.path / "stage.json").read_text(encoding="utf-8"))
    assert doc["submission_id"] == "S1" and doc["artifact"]["writer"] == "scores_csv"


def _bind(pair, run_id, subsets, *, purpose="train"):
    with DatasetAccess.open(
        EVAL,
        "fixed-v1",
        subsets=set(subsets),
        purpose=purpose,
        unseal_reason="test" if "holdout" in subsets else None,
        data_root=pair.roots.data,
        configs_root=pair.roots.configs,
    ) as access:
        for s in subsets:
            list(access.iter(s))
    card = attach_receipts(
        load_run(pair.roots.data, run_id), [access.receipt_id], data_root=pair.roots.data
    )
    save_run(pair.roots.data, card)
    return access.receipt_id


def test_stage_records_provenance_and_the_profile_can_require_it(ready):
    res = stage(_spec(ready, "S1", "good", "good.test"))
    assert res.staged.provenance == "declared"
    dump_yaml_model(_profile(require_provenance="receipt"), ready.test_paths.submit_yaml)
    with pytest.raises(
        ValidationFailed, match="^provenance_required: run 'good' is declared"
    ) as ei:
        stage(_spec(ready, "S2", "good", "good.test"))
    assert ei.value.fields == {"run": "good", "provenance": "declared"}
    assert not ready.test_paths.submission_dir("S2").exists()
    _bind(ready, "good", ["train"])
    res = stage(_spec(ready, "S2", "good", "good.test"))
    assert res.staged.provenance == "receipt"
    assert load_staged(ready.test_paths, "S2").provenance == "receipt"
    # a baseline is waived from the requirement; a candidate that read the sealed subset never
    # passes
    res = stage(_spec(ready, "S3", "bad", "bad.test", kind="baseline", reason="ref"))
    assert res.staged.provenance == "declared"
    _bind(ready, "bad", ["train", "holdout"], purpose="custom")
    with pytest.raises(ValidationFailed, match="^observed_sealed: 'bad' read 'holdout'"):
        stage(_spec(ready, "S4", "bad", "bad.test"))
    res = stage(_spec(ready, "S5", "bad", "bad.test", kind="baseline", reason="ref"))
    assert [w for w in res.warnings if w.startswith("observed_sealed: ")] == [
        "observed_sealed: 'bad' read 'holdout'; it is staged as a baseline, but its sealed "
        "reading is not clean"
    ]
    res = stage(_spec(ready, "S6", "bad", "bad.test", kind="probe", reason="look"))
    assert not [w for w in res.warnings if w.startswith("observed_sealed: ")]


def test_stage_reads_the_test_subset_through_a_receipt(ready):
    res = stage(_spec(ready, "S1", "good", "good.test"))
    receipts = [
        p.name
        for p in (ready.roots.data / "artifacts" / "access_receipt").iterdir()
        if p.name.startswith(f"submit-{TEST}-all-v1-")
    ]
    assert len(receipts) == 1
    receipt = read_receipt(ready.roots.data, receipts[0]).receipt
    assert receipt.run_id == "good" and set(receipt.accessed) == {"test"}
    assert res.staged.artifact.rows == receipt.accessed["test"].ids_count
    assert res.identity == "source_audit" and receipt.identity == "source_audit"


def _kernel_ready(pair):
    seed_eval_runs(pair)
    seed_judgements(pair)
    init_profile(
        _profile(platform="kaggle", competition="c1", submission_kind="kernel", writer=None),
        data_root=pair.roots.data,
        configs_root=pair.roots.configs,
    )
    bad = load_run(pair.roots.data, "bad")
    save_run(
        pair.roots.data,
        bad.model_copy(update={"trained_on": ["holdout", "train", "valA", "valB"]}),
    )
    return pair


def test_kernel_candidate_cannot_carry_weights_that_were_not_judged(pair):
    """VCP-036 reproduction: ``good`` is admitted and ``bad`` trained on the sealed subset.
    Declaring bad's weights next to good's used to stage with admission=PASS."""
    _kernel_ready(pair)

    with pytest.raises(ValidationFailed, match="^weights_not_in_candidate: run 'bad'"):
        stage(_spec(pair, "K1", "good", None, kernel="u/nb", version=3, weights=["good", "bad"]))

    assert SubmissionLedger(pair.test_paths.configs_submissions_log).of("staged", "K1") == []
    assert not pair.test_paths.submission_dir("K1").exists()


def test_kernel_candidate_with_only_the_judged_weights_still_stages(pair):
    _kernel_ready(pair)

    res = stage(_spec(pair, "K1", "good", None, kernel="u/nb", version=3, weights=["good"]))

    assert res.staged.gate.admission == "PASS"
    assert [w.run for w in res.staged.artifact.weights] == ["good"]


def test_kernel_probe_stages_and_writes_down_what_its_weights_are(pair):
    _kernel_ready(pair)

    res = stage(
        _spec(
            pair,
            "K2",
            "good",
            None,
            kind="probe",
            reason="check the notebook runs",
            kernel="u/nb",
            version=3,
            weights=["good", "bad"],
        )
    )

    checks = res.staged.pairing.checks
    assert "weights:bad=not_in_candidate" in checks
    assert "weights:bad=trained_on_sealed" in checks
