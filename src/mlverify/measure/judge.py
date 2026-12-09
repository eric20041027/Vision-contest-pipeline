"""mlverify eval judge: the decision (spec 6.2).

The pre-registered baseline and candidate, on every pre-registered subset, compared by a
paired bootstrap; a subset counts as a base only if the candidate is genuinely ahead on it
(``t >= t_min``); enough independent bases must agree; and a tuning-class component must also
clear sigma_p, the spread two equivalent eval sets put between the same run. Never max-of-N:
the two runs were named before the candidate was measured, and this module only ever reads
the pair the pre-registration names.

Three ways of reaching a PASS without earning it are refused as well:

- the candidate's predictions were measured under ANOTHER run id before the candidate's own
  first reading of those bytes (the same bytes ingested again under a fresh id, whether the
  peek came before or after the claim): INVALID ``measured_as_another_run``. For a fused
  candidate, built from a recipe rather than re-ingested, only a reading that answered a
  claim naming that other run as its candidate counts;
- after the claim became binding, either run's predictions on a claimed subset were replaced
  by other bytes, and the replaced bytes had a reading: INVALID ``prediction_replaced`` (the
  moment comes from ``history.jsonl``, so a replacement made before the claim only needs a
  re-measure, and one that wrote the same bytes back changes nothing);
- the same claim judged again on the same readings with another ``--resamples`` or ``--seed``
  than its FIRST judgement on them: refused with ``already_judged:``, nothing is appended.

The verdict is data, not a tool status: a claim that fails is a fact about the claim, so the
command still ends ``status=OK verdict=FAIL``. Only a structural problem -- a mangled file, a
plan that does not match, a metric no registry knows -- is an error.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from mlverify.core.errors import PlanMismatchError, ValidationFailed
from mlverify.core.paths import DatasetPaths, resolve_data_root
from mlverify.core.time import stamp
from mlverify.measure.ledger import (
    JUDGEMENTS_LEDGER,
    READINGS_LEDGER,
    ReadingsLedger,
    append_row,
)
from mlverify.measure.measure import load_context
from mlverify.measure.metrics import Metric, effective_params, get_metric, params_key
from mlverify.measure.predictions import predictions_by_id, read_predictions
from mlverify.measure.prereg import (
    bound_judgements,
    claim_shas,
    claimed_cells,
    load_prereg,
    prereg_time,
)
from mlverify.measure.provenance import ProvenanceInfo, provenance
from mlverify.measure.runs import (
    is_recorded_fusion,
    load_run,
    replacements,
    run_dir,
    verify_prediction,
)
from mlverify.measure.schema import (
    TUNING_CLASS,
    Judgement,
    PreRegistration,
    Reading,
    RunCard,
    SigmaRef,
    SubsetJudgement,
)
from mlverify.measure.sigma import latest_sigma
from mlverify.measure.stats import paired_bootstrap

# Task 12 ruling 0c: the caller name the data layer records when this command opens a sealed
# subset, exactly like `mlverify eval measure` records "mlverify eval measure".
CALLER = "mlverify eval judge"

# A difference with no spread at all is not infinite certainty, but no jsonl ledger can hold
# an inf (pydantic writes it as JSON null, which then fails to load back), so t saturates.
T_CAP = 1e9

# The reasons vocabulary, in one place: these strings are the machine-readable half of a
# judgement row, and anything reading judgements.jsonl matches on them.
CONTAMINATED = "contaminated"
MISSING_READINGS = "missing_readings"
MEASURED_BEFORE_PREREG = "measured_before_prereg"
TOO_FEW_BASES = "bases_positive"
NO_SIGMA = "no_sigma"
SIGMA_ZERO = "sigma_zero"
BELOW_SIGMA_P = "below_sigma_p"
MEASURED_AS_ANOTHER_RUN = "measured_as_another_run"
PREDICTION_REPLACED = "prediction_replaced"
# Not a judgement reason but the prefix of the refusal to re-judge with another bootstrap.
ALREADY_JUDGED = "already_judged"


class JudgeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str
    prereg_id: str
    # Same two guards as SigmaSpec: fewer than two draws leaves no spread to measure, and a
    # negative seed reaches numpy's default_rng raw (a bare ValueError, ABORT instead of FAIL).
    # The CLI wraps construction so both arrive as a FAIL the user can act on.
    resamples: int = Field(default=200, ge=2)
    seed: int = Field(default=0, ge=0)
    # Task 12 ruling 0c: a claim on a sealed subset is judgeable only with an explicit,
    # recorded unseal -- exactly like `eval measure`, and for the same reason (every read of a
    # sealed subset must be recorded, never silently bypassed).
    unseal: bool = False
    reason: str | None = None
    data_root: Path | None = None
    configs_root: Path | None = None


@dataclass
class _Reasons:
    """What the judgement records, and which of it forbids a PASS.

    Not every reason blocks: a sigma_p of exactly 0 makes the sigma_p condition vacuously
    true, so the row must say so without changing the verdict (ruling 0b).
    """

    all: list[str] = field(default_factory=list)
    blocking: list[str] = field(default_factory=list)

    def block(self, reason: str) -> None:
        self.all.append(reason)
        self.blocking.append(reason)

    def note(self, reason: str) -> None:
        self.all.append(reason)


def _latest(rows: list[Reading], run_id: str, subset: str, metric: str, pk: str) -> Reading | None:
    """This run's newest reading of one (subset, metric, params) cell, or ``None``."""
    hits = [
        r
        for r in rows
        if r.run_id == run_id
        and r.subset == subset
        and r.metric == metric
        and params_key(r.params) == pk
    ]
    return max(hits, key=lambda r: r.ts) if hits else None


def _t(delta: float, se: float, *, location: str | None = None) -> float:
    """spec 6.2 step 2, with inf spelled as the cap: no difference and no spread is t = 0.

    I1: a non-finite ``se`` means some resample's metric value was itself non-finite (no
    built-in metric does this, but a plugin's ``compute()`` can -- spec 2.1, 13.7). Falling
    through to the ``se == 0`` branch below would report +-T_CAP, "infinite certainty", on a
    subset whose bootstrap never produced a real answer at all -- silently turning a poisoned
    resample into a positive base.
    """
    if not math.isfinite(se):
        raise ValidationFailed(
            f"bootstrap se is not finite ({se!r}); a metric returned a non-finite value on "
            "some resample",
            location=location,
        )
    if se > 0:
        return delta / se
    return 0.0 if delta == 0 else (T_CAP if delta > 0 else -T_CAP)


def _pairs(
    rows: list[Reading], pr: PreRegistration, pk: str
) -> tuple[dict[str, tuple[Reading, Reading]], list[str]]:
    """spec 6.2 step 1: both runs' latest reading on every pre-registered subset.

    A subset that is missing either one is reported rather than quietly dropped -- judging a
    claim on the subsets that happen to have readings is exactly the selection this framework
    exists to prevent.
    """
    pairs: dict[str, tuple[Reading, Reading]] = {}
    missing: list[str] = []
    for subset in pr.subsets:
        a = _latest(rows, pr.baseline_run, subset, pr.metric, pk)
        b = _latest(rows, pr.candidate_run, subset, pr.metric, pk)
        if a is None or b is None:
            absent = [name for name, r in (("baseline", a), ("candidate", b)) if r is None]
            missing.append(f"{MISSING_READINGS}: {subset} {absent}")
            continue
        pairs[subset] = (a, b)
    return pairs, missing


def _assert_one_plan(pr: PreRegistration, pairs: dict[str, tuple[Reading, Reading]]) -> None:
    """Every reading must have been taken under the same plan. A subset name means different
    samples under each, so two plans would score one run's predictions against the other's
    samples -- and the arithmetic underneath would still produce a number."""
    plan_ids = sorted({r.plan_id for pair in pairs.values() for r in pair})
    if len(plan_ids) > 1:
        raise PlanMismatchError(
            f"pre-registration {pr.prereg_id!r} compares readings taken under different plans "
            f"{plan_ids}; a subset name means different samples under each"
        )


def _metric_version(
    pr: PreRegistration, pairs: dict[str, tuple[Reading, Reading]], metric: Metric
) -> str:
    """The metric implementation every reading in this judgement was taken with.

    Two of them is not a version to record but a comparison that should not be made: spec 7
    says a changed implementation bumps the version, so a baseline read by version 1 and a
    candidate by version 2 were scored by different code, and the delta between them is not a
    difference between the runs. ``metric_version`` is part of ``reading_id``, so both readings
    genuinely coexist in the ledger and ``_latest`` will happily pick one of each.

    With no readings at all (the missing_readings FAIL) nothing was measured, so the row
    records the version that WOULD have been used: the one the registry holds now.
    """
    versions = sorted({r.metric_version for pair in pairs.values() for r in pair})
    if len(versions) > 1:
        raise ValidationFailed(
            f"pre-registration {pr.prereg_id!r} compares readings taken with different "
            f"{pr.metric} versions {versions}; re-measure both runs before judging"
        )
    return versions[0] if versions else metric.version


def _assert_reading_matches_card(run_id: str, subset: str, reading: Reading, card: RunCard) -> None:
    """Minor 2: a reading is only as good as the predictions it was computed from.

    ``verify_prediction`` already checks the file on disk against the run card's CURRENT
    sha256; it never checks the card against a READING's own ``prediction_sha``. After
    ``ingest --replace``, the card moves on but a stored reading does not -- so without this,
    judging on a stale reading would silently mix its old baseline/candidate value with a
    fresh bootstrap over the NEW file.
    """
    entry = card.predictions.get(subset)
    if entry is None:  # only a hand-edited run.yaml can get here; keep it a located FAIL
        raise ValidationFailed(
            f"run {run_id!r} has no predictions for subset {subset!r} but a reading for it "
            f"exists; re-ingest and re-measure {run_id!r} before judging"
        )
    current = entry.sha256
    if reading.prediction_sha != current:
        raise ValidationFailed(
            f"reading {reading.reading_id[:12]} for {run_id!r}/{subset!r} was taken on "
            f"predictions {reading.prediction_sha[:12]}, but run {run_id!r} now has "
            f"{current[:12]} for {subset!r}; re-measure {run_id!r} before judging"
        )


def _per_subset(
    spec: JudgeSpec,
    pr: PreRegistration,
    pairs: dict[str, tuple[Reading, Reading]],
    metric: Metric,
    params: dict[str, str],
) -> dict[str, SubsetJudgement]:
    """spec 6.2 step 2: one paired bootstrap per subset, in the metric's own direction.

    ``sign`` is applied ONCE, here, so that every later comparison -- ``delta > 0``, ``t``,
    the sigma_p condition -- keeps its "positive means better" meaning for a lower-is-better
    metric (rmse, mae, log_loss) exactly as for a higher-is-better one (ruling 0).
    """
    card_b, dataset, plan, run_paths = load_context(
        pr.candidate_run, spec.data_root, spec.configs_root
    )
    card_a, _, _, _ = load_context(pr.baseline_run, spec.data_root, spec.configs_root)
    sign = 1.0 if metric.higher_is_better else -1.0
    out: dict[str, SubsetJudgement] = {}
    for subset, (a, b) in pairs.items():
        # Minor 2: catch a stale reading (post ``ingest --replace``) before spending any effort
        # re-reading the dataset or bootstrapping over files it was never actually taken from.
        _assert_reading_matches_card(pr.baseline_run, subset, a, card_a)
        _assert_reading_matches_card(pr.candidate_run, subset, b, card_b)
        # ruling 0c: threading unseal/reason here covers both the baseline's and the
        # candidate's predictions for this subset -- they share the one sample list.
        samples = dataset.subset(
            subset, plan, unseal=spec.unseal, reason=spec.reason, caller=CALLER, paths=run_paths
        )
        root = run_paths.data_root
        preds_a = predictions_by_id(read_predictions(verify_prediction(root, card_a, subset)))
        preds_b = predictions_by_id(read_predictions(verify_prediction(root, card_b, subset)))
        raw, se, _ = paired_bootstrap(
            samples,
            preds_a,
            preds_b,
            metric,
            dataset.card,
            params,
            resamples=spec.resamples,
            seed=spec.seed,
        )
        delta = sign * raw
        out[subset] = SubsetJudgement(
            baseline=a.value,
            candidate=b.value,
            delta=delta,
            se=se,
            t=_t(delta, se, location=subset),
            n=len(samples),
        )
    return out


def _sigma_condition(
    paths: DatasetPaths,
    pr: PreRegistration,
    plan_id: str,
    pk: str,
    per_subset: dict[str, SubsetJudgement],
    reasons: _Reasons,
) -> SigmaRef | None:
    """spec 6.2 steps 4-5 for a tuning-class component: the mean improvement must clear
    ``sigma_ratio`` x sigma_p, the spread two equivalent eval sets put between the same run.

    Without an estimate there is nothing to clear, so the claim cannot pass at all.
    """
    est = latest_sigma(paths, plan_id, pr.metric, pk, pr.sigma_method)
    if est is None:
        reasons.block(NO_SIGMA)
        return None
    if est.value == 0.0:
        # The condition is vacuously true. A row that only said PASS would hide that the bar
        # this claim cleared was no bar at all (ruling 0b).
        reasons.note(SIGMA_ZERO)
    mean_delta = float(np.mean([s.delta for s in per_subset.values()]))
    if mean_delta < pr.sigma_ratio * est.value:
        reasons.block(
            f"{BELOW_SIGMA_P}: mean delta {mean_delta!r} < sigma_ratio {pr.sigma_ratio} "
            f"x sigma_p {est.value!r}"
        )
    return SigmaRef(method=est.method, value=est.value, estimate_id=est.estimate_id)


def _append_judgement(path: Path, judgement: Judgement) -> None:
    """I1: the same discipline ``ReadingsLedger.append`` gives ``readings.jsonl``, for
    ``judgements.jsonl``. ``_t`` already refuses a non-finite ``se`` at the point one subset's
    judgement is built, so the common case (a plugin metric returning nan on a resample) never
    reaches here at all -- this is the backstop for every other numeric field of the row, and
    for a judgement built by hand rather than through ``judge_prereg``. pydantic writes nan/inf
    as JSON null, and an append-only ledger can never drop a row once it is in.
    """
    bad: list[str] = []
    for subset, s in judgement.per_subset.items():
        for field_name in ("baseline", "candidate", "delta", "se", "t"):
            value = getattr(s, field_name)
            if not math.isfinite(value):
                bad.append(f"per_subset[{subset!r}].{field_name}={value!r}")
    if judgement.sigma_p is not None and not math.isfinite(judgement.sigma_p.value):
        bad.append(f"sigma_p.value={judgement.sigma_p.value!r}")
    if bad:
        raise ValidationFailed(
            f"judgement {judgement.prereg_id!r} has non-finite fields {bad}; refusing to append it"
        )
    append_row(path, judgement)


def _same_cell(r: Reading, subset: str, metric: str, pk: str) -> bool:
    return r.subset == subset and r.metric == metric and params_key(r.params) == pk


def _measured_as_another_run(
    rows: list[Reading],
    pr: PreRegistration,
    pk: str,
    pairs: dict[str, tuple[Reading, Reading]],
    paths: DatasetPaths,
) -> list[str]:
    """Claimed subsets whose candidate bytes another run id was measured on BEFORE the
    candidate's own first reading of those bytes (ruling 2, bounded per Task 10 ruling A).

    ``create_prereg`` asks the same question, but only of a candidate that exists by then; a
    claim written for a run id that is ingested afterwards reaches the judge unasked. The bound
    is the candidate's first reading, not the claim: peeking under a scratch run id after the
    claim was written is still an answer seen before the candidate was measured, while a twin
    measured after the candidate saw nothing the candidate had not already committed to.

    For a fused candidate a twin's reading counts only when it answered a claim (ruling B,
    narrowed 2026-11-25): the twin is the candidate of a registered claim on this metric, these
    params and that subset (``claimed_cells``). A fused run is built from a recipe, and a
    reduced recipe after a failed admission has exactly the bytes of the variant an earlier
    ablation built -- a baseline, never claimed on. The same recipe claimed again under a new
    id has a twin that was. That claim must have been binding by the time the candidate was
    first measured, so one written afterwards cannot reach back into a judgement already made.
    The claims are read only when there is a twin to ask about.
    """
    twins: list[tuple[str, str, str]] = []  # subset, other run, the candidate's first reading
    for subset, (_, b) in pairs.items():
        own = [
            r.ts
            for r in rows
            if r.run_id == pr.candidate_run
            and _same_cell(r, subset, pr.metric, pk)
            and r.prediction_sha == b.prediction_sha
        ]
        first = min(own)  # b itself is one of them
        twins += [
            (subset, r.run_id, first)
            for r in rows
            if r.run_id != pr.candidate_run
            and _same_cell(r, subset, pr.metric, pk)
            and r.prediction_sha == b.prediction_sha
            and r.ts < first
        ]
    if twins and _is_recorded_fusion(paths.data_root, pr.candidate_run):
        claimed = claimed_cells(paths, pr.metric, pk)
        twins = [t for t in twins if claimed.get((t[1], t[0]), t[2]) < t[2]]
    return sorted({f"{subset} as {run}" for subset, run, _ in twins})


def _is_recorded_fusion(data_root: Path, run_id: str) -> bool:
    return (run_dir(data_root, run_id) / "run.yaml").is_file() and is_recorded_fusion(
        data_root, load_run(data_root, run_id)
    )


def replaced_field(cells: Mapping[str, Sequence[str]]) -> str:
    """The value of a VERDICT's ``prediction_replaced=``: the claims that had readings on the
    replaced predictions, over every ``<run>/<subset>`` of ``cells``, comma-joined."""
    return ",".join(sorted({claim for found in cells.values() for claim in found}))


def measured_shas(
    rows: Iterable[Reading], run_id: str, subset: str, metric: str, pk: str
) -> set[str]:
    """The prediction files of ``run_id`` that have a reading in this cell, as sha256s."""
    return {
        r.prediction_sha for r in rows if r.run_id == run_id and _same_cell(r, subset, metric, pk)
    }


def replaced_shas(
    events: Iterable[tuple[str, str, str]],
    subset: str,
    current: str | None,
    measured: Collection[str],
    logged_at: str,
) -> list[str]:
    """The MEASURED files of one run's ``subset`` that were replaced by other bytes after the
    claim became binding (ruling 1, narrowed per Task 10 ruling C): distinct sha256s, in event
    order. Empty means nothing the judge would call ``prediction_replaced`` there.

    A replacement counts when it happened at or after the claim (``logged_at``), the file it
    replaced differs from the run's ``current`` one, and the run has a reading taken on that
    replaced file (``measured``, from ``measured_shas``). A replacement before the claim, one
    of bytes nobody measured, or one that wrote the same bytes back is a legitimate correction:
    the stale-reading check asks for a re-measure, or nothing at all.

    ``events`` is the run's ``mlverify.measure.runs.replacements``. Pure, so that `mlverify next`
    asks the question the judge asks instead of a copy of it.
    """
    found: list[str] = []
    for event_subset, ts, old in events:
        if event_subset != subset or ts < logged_at or old == current:
            continue
        if old in measured and old not in found:
            found.append(old)
    return found


def _replaced_after_measuring(
    data_root: Path, rows: list[Reading], pr: PreRegistration, pk: str, logged_at: str
) -> list[str]:
    """``<run>/<subset>`` cells with a measured file replaced after the claim (``replaced_shas``
    says which replacements count)."""
    found: set[str] = set()
    for run in (pr.baseline_run, pr.candidate_run):
        if not (run_dir(data_root, run) / "run.yaml").is_file():
            continue  # no run, no replacement to consider
        events = replacements(data_root, run)
        if not events:
            continue
        card = load_run(data_root, run)
        for subset in pr.subsets:
            entry = card.predictions.get(subset)
            current = entry.sha256 if entry is not None else None
            measured = measured_shas(rows, run, subset, pr.metric, pk)
            if replaced_shas(events, subset, current, measured, logged_at):
                found.add(f"{run}/{subset}")
    return sorted(found)


def _assert_same_bootstrap(
    prior: list[Judgement], prereg_id: str, reading_ids: list[str], bootstrap: dict[str, int]
) -> None:
    """The same claim on the same readings is judged with the bootstrap it was FIRST judged
    with (ruling 3): another seed until a PASS comes up is max-of-N over resamples. The first,
    not any, judgement decides, so a 0.18 ledger that already holds two seeds can be re-judged.
    """
    if not reading_ids:
        return
    key = sorted(reading_ids)
    first = next(
        (j for j in prior if j.prereg_id == prereg_id and sorted(j.reading_ids) == key), None
    )
    if first is None or first.bootstrap == bootstrap:
        return
    r, s = first.bootstrap.get("resamples"), first.bootstrap.get("seed")
    raise ValidationFailed(
        f"{ALREADY_JUDGED}: pre-registration {prereg_id!r} was first judged on these readings "
        f"with --resamples {r} --seed {s}; judge it again with the same values",
        fields={"prereg": prereg_id},
    )


def _run_provenance(root: Path, run_id: str, configs_root: Path | None) -> ProvenanceInfo:
    """A run's provenance, or the ungraded default when it has no run.yaml at all.

    A pre-registration may legitimately name a baseline or candidate that has not been created
    yet -- 3-11 already has ``mlverify eval report`` print a judgement with no readings for exactly
    that run -- so the contamination check must not abort the judge before ``_pairs`` gets the
    chance to report ``missing_readings`` on its own. A run that DOES exist but is a broken
    fusion still fails fast: that raise comes from inside ``provenance`` itself, reached only
    once this function knows the run's own card is there to load.
    """
    if not (run_dir(root, run_id) / "run.yaml").is_file():
        return ProvenanceInfo("declared", [], [], [])
    return provenance(load_run(root, run_id), data_root=root, configs_root=configs_root)


def judge_prereg(spec: JudgeSpec) -> Judgement:
    """Decide one pre-registered claim and append the judgement (spec 6.2, one clause each)."""
    paths = DatasetPaths.resolve(
        spec.dataset, data_root=spec.data_root, configs_root=spec.configs_root
    )
    pr = load_prereg(paths, spec.prereg_id)
    logged_at = prereg_time(paths, spec.prereg_id)
    if logged_at is None:
        raise ValidationFailed(f"pre-registration {spec.prereg_id!r} is not in {paths.prereg_log}")
    if not pr.subsets:
        raise ValidationFailed(f"pre-registration {spec.prereg_id!r} names no subsets to judge on")
    metric = get_metric(pr.metric)
    # ruling 2: a hand-written prereg committed to git is the point, so the judge normalises
    # the claim's params itself instead of trusting create_prereg to have done it.
    params = effective_params(metric, pr.params)
    pk = params_key(params)
    reasons = _Reasons()
    root = resolve_data_root(spec.data_root)
    info_b = _run_provenance(root, pr.candidate_run, spec.configs_root)
    info_a = _run_provenance(root, pr.baseline_run, spec.configs_root)
    # spec 8: a number measured on a subset the run read is not evidence, on either side.
    contaminated = [
        f"{run}/{s}"
        for run, info in ((pr.candidate_run, info_b), (pr.baseline_run, info_a))
        for s in sorted(set(pr.subsets) & set(info.observed))
    ]
    rows = ReadingsLedger(paths.measure_dir / READINGS_LEDGER).rows
    pairs, missing = _pairs(rows, pr, pk)
    for reason in missing:  # step 1: no readings, nothing to decide
        reasons.block(reason)
    _assert_one_plan(pr, pairs)
    metric_version = _metric_version(pr, pairs, metric)
    reading_ids = [r.reading_id for pair in pairs.values() for r in pair]
    bootstrap = {"resamples": spec.resamples, "seed": spec.seed}
    # ruling 4: read strictly -- a row this schema cannot load is a FAIL, as in `submit stage`.
    # C-3: a row made under another claim text of this id fixes nothing here.
    prior = bound_judgements(paths)[0]
    _assert_same_bootstrap(prior, pr.prereg_id, reading_ids, bootstrap)

    verdict = "FAIL"
    per_subset: dict[str, SubsetJudgement] = {}
    sigma_ref: SigmaRef | None = None
    # step 1: the answer came first. This inspects the LATEST candidate reading per cell (spec
    # 6.2.1 says "any candidate reading" -- but an older, hidden one is unreachable through the
    # CLI: create_prereg already refuses a candidate with ANY reading on a claimed subset,
    # regardless of its prediction sha, before the claim is ever written down).
    # The INVALID kinds go in precedence order; the first that applies is the one recorded,
    # and it wins over a missing reading's FAIL.
    elsewhere = _measured_as_another_run(rows, pr, pk, pairs, paths)
    replaced = _replaced_after_measuring(root, rows, pr, pk, logged_at)
    if contaminated:
        verdict = "INVALID"
        for c in contaminated:
            reasons.block(f"{CONTAMINATED}:{c}")
    elif any(b.ts < logged_at for _, b in pairs.values()):
        verdict = "INVALID"
        reasons.block(MEASURED_BEFORE_PREREG)
    elif elsewhere:
        verdict = "INVALID"
        for e in elsewhere:
            reasons.block(f"{MEASURED_AS_ANOTHER_RUN}: {e}")
    elif replaced:
        verdict = "INVALID"
        for c in replaced:
            reasons.block(f"{PREDICTION_REPLACED}: {c}")
    elif not reasons.blocking:  # step 2
        per_subset = _per_subset(spec, pr, pairs, metric, params)
    # step 3: a base is a subset where the candidate is ahead AND the bootstrap says so
    bases_positive = sum(1 for s in per_subset.values() if s.delta > 0 and s.t >= pr.t_min)
    if verdict != "INVALID" and not reasons.blocking:
        if bases_positive < pr.min_bases:
            reasons.block(f"{TOO_FEW_BASES} {bases_positive} < {pr.min_bases}")
        if pr.component_class == TUNING_CLASS:  # steps 4-5
            # No blocking reason means every subset paired, so there is a reading to ask.
            plan_id = next(iter(pairs.values()))[0].plan_id
            sigma_ref = _sigma_condition(paths, pr, plan_id, pk, per_subset, reasons)
        if not reasons.blocking:
            verdict = "PASS"
    judgement = Judgement(  # step 6
        prereg_id=pr.prereg_id,
        ts=stamp(),
        baseline_run=pr.baseline_run,
        candidate_run=pr.candidate_run,
        metric=pr.metric,
        metric_version=metric_version,
        params=params,
        higher_is_better=metric.higher_is_better,
        per_subset=per_subset,
        bases_positive=bases_positive,
        sigma_p=sigma_ref,
        verdict=verdict,
        reasons=reasons.all,
        reading_ids=reading_ids,
        bootstrap=bootstrap,
        provenance=info_b.grade,
        prereg_sha256=claim_shas(paths)[pr.prereg_id],
        t_min=pr.t_min,
        min_bases=pr.min_bases,
        # _assert_one_plan: every paired reading is under one plan; no pair, no plan.
        plan_id=next(iter(pairs.values()))[0].plan_id if pairs else None,
    )
    _append_judgement(paths.measure_dir / JUDGEMENTS_LEDGER, judgement)
    return judgement
