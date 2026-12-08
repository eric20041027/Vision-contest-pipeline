"""Read a contest's records into one snapshot, touching nothing (no directory, no file, no lock).

Every read checks that the file or directory exists first: an absent thing is an empty one.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from mlverify.backup.ledger import BackupLedger
from mlverify.core.config import load_yaml_model
from mlverify.core.errors import PlanMismatchError, RegistryError, ValidationFailed
from mlverify.core.paths import DatasetPaths
from mlverify.core.time import stamp
from mlverify.data.schema import DatasetCard
from mlverify.data.split import SplitPlan, load_plan
from mlverify.fuse.build import load_record, record_path
from mlverify.fuse.schema import FuseRecord
from mlverify.gates.model import TestSide
from mlverify.measure.anchors import load_anchors
from mlverify.measure.ledger import READINGS_LEDGER, ReadingsLedger
from mlverify.measure.metrics import effective_params, get_metric, params_key
from mlverify.measure.plugins import load_plugins
from mlverify.measure.prereg import list_preregs, load_prereg, prereg_time
from mlverify.measure.report import runs_for
from mlverify.measure.runs import replacements
from mlverify.measure.schema import Anchor, Judgement, PreRegistration, RunCard
from mlverify.submit.gate import latest_judgements
from mlverify.submit.location import read_only
from mlverify.submit.profile import load_profile
from mlverify.submit.schema import PlatformProfile

NOT_ADOPTED = "not_adopted:"


@dataclass(frozen=True)
class GateInputs:
    dataset: str
    has_audit: bool
    has_audit_groups: bool
    plan: SplitPlan | None
    runs: tuple[RunCard, ...]  # this dataset, plan P, sorted
    unreadable_runs: int
    readings: ReadingsLedger  # the whole dataset ledger
    anchors: Mapping[str, Anchor]
    # the claims of plan P: every claim but those whose latest judgement cites readings, all of
    # them on another plan (``_off_plan``)
    preregs: tuple[PreRegistration, ...]
    prereg_params: Mapping[str, str]  # prereg_id -> params key, for every claim
    judgements: Mapping[str, Judgement]  # the latest judgement of each claim in ``preregs``
    test: TestSide | None
    unreadable_profiles: int
    plugins: tuple[str, ...]
    now: str  # when the records were read (a stamp); the rules compare deadlines with it
    # run_id -> its fuse.json, for every run of `runs` that has one (what `submit stage` calls a
    # fusion); None when the file is there but does not load
    fuse_records: Mapping[str, FuseRecord | None]
    # prereg_id -> when the claim was first logged (binding from then on), for every claim of
    # ``preregs`` the log holds
    claimed_at: Mapping[str, str]
    # run_id -> the recorded replacements of its predictions
    # (``mlverify.measure.runs.replacements``: subset, ts, old sha256), for every run of `runs` a
    # claim names; None when its history.jsonl does not load (`eval judge` fails on it and writes
    # nothing)
    replacements: Mapping[str, tuple[tuple[str, str, str], ...] | None]


def _replacements(
    paths: DatasetPaths, runs: Sequence[RunCard], preregs: Sequence[PreRegistration]
) -> dict[str, tuple[tuple[str, str, str], ...] | None]:
    named = {run for pr in preregs for run in (pr.baseline_run, pr.candidate_run)}
    out: dict[str, tuple[tuple[str, str, str], ...] | None] = {}
    for card in runs:
        if card.run_id not in named:
            continue
        try:
            out[card.run_id] = tuple(replacements(paths.data_root, card.run_id))
        except (ValidationFailed, OSError):
            out[card.run_id] = None
    return out


def _fuse_records(paths: DatasetPaths, runs: Sequence[RunCard]) -> dict[str, FuseRecord | None]:
    out: dict[str, FuseRecord | None] = {}
    for card in runs:
        if not record_path(paths.data_root, card.run_id).is_file():
            continue
        try:
            out[card.run_id] = load_record(paths.data_root, card.run_id)
        except (ValidationFailed, OSError, UnicodeDecodeError):
            out[card.run_id] = None  # `submit stage` fails on it; `next` stages nothing
    return out


def _scan_profiles(paths: DatasetPaths) -> tuple[dict[str, PlatformProfile], int]:
    """Every readable submit.yaml whose eval_dataset is this dataset, and the unreadable count."""
    found: dict[str, PlatformProfile] = {}
    unreadable = 0
    datasets_dir = paths.configs_root / "datasets"
    if not datasets_dir.is_dir():
        return found, 0
    for yaml_path in sorted(datasets_dir.glob("*/submit.yaml")):
        name = yaml_path.parent.name
        try:
            profile, _ = load_profile(DatasetPaths(name, paths.data_root, paths.configs_root))
        except (ValidationFailed, OSError, UnicodeDecodeError):
            unreadable += 1
            continue
        if profile.eval_dataset == paths.name:
            found[name] = profile
    return found, unreadable


def _pick_test(
    paths: DatasetPaths, test: str | None, candidates: Mapping[str, PlatformProfile]
) -> tuple[str, PlatformProfile] | None:
    if test is not None:
        profile, _ = load_profile(DatasetPaths(test, paths.data_root, paths.configs_root))
        if profile.eval_dataset != paths.name:
            raise ValidationFailed(
                f"mismatch: test dataset {test!r} evaluates on {profile.eval_dataset!r}, "
                f"not {paths.name!r}"
            )
        return test, profile
    if len(candidates) > 1:
        raise ValidationFailed(
            f"ambiguous_test: {sorted(candidates)} all evaluate on {paths.name!r}; pass --test"
        )
    return next(iter(candidates.items())) if candidates else None


def _pick_plan(
    paths: DatasetPaths, plan_id: str | None, test_profile: PlatformProfile | None
) -> SplitPlan | None:
    if plan_id is not None:
        if not paths.plan_json(plan_id).is_file():
            raise ValidationFailed(
                f"not_found: split plan {plan_id!r} ({paths.plan_json(plan_id)})"
            )
        chosen: str | None = plan_id
    else:
        names = (
            sorted(p.stem for p in paths.splits_dir.glob("*.json") if ".unseal" not in p.name)
            if paths.splits_dir.is_dir()
            else []
        )
        if len(names) > 1 and test_profile is None:
            raise ValidationFailed(
                f"ambiguous_plan: {names} are all split plans of {paths.name!r}; pass --plan"
            )
        if len(names) > 1 and test_profile is not None:
            chosen = test_profile.plan_id
        else:
            chosen = names[0] if names else None
    if chosen is None:
        return None
    if test_profile is not None and chosen != test_profile.plan_id:
        raise ValidationFailed(
            f"mismatch: plan {chosen!r} is not the test profile's plan {test_profile.plan_id!r}"
        )
    try:
        return load_plan(paths, chosen)
    except PlanMismatchError as e:  # submit.yaml names a plan that was never written
        raise ValidationFailed(f"not_found: split plan {chosen!r}: {e}") from e


def _params_key(metric: str, params: Mapping[str, str], where: str) -> str:
    """The params key of ``metric``'s effective params; an unknown metric is the user's to fix
    (a typo, or a missing ``--plugin``), so a FAIL rather than the registry's ABORT."""
    try:
        found = get_metric(metric)
    except RegistryError as e:
        raise ValidationFailed(
            f"unknown_metric: {where} names metric {metric!r}; pass --plugin with the module "
            f"that registers it ({e})"
        ) from e
    return params_key(effective_params(found, dict(params)))


def _test_side(paths: DatasetPaths, name: str, profile: PlatformProfile) -> TestSide:
    paths_t = DatasetPaths(name, paths.data_root, paths.configs_root)
    try:
        ledger = read_only(paths_t, profile)
        adopt_needed = False
    except ValidationFailed as e:
        if not str(e).startswith(NOT_ADOPTED):
            raise
        ledger, adopt_needed = None, True
    return TestSide(
        name=name,
        profile=profile,
        ledger=ledger,
        adopt_needed=adopt_needed,
        backup=BackupLedger(paths_t.backup_log),
        sealed_params_key=_params_key(
            profile.metric, profile.metric_params, f"{name}'s submit.yaml"
        ),
    )


def _has_groups(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and len(data) > 0


def _off_plan(
    plan: SplitPlan | None, judgements: Mapping[str, Judgement], readings: ReadingsLedger
) -> set[str]:
    """The claims that belong to another plan than P: their latest judgement cites readings,
    and every one the ledger holds was taken on another plan (``eval judge`` refuses readings
    of two plans, ``mlverify.measure.judge._assert_one_plan``). A claim never judged, or judged on
    no reading the ledger holds, says nothing about its plan and stays."""
    if plan is None:
        return set()
    out: set[str] = set()
    for prereg_id, j in judgements.items():
        cited = (readings.by_id.get(rid) for rid in j.reading_ids)
        plans = {r.plan_id for r in cited if r is not None}
        if plans and plan.plan_id not in plans:
            out.add(prereg_id)
    return out


def _sorted_preregs(paths: DatasetPaths) -> tuple[PreRegistration, ...]:
    keyed = [
        (prereg_time(paths, pid) is None, prereg_time(paths, pid) or "", pid)
        for pid in list_preregs(paths)
    ]
    return tuple(load_prereg(paths, pid) for _, _, pid in sorted(keyed))


def load_inputs(
    paths: DatasetPaths,
    *,
    plan_id: str | None,
    test: str | None,
    plugins: Sequence[str] = (),
) -> GateInputs:
    """Everything the gate rules read, in one pass. Raises ``ValidationFailed`` for a missing
    card, an ambiguous, mismatched or missing plan or test dataset (``not_found:`` for a plan
    submit.yaml names that was never written), and an unknown metric in a claim or in
    submit.yaml (``unknown_metric:``)."""
    if not paths.card_yaml.is_file():
        raise ValidationFailed(f"not_found: dataset card not found: {paths.card_yaml}")
    load_yaml_model(paths.card_yaml, DatasetCard)
    candidates, unreadable_profiles = _scan_profiles(paths)
    picked = _pick_test(paths, test, candidates)
    plan = _pick_plan(paths, plan_id, picked[1] if picked else None)
    cards, bad_runs = runs_for(paths)
    runs = tuple(
        sorted(
            (c for c in cards if plan is not None and c.plan_id == plan.plan_id),
            key=lambda c: (c.created_at, c.run_id),
        )
    )
    loaded = tuple(load_plugins(list(plugins)))
    preregs = _sorted_preregs(paths)
    readings = ReadingsLedger(paths.measure_dir / READINGS_LEDGER)
    judgements = latest_judgements(paths)
    off = _off_plan(plan, judgements, readings)
    kept = tuple(pr for pr in preregs if pr.prereg_id not in off)
    logged = {pr.prereg_id: prereg_time(paths, pr.prereg_id) for pr in kept}
    audit_dir = paths.cache_dir / "audit"
    return GateInputs(
        dataset=paths.name,
        has_audit=(audit_dir / "summary.json").is_file(),
        has_audit_groups=_has_groups(audit_dir / "groups.json"),
        plan=plan,
        runs=runs,
        unreadable_runs=len(bad_runs),
        readings=readings,
        anchors=load_anchors(paths),
        preregs=kept,
        prereg_params={  # every claim, so an unknown metric fails as it did before
            pr.prereg_id: _params_key(pr.metric, pr.params, f"claim {pr.prereg_id!r}")
            for pr in preregs
        },
        judgements={k: j for k, j in judgements.items() if k not in off},
        test=_test_side(paths, *picked) if picked else None,
        unreadable_profiles=unreadable_profiles,
        plugins=loaded,
        now=stamp(),
        fuse_records=_fuse_records(paths, runs),
        claimed_at={pid: ts for pid, ts in logged.items() if ts is not None},
        replacements=_replacements(paths, runs, kept),
    )
