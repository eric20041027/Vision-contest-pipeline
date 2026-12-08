import pytest

from helpers import det_with_runs, noisy_predictions
from mlverify.core.errors import PlanMismatchError, ValidationFailed
from mlverify.fuse import ablate as ablate_module
from mlverify.fuse.ablate import (
    CANDIDATE_MEASURED,
    SINGLE_MEMBER,
    VARIANT_CONFLICT,
    AblateSpec,
    ablate_recipe,
    admit_id,
    variant_id,
)
from mlverify.fuse.build import RUN_BOUND_ELSEWHERE, BuildSpec, build_run
from mlverify.fuse.recipes import load_recipe, recipe_path, save_recipe
from mlverify.fuse.schema import Member, Recipe
from mlverify.measure.ingest import IngestSpec, ingest
from mlverify.measure.judge import JudgeSpec, judge_prereg
from mlverify.measure.ledger import ReadingsLedger
from mlverify.measure.measure import MeasureSpec, measure_run
from mlverify.measure.predictions import write_predictions
from mlverify.measure.prereg import list_preregs, load_prereg, measured_subsets, prereg_time
from mlverify.measure.runs import load_run, run_dir
from mlverify.measure.schema import PreRegistration

STAMP = "2026-09-05T00:00:00.000Z"


def _recipe(paths, rid="r1", members=(("perfect", 1.0), ("noisy", 0.5)), params=None):
    r = Recipe(
        recipe_id=rid,
        dataset="tiny",
        plan_id="fixed-v1",
        method="wbf",
        params=params or {},
        members=[Member(run=a, weight=w) for a, w in members],
        created_at=STAMP,
    )
    save_recipe(paths, r)
    return r


def _ablate(roots, rid="r1", **kw):
    return ablate_recipe(
        AblateSpec(
            dataset="tiny", recipe_id=rid, data_root=roots.data, configs_root=roots.configs, **kw
        )
    )


def test_ids():
    assert variant_id("r1", "perfect") == "r1-minus-perfect"
    assert admit_id("r1", "perfect") == "r1-admit-perfect"


def test_ablate_writes_variants_runs_and_admission_claims(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths, params={"iou": "0.5"})
    res = _ablate(roots, preregister=True, metric="coco_map")
    assert res.variants == ["r1-minus-perfect", "r1-minus-noisy"]
    assert res.runs == ["fuse-r1", "fuse-r1-minus-perfect", "fuse-r1-minus-noisy"]
    assert res.preregs == ["r1-admit-perfect", "r1-admit-noisy"]
    assert res.built == 6 and res.cached == 0
    minus = load_recipe(paths, "r1-minus-perfect")
    assert [(m.run, m.weight) for m in minus.members] == [("noisy", 0.5)]
    assert minus.params == {"iou": "0.5"} and minus.method == "wbf" and minus.plan_id == "fixed-v1"
    for rid in res.runs:
        card = load_run(roots.data, rid)
        assert set(card.predictions) == {"valA", "valB"} and card.trained_on == ["train"]
    pr = load_prereg(paths, "r1-admit-noisy")
    assert pr.baseline_run == "fuse-r1-minus-noisy" and pr.candidate_run == "fuse-r1"
    assert pr.component == "noisy" and pr.component_class == "model" and pr.metric == "coco_map"
    assert pr.subsets == ["valA", "valB"] and pr.t_min == 2.0 and pr.min_bases == 2
    assert pr.params == {"iou": "50:95", "max_dets": "100"}  # the metric's effective params
    assert "noisy" in pr.claim and "r1" in pr.claim
    assert prereg_time(paths, "r1-admit-noisy") is not None


def test_ablate_reuses_identical_variants_and_is_cached(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    first = _ablate(roots)
    assert first.preregs == [] and first.built == 6
    again = _ablate(roots)
    assert again.built == 0 and again.cached == 6 and again.variants == first.variants
    assert list_preregs(paths) == []


def test_ablate_variant_conflict_writes_nothing(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    _recipe(paths, rid="r1-minus-noisy", members=(("perfect", 0.7),))  # same id, other weight
    with pytest.raises(ValidationFailed, match=VARIANT_CONFLICT) as ei:
        _ablate(roots)
    assert ei.value.fields == {"recipe": "r1-minus-noisy"}
    assert not recipe_path(paths, "r1-minus-perfect").exists()
    assert not run_dir(roots.data, "fuse-r1").exists()


def test_ablate_refuses_single_member_and_orphan_run(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths, rid="solo", members=(("perfect", 1.0),))
    with pytest.raises(ValidationFailed, match=SINGLE_MEMBER):
        _ablate(roots, rid="solo")
    _recipe(paths)
    _recipe(paths, rid="other", members=(("noisy", 1.0),))
    build_run(
        BuildSpec(
            dataset="tiny",
            recipe_id="other",
            run_id="fuse-r1-minus-perfect",
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    with pytest.raises(ValidationFailed, match=RUN_BOUND_ELSEWHERE) as ei:
        _ablate(roots)
    assert ei.value.fields == {"run": "fuse-r1-minus-perfect"}
    assert not recipe_path(paths, "r1-minus-perfect").exists()


def test_ablate_refuses_a_measured_candidate_before_writing(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    build_run(
        BuildSpec(dataset="tiny", recipe_id="r1", data_root=roots.data, configs_root=roots.configs)
    )
    measure_run(
        MeasureSpec(
            run_id="fuse-r1", metrics=["coco_map"], data_root=roots.data, configs_root=roots.configs
        )
    )
    with pytest.raises(ValidationFailed, match=CANDIDATE_MEASURED) as ei:
        _ablate(roots, preregister=True, metric="coco_map")
    assert ei.value.fields == {"run": "fuse-r1"}
    assert not recipe_path(paths, "r1-minus-perfect").exists() and list_preregs(paths) == []
    # without --preregister the same ablation is fine: variants are just runs
    res = _ablate(roots)
    assert res.preregs == [] and len(res.runs) == 3


def test_ablate_preregister_checks(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    with pytest.raises(ValidationFailed, match="--metric"):
        _ablate(roots, preregister=True)
    with pytest.raises(ValidationFailed, match="not applicable"):
        _ablate(roots, preregister=True, metric="macro_auc")
    with pytest.raises(ValidationFailed, match="bases"):
        _ablate(roots, preregister=True, metric="coco_map", bases=["valA", "holdout"])
    assert list_preregs(paths) == [] and not run_dir(roots.data, "fuse-r1").exists()
    res = _ablate(roots, preregister=True, metric="coco_map", build=False)
    assert res.runs == [] and res.built == 0 and len(res.preregs) == 2
    assert not run_dir(roots.data, "fuse-r1").exists()
    with pytest.raises(ValidationFailed, match="already exists") as ei:
        _ablate(roots, preregister=True, metric="coco_map")
    assert ei.value.fields == {"prereg": "r1-admit-perfect"}


def test_ablate_preregister_rejects_duplicate_bases_before_writing(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    with pytest.raises(ValidationFailed, match="duplicate"):
        _ablate(roots, preregister=True, metric="coco_map", bases=["valA", "valA"])
    assert not recipe_path(paths, "r1-minus-perfect").exists()
    assert not run_dir(roots.data, "fuse-r1").exists()
    assert list_preregs(paths) == []


def test_ablate_preregister_rejects_empty_bases_before_writing(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    with pytest.raises(ValidationFailed, match="--bases"):
        _ablate(roots, preregister=True, metric="coco_map", bases=[])
    assert not recipe_path(paths, "r1-minus-perfect").exists()
    assert not run_dir(roots.data, "fuse-r1").exists()
    assert list_preregs(paths) == []


def test_ablate_preregister_rejects_unknown_base_even_without_build(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    with pytest.raises(PlanMismatchError):
        _ablate(roots, preregister=True, metric="coco_map", build=False, bases=["nope"])
    assert not recipe_path(paths, "r1-minus-perfect").exists()
    assert not run_dir(roots.data, "fuse-r1").exists()
    assert list_preregs(paths) == []


def test_measured_subsets_is_public(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    measure_run(
        MeasureSpec(
            run_id="noisy", metrics=["coco_map"], data_root=roots.data, configs_root=roots.configs
        )
    )
    pr = PreRegistration(
        prereg_id="x",
        claim="c",
        component="k",
        component_class="model",
        baseline_run="perfect",
        candidate_run="noisy",
        metric="coco_map",
        params={"iou": "50:95", "max_dets": "100"},
        subsets=["valA", "valB"],
        created_at=STAMP,
    )
    ledger = ReadingsLedger(paths.measure_dir / "readings.jsonl")
    assert measured_subsets(ledger, pr, "iou=50:95,max_dets=100") == ["valA", "valB"]


def _measure(roots, *runs):
    for run in runs:
        measure_run(
            MeasureSpec(
                run_id=run, metrics=["coco_map"], data_root=roots.data, configs_root=roots.configs
            )
        )


def _third_member(roots, tmp_path, ds, plan, paths):
    """A third run, ``third``: another seed of the noisy maker, on both bases."""
    for subset in ("valA", "valB"):
        src = tmp_path / f"third-{subset}.jsonl"
        sub = ds.subset(subset, plan, paths=paths)
        write_predictions(src, noisy_predictions(sub, ds.card, seed=7))
        ingest(
            IngestSpec(
                run_id="third",
                dataset="tiny",
                plan_id="fixed-v1",
                subset=subset,
                format="jsonl",
                src=src,
                trained_on=["train"],
                data_root=roots.data,
                configs_root=roots.configs,
            )
        )


def _same_bytes(roots, one, two):
    a, b = load_run(roots.data, one), load_run(roots.data, two)
    return all(a.predictions[s].sha256 == b.predictions[s].sha256 for s in ("valA", "valB"))


def test_the_reduced_recipe_after_a_member_is_dropped_can_be_ablated_and_judged(roots, tmp_path):
    """The loop the docs give for a member that failed admission: drop it, write the reduced
    recipe under a new id, ablate again. The reduced recipe has the bytes of a variant the first
    ablation measured -- as a baseline, so nothing was ever claimed on them."""
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _third_member(roots, tmp_path, ds, plan, paths)
    _recipe(paths, members=(("perfect", 1.0), ("noisy", 0.5), ("third", 0.5)))
    first = _ablate(roots, preregister=True, metric="coco_map")
    _measure(roots, *first.runs)
    _recipe(paths, rid="r2", members=(("perfect", 1.0), ("noisy", 0.5)))
    res = _ablate(roots, rid="r2", preregister=True, metric="coco_map")
    assert res.preregs == ["r2-admit-perfect", "r2-admit-noisy"]
    assert _same_bytes(roots, "fuse-r2", "fuse-r1-minus-third")
    _measure(roots, *res.runs)
    j = judge_prereg(
        JudgeSpec(
            dataset="tiny",
            prereg_id="r2-admit-noisy",
            resamples=30,
            seed=0,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    assert j.verdict != "INVALID" and j.per_subset


def test_the_same_recipe_under_a_new_id_cannot_be_claimed_again(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    _ablate(roots, preregister=True, metric="coco_map")
    _measure(roots, "fuse-r1")
    # the candidate already built: refused before anything is written
    _recipe(paths, rid="r1b")
    build_run(
        BuildSpec(dataset="tiny", recipe_id="r1b", data_root=roots.data, configs_root=roots.configs)
    )
    assert _same_bytes(roots, "fuse-r1b", "fuse-r1")
    with pytest.raises(ValidationFailed, match="^already_measured: ") as ei:
        _ablate(roots, rid="r1b", preregister=True, metric="coco_map")
    assert "valA (as fuse-r1)" in str(ei.value) and ei.value.fields == {"run": "fuse-r1b"}
    assert "--bases" in str(ei.value)  # the bases not listed can still be claimed
    assert not recipe_path(paths, "r1b-minus-perfect").exists()
    # the candidate built by this very command: its bytes exist only after the builds, so the
    # variants are written, but no claim is
    _recipe(paths, rid="r1c")
    with pytest.raises(ValidationFailed, match="^already_measured: "):
        _ablate(roots, rid="r1c", preregister=True, metric="coco_map")
    assert recipe_path(paths, "r1c-minus-perfect").exists()
    assert list_preregs(paths) == ["r1-admit-noisy", "r1-admit-perfect"]


def _change_noisy(roots, tmp_path, ds, plan, paths, subset="valA"):
    """Re-ingest member ``noisy`` on one subset with other predictions."""
    src = tmp_path / f"noisy-changed-{subset}.jsonl"
    sub = ds.subset(subset, plan, paths=paths)
    write_predictions(src, noisy_predictions(sub, ds.card, seed=99, flip=0.6))
    ingest(
        IngestSpec(
            run_id="noisy",
            dataset="tiny",
            plan_id="fixed-v1",
            subset=subset,
            format="jsonl",
            src=src,
            replace=True,
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )


def test_ablate_with_replace_asks_about_the_bytes_it_builds_not_the_ones_it_replaces(
    roots, tmp_path
):
    """The run of the second recipe was built before a member changed; rebuilt, it holds bytes
    nobody measured. Asking before the build would refuse it for the bytes it is about to lose."""
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    first = _ablate(roots, preregister=True, metric="coco_map")
    _measure(roots, *first.runs)
    _recipe(paths, rid="r2")
    build_run(
        BuildSpec(dataset="tiny", recipe_id="r2", data_root=roots.data, configs_root=roots.configs)
    )
    assert _same_bytes(roots, "fuse-r2", "fuse-r1")
    for subset in ("valA", "valB"):
        _change_noisy(roots, tmp_path, ds, plan, paths, subset)
    res = _ablate(roots, rid="r2", replace=True, preregister=True, metric="coco_map")
    assert res.preregs == ["r2-admit-perfect", "r2-admit-noisy"]
    assert not _same_bytes(roots, "fuse-r2", "fuse-r1")


def test_a_failure_after_a_build_still_names_the_claims_whose_predictions_it_replaced(
    roots, tmp_path, monkeypatch
):
    """A failed command prints no lines, so the VERDICT of the failure has to carry them."""
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    first = _ablate(roots, preregister=True, metric="coco_map")
    _measure(roots, *first.runs)
    _change_noisy(roots, tmp_path, ds, plan, paths)
    real = ablate_module.build_run

    def only_the_full_recipe_builds(spec):
        if spec.recipe_id != "r1":
            raise ValidationFailed("boom")
        return real(spec)

    monkeypatch.setattr(ablate_module, "build_run", only_the_full_recipe_builds)
    with pytest.raises(ValidationFailed, match="boom") as ei:
        _ablate(roots, replace=True)
    assert ei.value.fields == {"prediction_replaced": "r1-admit-noisy,r1-admit-perfect"}


def test_ablate_refuses_more_min_bases_than_bases_before_writing(roots, tmp_path):
    ds, plan, paths = det_with_runs(roots, tmp_path)
    _recipe(paths)
    with pytest.raises(ValidationFailed, match="--min-bases 2 is larger"):
        _ablate(roots, preregister=True, metric="coco_map", bases=["valA"])
    assert not recipe_path(paths, "r1-minus-perfect").exists() and list_preregs(paths) == []
    res = _ablate(roots, preregister=True, metric="coco_map", bases=["valA"], min_bases=1)
    assert load_prereg(paths, res.preregs[0]).subsets == ["valA"]
