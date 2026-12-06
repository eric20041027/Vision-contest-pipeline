import json
import time

import pytest
import yaml

from helpers import (
    REG_CATS,
    det_with_runs,
    full_disk_on_append,
    make_card,
    noisy_predictions,
    perfect_predictions,
    regression_samples,
    write_images,
)
from mlverify.core.errors import (
    IntegrityError,
    PlanMismatchError,
    RegistryError,
    SealedSubsetError,
    ValidationFailed,
)
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import stamp
from mlverify.data.access.access import DatasetAccess
from mlverify.data.dataset import Dataset
from mlverify.data.split import DEFAULT_SUBSETS, build_plan, parse_subsets, save_plan
from mlverify.fuse.build import BuildSpec, build_run
from mlverify.fuse.recipes import save_recipe
from mlverify.fuse.schema import Member, Recipe
from mlverify.measure.ingest import IngestSpec, ingest
from mlverify.measure.judge import T_CAP, JudgeSpec, _append_judgement, _t, judge_prereg
from mlverify.measure.ledger import ReadingsLedger, append_row, read_rows, reading_id
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.measure.metrics import METRICS, params_key, register_metric
from mlverify.measure.predictions import write_predictions
from mlverify.measure.prereg import (
    bound_judgements,
    claim_params_key,
    claimed_cells,
    create_prereg,
    list_preregs,
    load_prereg,
    measured_elsewhere,
    prereg_path,
    prereg_time,
    registered_claims,
)
from mlverify.measure.provenance import attach_receipts
from mlverify.measure.runs import load_run, replacements, save_run
from mlverify.measure.schema import Judgement, MetricResult, PreRegistration, SubsetJudgement
from mlverify.measure.sigma import SigmaSpec, estimate_sigma

COCO_PARAMS = {"iou": "50:95", "max_dets": "100"}
CREATED_AT = "2026-09-04T00:00:00.000Z"


def _pr(**kw):
    base = dict(
        prereg_id="p001",
        claim="noisy is worse",
        component="noise",
        component_class="model",
        baseline_run="perfect",
        candidate_run="noisy",
        metric="coco_map",
        subsets=["valA", "valB"],
        created_at=CREATED_AT,
    )
    return PreRegistration(**{**base, **kw})


def _ledger(paths):
    return ReadingsLedger(paths.measure_dir / "readings.jsonl")


def _measure(roots, run, **kw):
    return measure_run(
        MeasureSpec(run_id=run, data_root=roots.data, configs_root=roots.configs, **kw)
    )


def _judge(roots, pid="p001", dataset="tiny", **kw):
    opts = {"resamples": 30, "seed": 0, **kw}
    return judge_prereg(
        JudgeSpec(
            dataset=dataset,
            prereg_id=pid,
            data_root=roots.data,
            configs_root=roots.configs,
            **opts,
        )
    )


def _sigma(roots, prior, note, *, metric="coco_map"):
    return estimate_sigma(
        SigmaSpec(
            dataset="tiny",
            plan_id="fixed-v1",
            metric=metric,
            method="prior",
            prior=prior,
            note=note,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )


def _assert_delta_is_the_signed_reading_difference(j):
    """The seam between the two halves of a judgement row.

    ``baseline`` and ``candidate`` are the stored READINGS the ledger already holds; ``delta``
    comes from the paired bootstrap's full-subset base, computed here and now. They must be the
    same arithmetic, with the metric's direction applied exactly once -- otherwise the row shows
    a delta that its own two numbers do not produce, and no reader could tell which is wrong.
    """
    sign = 1.0 if j.higher_is_better else -1.0
    assert j.per_subset
    for name, s in j.per_subset.items():
        assert s.delta == pytest.approx(sign * (s.candidate - s.baseline)), name


def _log_prereg(paths, prereg_id, ts, sha256):
    """Append a log line by hand -- the only way to forge the moment a claim became binding."""
    paths.prereg_log.parent.mkdir(parents=True, exist_ok=True)
    with paths.prereg_log.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"prereg_id": prereg_id, "sha256": sha256, "ts": ts}) + "\n")


def _hand_write(paths, pr, *, ts=None):
    """A pre-registration as it arrives from git: written by hand, never via create_prereg."""
    path = paths.prereg_dir / f"{pr.prereg_id}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(pr.model_dump(mode="json"), sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    _log_prereg(paths, pr.prereg_id, ts or stamp(), sha256_file(path))
    return path


def test_prereg_tampering_differs_from_first_logged_sha(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    path = create_prereg(paths, _pr(), _ledger(paths))
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    document["t_min"] = 0.0
    document["min_bases"] = 1
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8", newline="\n")
    with pytest.raises(IntegrityError, match="^mismatch: .*SHA256 differs") as ei:
        load_prereg(paths, "p001")
    assert ei.value.fields == {"prereg": "p001"} and ei.value.location == str(path)
    with pytest.raises(IntegrityError, match="mismatch"):
        _judge(roots)


def test_prereg_yaml_without_a_log_row_was_never_registered(roots, tmp_path):
    """A hand-written yaml (or one whose log append failed) has no identity row: not a claim."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    path = create_prereg(paths, _pr(), _ledger(paths))
    orphan = path.with_name("p002.yaml")
    orphan.write_bytes(path.read_bytes())
    with pytest.raises(ValidationFailed, match="^not_found: .*never registered") as ei:
        load_prereg(paths, "p002")
    assert ei.value.fields == {"prereg": "p002"}
    with pytest.raises(ValidationFailed, match="^not_found: ") as ei:
        load_prereg(paths, "p003")  # no yaml at all
    assert ei.value.fields == {"prereg": "p003"}


def _regression_with_runs(roots, tmp_path, *, n=120):
    """A regression dataset with a 'worse' baseline and a 'better' candidate, both ingested.

    Built the way ``helpers.det_with_runs`` builds the det one, but for a lower-is-better
    metric: on ``rmse`` the better run is the one with the SMALLER value.
    """
    paths = DatasetPaths.resolve("reg", data_root=roots.data, configs_root=roots.configs)
    samples = regression_samples(n, seed=0)
    write_images(roots.data / "raw" / "reg", samples)
    card = make_card("regression", name="reg", categories=REG_CATS, image_root="raw/reg")
    ds = Dataset.from_parts(card, samples)
    ds.save(paths)
    plan = build_plan(ds, plan_id="fixed-v1", subsets=parse_subsets(DEFAULT_SUBSETS), seed=0)
    save_plan(plan, paths)
    for run_id, maker in (("better", perfect_predictions), ("worse", noisy_predictions)):
        for subset in ("valA", "valB"):
            sub = ds.subset(subset, plan, paths=paths)
            src = tmp_path / f"{run_id}-{subset}.jsonl"
            write_predictions(src, maker(sub, ds.card))
            ingest(
                IngestSpec(
                    run_id=run_id,
                    dataset="reg",
                    plan_id="fixed-v1",
                    subset=subset,
                    format="jsonl",
                    src=src,
                    trained_on=["train"],
                    data_root=roots.data,
                    configs_root=roots.configs,
                )
            )
    return ds, plan, paths


def test_create_prereg_refuses_measured_candidate(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")  # the BASELINE may be measured; the candidate may not
    ledger = _ledger(paths)
    path = create_prereg(paths, _pr(), ledger)
    assert path == paths.prereg_dir / "p001.yaml"
    assert load_prereg(paths, "p001").params == COCO_PARAMS
    assert prereg_time(paths, "p001") is not None and list_preregs(paths) == ["p001"]
    log = json.loads(paths.prereg_log.read_text(encoding="utf-8").splitlines()[0])
    assert log["prereg_id"] == "p001" and len(log["sha256"]) == 64
    # ruling 5: a log whose timestamps prove ordering reads its own clock, never created_at
    assert log["ts"] != CREATED_AT and prereg_time(paths, "p001") == log["ts"]
    before = path.read_bytes()
    with pytest.raises(ValidationFailed, match="already exists"):
        create_prereg(paths, _pr(), ledger)
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir()) == ["p001.yaml"]
    _measure(roots, "noisy", subsets=["valA"])
    with pytest.raises(ValidationFailed, match="already_measured") as seen:
        create_prereg(paths, _pr(prereg_id="p002"), _ledger(paths))
    assert "['valA']" in str(seen.value)  # only the claimed subset that was already measured
    # a claim on a subset the candidate has NOT been measured on is still open to be made
    only_b = _pr(prereg_id="p003", subsets=["valB"], min_bases=1)
    create_prereg(paths, only_b, _ledger(paths))
    assert list_preregs(paths) == ["p001", "p003"]
    assert prereg_time(paths, "nope") is None


def test_prereg_yaml_round_trips_with_stable_keys_and_lf(roots, tmp_path):
    """The prereg file is committed to git and read back by the judge, so its bytes are part
    of the contract: LF, no BOM, and the spec 4.5 key order."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    path = create_prereg(paths, _pr(), _ledger(paths))
    raw = path.read_bytes()
    assert b"\r\n" not in raw and not raw.startswith(b"\xef\xbb\xbf")
    assert list(yaml.safe_load(raw.decode("utf-8"))) == list(PreRegistration.model_fields)
    assert load_prereg(paths, "p001") == _pr(params=COCO_PARAMS)


def test_create_prereg_failures(roots, tmp_path):
    """Every way a claim can be refused before it is written, and what each one is."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    with pytest.raises(ValidationFailed, match="no subsets"):
        create_prereg(paths, _pr(prereg_id="empty", subsets=[]), _ledger(paths))
    # Minor 1: a duplicate subset would otherwise produce a permanent, confusingly-worded FAIL
    # ("bases_positive 1 < 2") every time the claim is judged, instead of being caught at write
    # time.
    with pytest.raises(ValidationFailed, match="duplicate subsets"):
        create_prereg(paths, _pr(prereg_id="dup", subsets=["valA", "valA"]), _ledger(paths))
    with pytest.raises(ValidationFailed, match="not applicable"):
        create_prereg(paths, _pr(prereg_id="wrong-task", metric="accuracy"), _ledger(paths))
    with pytest.raises(RegistryError):
        create_prereg(paths, _pr(prereg_id="ghost-metric", metric="nope"), _ledger(paths))
    with pytest.raises(ValidationFailed, match="invalid name"):
        create_prereg(paths, _pr(prereg_id="../escape"), _ledger(paths))
    assert list_preregs(paths) == []  # not one of them left a file behind


def test_create_prereg_leaves_no_yaml_when_the_log_append_fails(roots, tmp_path, monkeypatch):
    """3-9: the yaml and its log line are one act. A yaml with no log line is a claim the judge
    refuses (it never became binding) that `create_prereg` also refuses to write again (the path
    exists) -- an id burnt into git for nothing. So a failed log append takes the yaml with it.
    """
    _, _, paths = det_with_runs(roots, tmp_path, n=40)

    def boom(*args, **kwargs):
        raise OSError("no space left on device")

    monkeypatch.setattr("mlverify.measure.prereg.append_row", boom)
    with pytest.raises(OSError, match="no space"):
        create_prereg(paths, _pr(), _ledger(paths))
    assert list_preregs(paths) == [] and prereg_time(paths, "p001") is None
    # ... and the id is still free, which is the whole point.
    monkeypatch.undo()
    assert create_prereg(paths, _pr(), _ledger(paths)).is_file()
    assert list_preregs(paths) == ["p001"] and prereg_time(paths, "p001") is not None


def test_a_full_disk_in_the_prereg_log_leaves_the_log_whole_and_the_id_free(
    roots, tmp_path, monkeypatch
):
    """The log row of ``p002`` dies halfway (ENOSPC): the log is byte-identical to before, the
    OSError is the caller's, the yaml goes back (3-9) -- and the retry appends a log in which
    every line parses, so ``p001`` and ``p002`` both stay binding claims."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    ledger = _ledger(paths)
    create_prereg(paths, _pr(), ledger)
    before = paths.prereg_log.read_bytes()
    error = full_disk_on_append(monkeypatch, paths.prereg_log, fraction=0.5)

    with pytest.raises(OSError) as ei:
        create_prereg(paths, _pr(prereg_id="p002"), ledger)

    assert ei.value is error
    assert paths.prereg_log.read_bytes() == before
    assert list_preregs(paths) == ["p001"] and prereg_time(paths, "p002") is None
    monkeypatch.undo()
    assert create_prereg(paths, _pr(prereg_id="p002"), ledger).is_file()
    lines = paths.prereg_log.read_bytes().decode("utf-8").splitlines()
    assert [json.loads(line)["prereg_id"] for line in lines] == ["p001", "p002"]
    assert prereg_time(paths, "p002") is not None


def test_judge_fail_pass_and_sigma_rules(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=60)
    # ruling 1: every pre-registration is written BEFORE anything is measured
    ledger = _ledger(paths)
    create_prereg(paths, _pr(), ledger)  # candidate noisy (worse)
    create_prereg(
        paths,
        _pr(
            prereg_id="p002",
            baseline_run="noisy",
            candidate_run="perfect",
            component_class="tuning",
            sigma_method="prior",  # ruling 3: a claim pre-registers WHICH sigma_p judges it
        ),
        ledger,
    )
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    j1 = _judge(roots, "p001")
    assert j1.verdict == "FAIL" and j1.bases_positive == 0
    assert set(j1.per_subset) == {"valA", "valB"}
    assert all(s.delta < 0 for s in j1.per_subset.values())
    assert "bases_positive 0 < 2" in " ".join(j1.reasons)
    j2 = _judge(roots, "p002")
    assert j2.verdict == "FAIL" and "no_sigma" in j2.reasons and j2.sigma_p is None
    _sigma(roots, 0.001, "test")
    j3 = _judge(roots, "p002")
    assert j3.verdict == "PASS" and j3.sigma_p.method == "prior" and j3.bases_positive == 2
    assert j3.higher_is_better is True and j3.params == COCO_PARAMS
    # The metric implementation the numbers beside it came from (spec 7: a changed
    # implementation bumps the version), so the row is reproducible from the ledgers alone.
    assert j3.metric_version == "1" == METRICS["coco_map"].version
    assert all(s.t >= 2.0 for s in j3.per_subset.values())
    _assert_delta_is_the_signed_reading_difference(j3)
    _sigma(roots, 5.0, "huge")
    j4 = _judge(roots, "p002")
    assert j4.verdict == "FAIL" and any("sigma" in r for r in j4.reasons)
    rows = read_rows(paths.measure_dir / "judgements.jsonl", Judgement)
    assert [r.verdict for r in rows] == ["FAIL", "FAIL", "PASS", "FAIL"]
    assert rows[0].bootstrap == {"resamples": 30, "seed": 0} and rows[0].reading_ids


def test_judge_missing_readings_and_invalid_ordering(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    j = _judge(roots)  # noisy never measured
    assert j.verdict == "FAIL" and any("missing_readings" in r for r in j.reasons)
    assert j.per_subset == {} and j.bases_positive == 0
    _measure(roots, "noisy")
    # forge a pre-registration whose log time is later than the candidate's readings
    _hand_write(paths, _pr(prereg_id="p009"), ts="2099-01-01T00:00:00.000Z")
    j = _judge(roots, "p009")
    assert j.verdict == "INVALID" and "measured_before_prereg" in j.reasons
    # ruling 2: the hand-written file carries `params: {}`; the judge normalises it itself,
    # or it would find no readings and report missing_readings instead of the INVALID it is.
    assert j.params == COCO_PARAMS
    with pytest.raises(ValidationFailed, match="^not_found: "):
        _judge(roots, "p404")


def test_one_missing_base_stops_the_whole_judgement(roots, tmp_path):
    """Judging on whichever subsets happen to have readings is exactly the selection this
    framework exists to prevent: one missing base stops the claim, however low its bar."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(
        paths,
        _pr(prereg_id="partial", baseline_run="noisy", candidate_run="perfect", min_bases=1),
        _ledger(paths),
    )
    for run in ("noisy", "perfect"):
        _measure(roots, run, subsets=["valA"])  # valB, the other claimed base, is never measured
    j = _judge(roots, "partial")
    assert j.verdict == "FAIL" and j.bases_positive == 0 and j.per_subset == {}
    assert any("missing_readings: valB" in r for r in j.reasons)


def test_identical_runs_have_zero_delta_and_t_is_capped(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    ledger = _ledger(paths)
    same = dict(baseline_run="perfect", candidate_run="perfect")
    create_prereg(paths, _pr(prereg_id="same", **same), ledger)
    # the same claim with every bar lowered: "nothing changed" is still not a positive base
    create_prereg(paths, _pr(prereg_id="same-loose", t_min=0.0, min_bases=1, **same), ledger)
    _measure(roots, "perfect")
    j = _judge(roots, "same")
    assert all(s.delta == 0.0 and s.se == 0.0 and s.t == 0.0 for s in j.per_subset.values())
    assert j.verdict == "FAIL"
    loose = _judge(roots, "same-loose")
    assert loose.bases_positive == 0 and loose.verdict == "FAIL"
    # a real difference with no spread is the signed cap, never inf: no jsonl ledger holds one
    assert T_CAP == 1e9 and _t(0.1, 0.0) == T_CAP and _t(-0.1, 0.0) == -T_CAP


def test_judge_honours_a_lower_is_better_metric(roots, tmp_path):
    """ruling 0: on rmse the better run has the SMALLER value, so the judge applies the
    metric's direction once and every later comparison keeps 'positive means better'."""
    _, _, paths = _regression_with_runs(roots, tmp_path)
    create_prereg(
        paths,
        PreRegistration(
            prereg_id="r001",
            claim="better beats worse",
            component="head",
            component_class="model",
            baseline_run="worse",
            candidate_run="better",
            metric="rmse",
            subsets=["valA", "valB"],
            created_at=CREATED_AT,
        ),
        _ledger(paths),
    )
    for run in ("worse", "better"):
        _measure(roots, run, metrics=["rmse"])
    j = _judge(roots, "r001", dataset="reg")
    assert j.higher_is_better is False
    assert j.verdict == "PASS" and j.bases_positive == 2
    for s in j.per_subset.values():
        assert s.candidate < s.baseline and s.delta > 0 and s.t >= 2.0
    # the direction is applied exactly once, and to the same numbers the row itself carries
    _assert_delta_is_the_signed_reading_difference(j)


def test_a_zero_sigma_p_is_recorded_as_a_reason(roots, tmp_path):
    """ruling 0b: a sigma_p of exactly 0 makes the sigma_p condition vacuously true. The
    verdict is unchanged, but the row has to say the bar it cleared was no bar at all."""
    _, _, paths = det_with_runs(roots, tmp_path, n=60)
    create_prereg(
        paths,
        _pr(
            prereg_id="p010",
            baseline_run="noisy",
            candidate_run="perfect",
            component_class="tuning",
            sigma_method="prior",
        ),
        _ledger(paths),
    )
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    _sigma(roots, 0.0, "flat")
    j = _judge(roots, "p010")
    assert j.verdict == "PASS" and "sigma_zero" in j.reasons
    assert j.sigma_p is not None and j.sigma_p.value == 0.0


def test_judging_twice_decides_the_same_and_records_both(roots, tmp_path):
    """A judgement is an event, not an identity (spec 4.6 gives the row a ts and no id):
    the same inputs must decide the same way, and both decisions stay in the ledger."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    first, second = _judge(roots), _judge(roots)
    assert first.model_dump(exclude={"ts"}) == second.model_dump(exclude={"ts"})
    rows = read_rows(paths.measure_dir / "judgements.jsonl", Judgement)
    assert len(rows) == 2 and rows[0].ts <= rows[1].ts


def test_judgements_ledger_is_append_only(roots, tmp_path):
    """Nothing rewrites judgements.jsonl: a line this code did not write survives untouched."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    path = paths.measure_dir / "judgements.jsonl"
    first = _judge(roots)
    # ruling 4: the judge now reads its own ledger strictly, so the hand-written row must be a
    # valid judgement row -- one for another claim, put at the very front of the ledger.
    foreign = first.model_copy(update={"prereg_id": "other"}).model_dump_json()
    path.write_bytes((foreign + "\n").encode("utf-8") + path.read_bytes())
    _judge(roots)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == foreign and len(lines) == 3
    assert json.loads(lines[2])["prereg_id"] == "p001"


def test_judge_failures(roots, tmp_path):
    """Every way a committed pre-registration can fail to decide, and what each one is."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    # a subset the plan does not have simply has no readings: FAIL, not a crash in the splitter
    _hand_write(paths, _pr(prereg_id="ghost-subset", subsets=["ghost"]))
    j = _judge(roots, "ghost-subset")
    assert j.verdict == "FAIL" and any("missing_readings: ghost" in r for r in j.reasons)
    # a claim over no subsets at all decides nothing
    _hand_write(paths, _pr(prereg_id="no-subsets", subsets=[]))
    with pytest.raises(ValidationFailed, match="no subsets"):
        _judge(roots, "no-subsets")
    # a metric no registry knows keeps its ABORT semantics (a plugin that was not loaded)
    _hand_write(paths, _pr(prereg_id="ghost-metric", metric="nope"))
    with pytest.raises(RegistryError):
        _judge(roots, "ghost-metric")
    # a hand-edited yaml in the wrong shape is a located FAIL, never a raw pydantic error
    (paths.prereg_dir / "broken.yaml").write_text(
        "claim: no id here\n", encoding="utf-8", newline="\n"
    )
    _log_prereg(
        paths,
        "broken",
        stamp(),
        sha256_file(paths.prereg_dir / "broken.yaml"),
    )
    with pytest.raises(ValidationFailed, match="broken.yaml"):
        _judge(roots, "broken")
    # a yaml that was never logged has no binding moment to compare readings against
    _hand_write(paths, _pr(prereg_id="unlogged"))
    paths.prereg_log.write_text(
        "\n".join(
            line
            for line in paths.prereg_log.read_text(encoding="utf-8").splitlines()
            if "unlogged" not in line
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(ValidationFailed, match="^not_found: .*never registered"):
        _judge(roots, "unlogged")
    # a logged id whose file is gone
    (paths.prereg_dir / "p001.yaml").unlink()
    with pytest.raises(ValidationFailed, match="^not_found: .*p001"):
        _judge(roots)


def test_judge_records_the_metric_version_and_refuses_two_of_them(roots, tmp_path):
    """A judgement must be readable from the ledgers alone: ``metric_version`` says which
    implementation produced the values on the row, without hopping through ``reading_ids``.

    Two versions in one judgement is not a version to record but a comparison that should not
    be made -- the baseline and the candidate were scored by different code -- so it is a
    refusal, like the two-plans one, not a verdict.
    """
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    assert _judge(roots).metric_version == "1"
    # The candidate re-measured by a bumped coco_map: a distinct reading (metric_version is
    # part of reading_id) and, being newer, the one the judge would now pick for that cell.
    original = next(r for r in _ledger(paths).rows if r.run_id == "noisy" and r.subset == "valA")
    _ledger(paths).append(
        original.model_copy(
            update={
                "metric_version": "2",
                "ts": "2099-01-01T00:00:00.000Z",
                "reading_id": reading_id(
                    "noisy",
                    "fixed-v1",
                    "valA",
                    "coco_map",
                    "2",
                    params_key(original.params),
                    original.prediction_sha,
                ),
            }
        )
    )
    before = len(read_rows(paths.measure_dir / "judgements.jsonl", Judgement))
    with pytest.raises(ValidationFailed, match="different coco_map versions"):
        _judge(roots)
    assert len(read_rows(paths.measure_dir / "judgements.jsonl", Judgement)) == before


def test_judge_refuses_readings_from_two_different_plans(roots, tmp_path):
    """A subset name means different samples under each plan, so comparing readings taken
    under two of them would score one run's predictions against the other's samples."""
    ds, _, paths = det_with_runs(roots, tmp_path, n=40)
    plan2 = build_plan(ds, plan_id="fixed-v2", subsets=parse_subsets(DEFAULT_SUBSETS), seed=7)
    save_plan(plan2, paths)
    sub = ds.subset("valA", plan2, paths=paths)
    src = tmp_path / "other-valA.jsonl"
    write_predictions(src, perfect_predictions(sub, ds.card))
    ingest(
        IngestSpec(
            run_id="other",
            dataset="tiny",
            plan_id="fixed-v2",
            subset="valA",
            format="jsonl",
            src=src,
            trained_on=["train"],
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    create_prereg(
        paths,
        _pr(prereg_id="cross", candidate_run="other", subsets=["valA"], min_bases=1),
        _ledger(paths),
    )
    _measure(roots, "perfect")
    _measure(roots, "other", subsets=["valA"])
    with pytest.raises(PlanMismatchError, match="fixed-v2"):
        _judge(roots, "cross")


def test_prereg_log_with_a_mangled_line_is_a_located_failure(roots, tmp_path):
    """prereg.log.jsonl lives in git, so a merge can mangle it: that is a located FAIL, not a
    JSONDecodeError escaping as an ABORT."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    with paths.prereg_log.open("a", encoding="utf-8", newline="\n") as f:
        f.write("{not json\n")
    with pytest.raises(ValidationFailed, match="prereg.log.jsonl:2"):
        prereg_time(paths, "nobody")


class _NanOnResample:
    """A metric whose value depends only on whether its input list has duplicate sample_ids:
    the full ordered subset never does, but a bootstrap resample (drawn with replacement)
    almost always does once a subset has more than a couple of samples. Registered and popped
    per test (Task 12 ruling 2's leak-proof pattern) so it never lingers in process-global
    METRICS for the rest of the session."""

    name = "nan_on_resample"
    version = "1"
    tasks = frozenset({"det"})
    defaults: dict[str, str] = {}
    higher_is_better = True

    def compute(self, samples, predictions, card, params):
        ids = [s.sample_id for s in samples]
        value = 1.0 if len(set(ids)) == len(ids) else float("nan")
        return MetricResult(value=value, per_class=None, n=len(samples))


def test_judge_refuses_a_non_finite_bootstrap_se(roots, tmp_path):
    """I1: a plugin metric that returns nan on a bootstrap resample must not fall through
    `_t`'s `se > 0` check to +-T_CAP ("infinite certainty") -- that would let a subset with no
    real answer count as a positive base and could flip a FAIL to a PASS. Nothing may reach
    judgements.jsonl when this happens."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    register_metric(_NanOnResample())
    try:
        create_prereg(paths, _pr(metric="nan_on_resample"), _ledger(paths))
        _measure(roots, "perfect", metrics=["nan_on_resample"])
        _measure(roots, "noisy", metrics=["nan_on_resample"])
        before = len(read_rows(paths.measure_dir / "judgements.jsonl", Judgement))
        with pytest.raises(ValidationFailed, match="not finite"):
            _judge(roots)
        after = len(read_rows(paths.measure_dir / "judgements.jsonl", Judgement))
        assert after == before == 0
    finally:
        METRICS.pop("nan_on_resample", None)


def test_append_judgement_refuses_a_non_finite_field(tmp_path):
    """I1: judgements.jsonl gets the same discipline ReadingsLedger.append gives readings.jsonl
    -- a hand-built row with a non-finite se (bypassing `_t` entirely) is still refused, with
    the ledger's own "refusing to append it" wording."""
    bad = Judgement(
        prereg_id="x",
        ts=stamp(),
        baseline_run="a",
        candidate_run="b",
        metric="coco_map",
        metric_version="1",
        params={},
        higher_is_better=True,
        per_subset={
            "valA": SubsetJudgement(
                baseline=1.0, candidate=1.0, delta=0.0, se=float("nan"), t=0.0, n=1
            )
        },
        bases_positive=0,
        sigma_p=None,
        verdict="FAIL",
        reasons=[],
        reading_ids=[],
        bootstrap={"resamples": 30, "seed": 0},
    )
    path = tmp_path / "judgements.jsonl"
    with pytest.raises(ValidationFailed, match="refusing to append it"):
        _append_judgement(path, bad)
    assert not path.exists()


def test_judge_needs_unseal_and_reason_for_a_sealed_subset(roots, tmp_path):
    """Task 12 ruling 0c: judge gains --unseal/--reason exactly like measure, so a claim that
    was legitimately measured with --unseal --reason is not permanently unjudgeable."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(
        paths,
        _pr(
            prereg_id="sealed-claim",
            subsets=["holdout"],
            min_bases=1,
            baseline_run="perfect",
            candidate_run="perfect",
        ),
        _ledger(paths),
    )
    _measure(roots, "perfect", subsets=["holdout"], unseal=True, reason="fixture")
    with pytest.raises(SealedSubsetError):
        _judge(roots, "sealed-claim")
    unseal_log = paths.unseal_jsonl("fixed-v1")
    before = unseal_log.read_text(encoding="utf-8").splitlines()
    j = _judge(roots, "sealed-claim", unseal=True, reason="final read")
    assert j.per_subset  # decided at all -- the sealed subset was readable through the judge
    after = unseal_log.read_text(encoding="utf-8").splitlines()
    assert len(after) == len(before) + 1 and '"caller": "mlverify eval judge"' in after[-1]


def _ingest(roots, run_id, subset, src, *, replace=False):
    return ingest(
        IngestSpec(
            run_id=run_id,
            dataset="tiny",
            plan_id="fixed-v1",
            subset=subset,
            format="jsonl",
            src=src,
            trained_on=["train"],
            replace=replace,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )


def _replace(roots, tmp_path, ds, plan, paths, run_id, subset, *, seed=99):
    """``ingest --replace`` with content no run has: another seed of the noisy maker."""
    sub = ds.subset(subset, plan, paths=paths)
    src = tmp_path / f"{run_id}-{subset}-replacement-{seed}.jsonl"
    write_predictions(src, noisy_predictions(sub, ds.card, seed=seed))
    return _ingest(roots, run_id, subset, src, replace=True)


def _twin(roots, tmp_path, ds, plan, paths, src_run, new_run):
    """The same predictions ``det_with_runs`` gave ``src_run``, ingested again as ``new_run``."""
    maker = {"perfect": perfect_predictions, "noisy": noisy_predictions}[src_run]
    for subset in ("valA", "valB"):
        sub = ds.subset(subset, plan, paths=paths)
        src = tmp_path / f"{new_run}-{subset}.jsonl"
        write_predictions(src, maker(sub, ds.card))
        _ingest(roots, new_run, subset, src)
    old, new = load_run(roots.data, src_run), load_run(roots.data, new_run)
    for subset in ("valA", "valB"):
        assert old.predictions[subset].sha256 == new.predictions[subset].sha256


def test_predictions_measured_under_another_run_id_cannot_be_claimed(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "noisy")
    _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
    with pytest.raises(ValidationFailed, match="^already_measured: ") as seen:
        create_prereg(paths, _pr(candidate_run="noisy2"), _ledger(paths))
    assert "valA (as noisy)" in str(seen.value) and "valB (as noisy)" in str(seen.value)
    assert list_preregs(paths) == []


def test_a_plain_run_declaring_the_fuse_framework_is_not_exempt(roots, tmp_path):
    """`--framework` is free text: only a run with a fusion record is a fusion. (The ingest
    guard refuses a second subset into an existing `mlverify.fuse` run, so the fake has one.)"""
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    # judge time: the claim names a run that does not exist yet
    late = _pr(prereg_id="late", candidate_run="fake2", subsets=["valA"], min_bases=1)
    create_prereg(paths, late, _ledger(paths))
    _measure(roots, "noisy")
    sub = ds.subset("valA", plan, paths=paths)
    src = tmp_path / "fake-valA.jsonl"
    write_predictions(src, noisy_predictions(sub, ds.card))
    for run_id in ("fake", "fake2"):
        ingest(
            IngestSpec(
                run_id=run_id,
                dataset="tiny",
                plan_id="fixed-v1",
                subset="valA",
                format="jsonl",
                src=src,
                trained_on=["train"],
                framework="mlverify.fuse",
                data_root=roots.data,
                configs_root=roots.configs,
            )
        )
    _measure(roots, "fake2", subsets=["valA"])
    j = _judge(roots, "late")
    assert j.verdict == "INVALID" and j.reasons == ["measured_as_another_run: valA as noisy"]
    # claim time
    card = load_run(roots.data, "fake")
    assert card.source.framework == "mlverify.fuse"
    assert (
        card.predictions["valA"].sha256 == load_run(roots.data, "noisy").predictions["valA"].sha256
    )
    claim = _pr(candidate_run="fake", subsets=["valA"], min_bases=1)
    with pytest.raises(ValidationFailed, match="^already_measured: ") as seen:
        create_prereg(paths, claim, _ledger(paths))
    assert "valA (as noisy)" in str(seen.value)
    assert list_preregs(paths) == ["late"]


def test_a_claim_written_before_the_measured_predictions_arrive_is_invalid(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    create_prereg(paths, _pr(candidate_run="noisy2"), _ledger(paths))  # noisy2 does not exist
    _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
    _measure(roots, "noisy2")
    j = _judge(roots)
    assert j.verdict == "INVALID" and j.per_subset == {}
    assert j.reasons == [
        "measured_as_another_run: valA as noisy",
        "measured_as_another_run: valB as noisy",
    ]


def test_predictions_replaced_after_they_were_measured_make_the_claim_invalid(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    time.sleep(0.01)  # the replacement must be stamped strictly after the reading
    _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA")
    j = _judge(roots)
    assert j.verdict == "INVALID" and j.per_subset == {}
    assert j.reasons == ["prediction_replaced: noisy/valA"]
    time.sleep(0.01)
    _measure(roots, "noisy", subsets=["valA"])
    assert _judge(roots).verdict == "INVALID"


def test_a_baseline_replaced_after_the_claim_makes_it_invalid(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    create_prereg(paths, _pr(), _ledger(paths))
    time.sleep(0.01)  # the replacement must be stamped strictly after the claim
    _replace(roots, tmp_path, ds, plan, paths, "perfect", "valA")
    _measure(roots, "noisy")
    assert _judge(roots).reasons == ["prediction_replaced: perfect/valA"]


def test_a_candidate_replaced_before_it_was_measured_is_judged_normally(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA")
    _measure(roots, "noisy")
    j = _judge(roots)
    assert j.verdict != "INVALID" and j.per_subset


def test_a_baseline_replaced_before_the_claim_needs_only_a_re_measure(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    _replace(roots, tmp_path, ds, plan, paths, "perfect", "valA")
    time.sleep(0.01)  # stamps have millisecond resolution; the claim must be strictly later
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "noisy")
    with pytest.raises(ValidationFailed, match="re-measure"):
        _judge(roots)
    time.sleep(0.01)
    _measure(roots, "perfect", subsets=["valA"])
    j = _judge(roots)
    assert j.verdict != "INVALID" and j.per_subset


def test_a_claim_cannot_be_won_by_peeking_under_a_scratch_run_after_it_was_written(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    create_prereg(paths, _pr(candidate_run="noisy2"), _ledger(paths))  # noisy2 does not exist
    _measure(roots, "noisy")  # the scratch run, measured AFTER the claim was written
    _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
    _measure(roots, "noisy2")
    j = _judge(roots)
    assert j.verdict == "INVALID"
    assert j.reasons == [
        "measured_as_another_run: valA as noisy",
        "measured_as_another_run: valB as noisy",
    ]


def test_only_the_first_invalid_kind_that_applies_is_recorded(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "noisy")
    create_prereg(paths, _pr(candidate_run="noisy2"), _ledger(paths))  # noisy2 does not exist
    _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
    _measure(roots, "perfect")
    _measure(roots, "noisy2")
    time.sleep(0.01)  # the replacement must be stamped after the readings
    _replace(roots, tmp_path, ds, plan, paths, "perfect", "valA")
    j = _judge(roots)
    assert j.verdict == "INVALID"
    assert j.reasons and all(r.startswith("measured_as_another_run: ") for r in j.reasons)
    assert not any(r.startswith("prediction_replaced") for r in j.reasons)


def test_a_twin_measured_after_the_candidate_does_not_invalidate_it(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
    _measure(roots, "noisy2")
    j = _judge(roots)
    assert j.verdict != "INVALID" and j.per_subset


def test_replacing_a_measured_file_with_the_same_bytes_changes_nothing(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    before = load_run(roots.data, "noisy").predictions["valA"].sha256
    sub = ds.subset("valA", plan, paths=paths)
    src = tmp_path / "noisy-valA-same.jsonl"
    write_predictions(src, noisy_predictions(sub, ds.card))  # what det_with_runs ingested
    same = _ingest(roots, "noisy", "valA", src, replace=True)
    assert same.replaced and same.replaced_claims == []  # nothing a claim rests on went away
    assert load_run(roots.data, "noisy").predictions["valA"].sha256 == before
    assert [(s, old) for s, _, old in replacements(roots.data, "noisy")] == [("valA", before)]
    j = _judge(roots)
    assert j.verdict != "INVALID" and j.per_subset


def _build(roots, recipe_id):
    return build_run(
        BuildSpec(
            dataset="tiny",
            recipe_id=recipe_id,
            subsets=["valA", "valB"],
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )


def _same_recipe_twice(roots, tmp_path, *, build=("r1", "r2")):
    """Recipes r1 and r2 with identical content; the runs of those named in ``build`` exist."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    for rid in ("r1", "r2"):
        save_recipe(
            paths,
            Recipe(
                recipe_id=rid,
                dataset="tiny",
                plan_id="fixed-v1",
                method="wbf",
                params={},
                members=[Member(run="perfect", weight=1.0), Member(run="noisy", weight=0.5)],
                created_at=CREATED_AT,
            ),
        )
    for rid in build:
        _build(roots, rid)
    return paths


def _assert_same_fused_bytes(roots):
    one, two = load_run(roots.data, "fuse-r1"), load_run(roots.data, "fuse-r2")
    assert all(one.predictions[s].sha256 == two.predictions[s].sha256 for s in ("valA", "valB"))


def test_a_fused_candidate_with_the_bytes_of_a_measured_fusion_may_be_claimed(roots, tmp_path):
    """A fused run is built from a recipe, not re-ingested; the reduced recipe after a failed
    admission has the same bytes as the variant an earlier ablation built. That variant was a
    baseline, never a candidate, so nothing was claimed on those bytes before."""
    paths = _same_recipe_twice(roots, tmp_path)
    _assert_same_fused_bytes(roots)
    _measure(roots, "perfect")
    _measure(roots, "fuse-r1")
    pr = _pr(candidate_run="fuse-r2")
    assert measured_elsewhere(_ledger(paths), pr, params_key(COCO_PARAMS), paths) == []
    create_prereg(paths, pr, _ledger(paths))
    _measure(roots, "fuse-r2")
    j = _judge(roots)
    assert j.per_subset and not any(r.startswith("measured_as_another_run") for r in j.reasons)


def test_a_recipe_that_was_a_candidate_cannot_be_claimed_again_under_a_new_id(roots, tmp_path):
    paths = _same_recipe_twice(roots, tmp_path)
    _assert_same_fused_bytes(roots)
    _measure(roots, "perfect")
    create_prereg(paths, _pr(prereg_id="first", candidate_run="fuse-r1"), _ledger(paths))
    _measure(roots, "fuse-r1")
    with pytest.raises(ValidationFailed, match="^already_measured: ") as seen:
        create_prereg(paths, _pr(prereg_id="again", candidate_run="fuse-r2"), _ledger(paths))
    assert "valA (as fuse-r1)" in str(seen.value) and "valB (as fuse-r1)" in str(seen.value)
    assert list_preregs(paths) == ["first"]


def test_a_second_claim_on_one_recipe_is_invalid_when_its_run_is_built_afterwards(roots, tmp_path):
    """The claim-time check has nothing to compare while the second run does not exist."""
    paths = _same_recipe_twice(roots, tmp_path, build=("r1",))
    _measure(roots, "perfect")
    create_prereg(paths, _pr(prereg_id="first", candidate_run="fuse-r1"), _ledger(paths))
    create_prereg(paths, _pr(prereg_id="again", candidate_run="fuse-r2"), _ledger(paths))
    _measure(roots, "fuse-r1")
    _build(roots, "r2")
    _assert_same_fused_bytes(roots)
    _measure(roots, "fuse-r2")
    j = _judge(roots, "again")
    assert j.verdict == "INVALID" and j.per_subset == {}
    assert j.reasons == [
        "measured_as_another_run: valA as fuse-r1",
        "measured_as_another_run: valB as fuse-r1",
    ]
    first = _judge(roots, "first")  # the run measured first saw nothing it had not committed to
    assert first.verdict != "INVALID" and first.per_subset


def test_a_claim_written_later_for_the_measured_twin_does_not_reach_back(roots, tmp_path):
    """Whether the twin was a candidate is asked as of the candidate's own first reading: a
    claim that names the twin afterwards cannot turn a judgement already made into INVALID."""
    paths = _same_recipe_twice(roots, tmp_path)
    _measure(roots, "perfect")
    _measure(roots, "fuse-r1")
    create_prereg(paths, _pr(candidate_run="fuse-r2"), _ledger(paths))
    _measure(roots, "fuse-r2")
    assert _judge(roots).verdict != "INVALID"
    time.sleep(0.01)  # the late claim must be stamped strictly after fuse-r2's reading
    _hand_write(paths, _pr(prereg_id="late", candidate_run="fuse-r1"))
    again = _judge(roots)
    assert again.verdict != "INVALID" and again.per_subset


def test_registered_claims_are_the_logged_ones_and_the_cells_they_claim(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    pk = params_key(COCO_PARAMS)
    assert registered_claims(paths) == [] and claimed_cells(paths, "coco_map", pk) == {}
    create_prereg(paths, _pr(prereg_id="p1", candidate_run="noisy"), _ledger(paths))
    first = prereg_time(paths, "p1")
    time.sleep(0.01)
    create_prereg(paths, _pr(prereg_id="p2", candidate_run="noisy"), _ledger(paths))
    only_a = _pr(prereg_id="p3", candidate_run="other", subsets=["valA"], min_bases=1)
    create_prereg(paths, only_a, _ledger(paths))
    orphan = paths.prereg_dir / "never-logged.yaml"  # a yaml with no log row is not a claim
    orphan.write_bytes((paths.prereg_dir / "p1.yaml").read_bytes())
    assert [(pr.prereg_id, ts) for pr, ts in registered_claims(paths)] == [
        ("p1", first),
        ("p2", prereg_time(paths, "p2")),
        ("p3", prereg_time(paths, "p3")),
    ]
    assert claimed_cells(paths, "coco_map", pk) == {
        ("noisy", "valA"): first,  # the earliest claim that names the run there
        ("noisy", "valB"): first,
        ("other", "valA"): prereg_time(paths, "p3"),
    }
    assert claimed_cells(paths, "coco_map", "iou=50,max_dets=100") == {}  # other params
    assert claimed_cells(paths, "accuracy", pk) == {}  # another metric


def test_a_registered_claim_that_is_gone_or_edited_fails_the_rules_that_read_it(roots, tmp_path):
    """Skipping it would let anyone switch a rule off by deleting or rewriting the claim."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(prereg_id="p1"), _ledger(paths))
    path = paths.prereg_dir / "p1.yaml"
    kept = path.read_bytes()
    path.write_bytes(kept.replace(b"candidate_run: noisy", b"candidate_run: nobody"))
    with pytest.raises(IntegrityError, match="^mismatch: .*'p1'") as edited:
        registered_claims(paths)
    assert edited.value.fields == {"prereg": "p1"}
    path.unlink()
    with pytest.raises(ValidationFailed, match="^not_found: .*'p1'.*yaml is gone") as gone:
        registered_claims(paths)
    assert gone.value.fields == {"prereg": "p1"}
    path.write_bytes(kept)
    assert [pr.prereg_id for pr, _ in registered_claims(paths)] == ["p1"]


def test_the_same_recipe_may_be_claimed_under_a_new_id_in_a_cell_nobody_claimed(roots, tmp_path):
    """`fuse ablate` names its claims after the recipe, so claims on other params (or another
    metric, or other bases) need a second recipe id. The first run was a candidate, but not in
    those cells: its readings there answered no claim, and both sets were written first."""
    paths = _same_recipe_twice(roots, tmp_path)
    loose = {"iou": "50"}
    only_a = {"subsets": ["valA"], "min_bases": 1}
    create_prereg(paths, _pr(prereg_id="first", candidate_run="fuse-r1", **only_a), _ledger(paths))
    other_params = _pr(prereg_id="other-params", candidate_run="fuse-r2", params=loose)
    create_prereg(paths, other_params, _ledger(paths))
    other_base = _pr(prereg_id="other-base", candidate_run="fuse-r2", subsets=["valB"], min_bases=1)
    create_prereg(paths, other_base, _ledger(paths))
    for run in ("perfect", "fuse-r1"):  # the first run is measured in every cell, as measure does
        _measure(roots, run)
        _measure(roots, run, params=loose)
    # the cell the first run was claimed in is the only one closed to its twin
    asked = _pr(candidate_run="fuse-r2")
    assert measured_elsewhere(_ledger(paths), asked, params_key(COCO_PARAMS), paths) == [
        "valA (as fuse-r1)"
    ]
    _measure(roots, "fuse-r2")
    _measure(roots, "fuse-r2", params=loose)
    for pid in ("other-params", "other-base"):
        j = _judge(roots, pid)
        assert j.verdict != "INVALID" and j.per_subset, pid


def test_judging_a_fused_candidate_without_a_twin_does_not_read_the_other_claims(roots, tmp_path):
    """One unreadable claim must not stop the judge of a claim it has nothing to do with."""
    paths = _same_recipe_twice(roots, tmp_path, build=("r1",))
    create_prereg(paths, _pr(candidate_run="fuse-r1"), _ledger(paths))
    create_prereg(paths, _pr(prereg_id="unrelated", candidate_run="elsewhere"), _ledger(paths))
    broken = paths.prereg_dir / "unrelated.yaml"
    broken.write_bytes(broken.read_bytes() + b"\n")
    with pytest.raises(IntegrityError):
        registered_claims(paths)
    _measure(roots, "perfect")
    _measure(roots, "fuse-r1")
    j = _judge(roots)
    assert j.verdict != "INVALID" and j.per_subset


def test_a_second_judgement_cannot_change_the_bootstrap(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    _judge(roots)  # resamples=30 seed=0
    for change in ({"seed": 1}, {"resamples": 31}):
        with pytest.raises(ValidationFailed, match="^already_judged: ") as seen:
            _judge(roots, **change)
        assert seen.value.fields == {"prereg": "p001"}
    ledger = paths.measure_dir / "judgements.jsonl"
    assert len(read_rows(ledger, Judgement)) == 1
    _judge(roots)
    assert len(read_rows(ledger, Judgement)) == 2


def test_a_ledger_that_already_holds_two_seeds_follows_the_first(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    first = _judge(roots)
    old = first.model_copy(update={"bootstrap": {"resamples": 30, "seed": 7}})
    append_row(paths.measure_dir / "judgements.jsonl", old)  # 0.18 allowed a second row like this
    _judge(roots)
    with pytest.raises(ValidationFailed, match="^already_judged: "):
        _judge(roots, seed=7)


def _attach(roots, run_id, subsets, *, purpose="custom"):
    with DatasetAccess.open(
        "tiny",
        "fixed-v1",
        subsets=set(subsets),
        purpose=purpose,
        run_id=run_id,
        data_root=roots.data,
        configs_root=roots.configs,
    ) as access:
        for s in subsets:
            list(access.iter(s))
    card = attach_receipts(load_run(roots.data, run_id), [access.receipt_id], data_root=roots.data)
    save_run(roots.data, card)


def test_a_run_that_read_a_claimed_subset_makes_the_judgement_invalid(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "perfect")
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "noisy")
    _attach(roots, "noisy", ["valA"])  # the candidate peeked at valA after being measured
    j = _judge(roots)
    assert j.verdict == "INVALID" and "contaminated:noisy/valA" in j.reasons
    assert j.provenance == "declared" and j.per_subset == {}
    _attach(roots, "perfect", ["valB"])  # the baseline too
    j = _judge(roots)
    assert j.reasons[:2] == ["contaminated:noisy/valA", "contaminated:perfect/valB"]


def test_a_train_receipt_grades_the_judgement(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    _attach(roots, "noisy", ["train"], purpose="train")
    _measure(roots, "perfect")
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "noisy")
    j = _judge(roots)
    assert j.verdict in ("PASS", "FAIL") and j.provenance == "receipt"
    assert not any(r.startswith("contaminated") for r in j.reasons)


def test_replacing_a_measured_file_a_claim_names_is_reported_at_once(roots, tmp_path):
    """The moment to say so is the replacement: the old file can still be put back then."""
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    create_prereg(paths, _pr(prereg_id="only-b", subsets=["valB"], min_bases=1), _ledger(paths))
    # claimed, never measured: a correction, nothing is lost
    assert _replace(roots, tmp_path, ds, plan, paths, "noisy", "valB").replaced_claims == []
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    time.sleep(0.01)  # the replacements must be stamped strictly after the readings
    judged = load_run(roots.data, "noisy").predictions["valA"].sha256
    candidate = _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA")
    assert candidate.replaced and candidate.replaced_claims == ["p001"]  # only-b is about valB
    baseline = _replace(roots, tmp_path, ds, plan, paths, "perfect", "valB", seed=98)
    assert baseline.replaced_claims == ["only-b", "p001"]  # a baseline's measured file counts too
    # what was reported is what the judge records
    assert _judge(roots).reasons == [
        "prediction_replaced: noisy/valA",
        "prediction_replaced: perfect/valB",
    ]
    assert _judge(roots, "only-b").reasons == ["prediction_replaced: perfect/valB"]
    # putting the judged file back takes nothing measured away: the new one never was
    sub = ds.subset("valA", plan, paths=paths)
    src = tmp_path / "noisy-valA-back.jsonl"
    write_predictions(src, noisy_predictions(sub, ds.card))
    back = _ingest(roots, "noisy", "valA", src, replace=True)
    assert back.sha256 == judged and back.replaced_claims == []


def test_a_replaced_file_no_claim_names_is_not_reported(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _measure(roots, "noisy")
    assert _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA").replaced_claims == []
    # a claim on another metric names the run, but no reading of that metric rests on the file
    _hand_write(paths, _pr(prereg_id="other-metric", metric="accuracy", subsets=["valB"]))
    assert _replace(roots, tmp_path, ds, plan, paths, "noisy", "valB").replaced_claims == []


def test_a_claim_on_a_metric_this_command_does_not_know_is_read_as_written(roots, tmp_path):
    """`eval ingest` may run without the plugin a claim's metric came from: the claim's params
    are taken as the yaml holds them instead of failing a command that only replaces a file."""
    ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
    _hand_write(paths, _pr(prereg_id="plugin-claim", metric="not_registered_here", params={}))
    assert claim_params_key(_pr(metric="not_registered_here", params={"k": "1"})) == "k=1"
    assert claim_params_key(_pr(params={})) == params_key(COCO_PARAMS)  # normalised when known
    _measure(roots, "noisy")
    assert _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA").replaced_claims == []


def test_a_claim_that_asks_for_more_bases_than_it_names_is_refused(roots, tmp_path):
    """It could only ever FAIL, and once its candidate is measured no other claim can be
    written for those predictions."""
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    with pytest.raises(ValidationFailed, match="could never pass") as seen:
        create_prereg(paths, _pr(subsets=["valB"]), _ledger(paths))  # min_bases defaults to 2
    assert "min_bases 2" in str(seen.value) and "['valB']" in str(seen.value)
    assert list_preregs(paths) == []
    create_prereg(paths, _pr(subsets=["valB"], min_bases=1), _ledger(paths))
    assert list_preregs(paths) == ["p001"]


# C-3: a judgement row is bound to the claim text it was made under.

_NEW_KEYS = ("prereg_sha256", "t_min", "min_bases", "plan_id")


def _judged(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    _measure(roots, "perfect")
    _measure(roots, "noisy")
    return paths, _judge(roots)


def _rewrite_ledger(paths, *rows):
    """Replace judgements.jsonl with these rows (dicts, written as given, LF)."""
    text = "".join(json.dumps(row) + "\n" for row in rows)
    (paths.measure_dir / "judgements.jsonl").write_bytes(text.encode("utf-8"))


def _row_0180(j, **update):
    """The row as 0.18 wrote it: none of the four keys 1.0 added."""
    row = j.model_dump(mode="json", exclude=set(_NEW_KEYS))
    return {**row, **update}


def test_a_judgement_records_the_claim_it_was_made_under(roots, tmp_path):
    paths, j = _judged(roots, tmp_path)
    assert j.prereg_sha256 == sha256_file(prereg_path(paths, "p001"))
    assert (j.t_min, j.min_bases) == (2.0, 2)
    assert j.plan_id == "fixed-v1"
    assert read_rows(paths.measure_dir / "judgements.jsonl", Judgement) == [j]


def test_a_judgement_with_no_readings_has_no_plan_id(roots, tmp_path):
    _, _, paths = det_with_runs(roots, tmp_path, n=40)
    create_prereg(paths, _pr(), _ledger(paths))
    j = _judge(roots)  # neither run measured
    assert j.verdict == "FAIL"
    assert j.plan_id is None
    assert j.prereg_sha256 == sha256_file(prereg_path(paths, "p001"))
    assert (j.t_min, j.min_bases) == (2.0, 2)


def test_a_row_written_before_1_0_still_counts(roots, tmp_path):
    paths, j = _judged(roots, tmp_path)
    row = _row_0180(j)
    assert not set(_NEW_KEYS) & set(row)
    _rewrite_ledger(paths, row)
    assert bound_judgements(paths) == ([Judgement.model_validate(row)], 0)


def test_a_row_made_under_another_claim_text_is_not_counted(roots, tmp_path):
    paths, j = _judged(roots, tmp_path)
    _rewrite_ledger(paths, j.model_copy(update={"prereg_sha256": "0" * 64}).model_dump(mode="json"))
    assert bound_judgements(paths) == ([], 1)


def test_a_row_of_a_claim_not_registered_here_is_not_counted(roots, tmp_path):
    paths, j = _judged(roots, tmp_path)
    _rewrite_ledger(paths, j.model_copy(update={"prereg_id": "elsewhere"}).model_dump(mode="json"))
    assert j.prereg_sha256 is not None
    assert bound_judgements(paths) == ([], 1)


def test_a_foreign_judgement_does_not_fix_the_bootstrap(roots, tmp_path):
    paths, j = _judged(roots, tmp_path)
    foreign = j.model_copy(
        update={"bootstrap": {"resamples": 1000, "seed": 7}, "prereg_sha256": "0" * 64}
    )
    _rewrite_ledger(paths, foreign.model_dump(mode="json"))
    again = _judge(roots, seed=0)
    assert again.bootstrap == {"resamples": 30, "seed": 0}


def test_a_row_written_before_1_0_still_fixes_the_bootstrap(roots, tmp_path):
    paths, j = _judged(roots, tmp_path)
    _rewrite_ledger(paths, _row_0180(j, bootstrap={"resamples": 1000, "seed": 7}))
    with pytest.raises(ValidationFailed, match="^already_judged:"):
        _judge(roots, seed=0)
