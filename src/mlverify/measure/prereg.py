"""Pre-registration files (git) plus an append-only log whose timestamps prove ordering.

A claim is written down BEFORE the candidate is measured, or it is not a claim -- it is a
description of an answer already seen. Two mechanisms enforce that: ``create_prereg`` refuses a
candidate that already has a reading for the claimed metric on a claimed subset -- under its own
run id, or under another run id whose reading was taken on the same prediction bytes (for a
fused candidate, which is built from a recipe rather than re-ingested: a reading that answered
a claim naming that other run as its candidate) -- and the log stamps its own clock so
``judge`` can compare the candidate's readings, and every replacement of measured bytes in
either run, against the moment the claim became binding.
``judge`` also repeats the same-bytes check against the candidate's own first reading, so a
peek under a scratch run id after the claim is caught too. Neither the yaml nor the log line is
ever rewritten: a changed claim is a new id.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mlverify.core.atomic import write_once_text
from mlverify.core.config import dump_yaml_text, load_yaml_model
from mlverify.core.errors import IntegrityError, RegistryError, ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.paths import DatasetPaths, validate_name
from mlverify.core.time import stamp
from mlverify.data.schema import DatasetCard
from mlverify.measure.ledger import (
    JUDGEMENTS_LEDGER,
    READINGS_LEDGER,
    ReadingsLedger,
    append_row,
    read_rows,
)
from mlverify.measure.metrics import effective_params, get_metric, params_key
from mlverify.measure.runs import is_recorded_fusion, load_run, run_dir
from mlverify.measure.schema import Judgement, PreRegistration, Reading

ALREADY_MEASURED = "already_measured"


class PreregLogEntry(BaseModel):
    """One line of ``prereg.log.jsonl`` (spec 4.5): the id, the file's hash, and the moment
    the claim became binding. ``ts`` is this module's own clock, never the caller's."""

    model_config = ConfigDict(extra="forbid")

    prereg_id: str
    sha256: str
    ts: str


def prereg_path(paths: DatasetPaths, prereg_id: str) -> Path:
    validate_name(prereg_id)
    return paths.prereg_dir / f"{prereg_id}.yaml"


def list_preregs(paths: DatasetPaths) -> list[str]:
    if not paths.prereg_dir.is_dir():
        return []
    return sorted(p.stem for p in paths.prereg_dir.glob("*.yaml"))


def load_prereg(paths: DatasetPaths, prereg_id: str) -> PreRegistration:
    """The pre-registration as it was logged: the yaml is trusted only when its bytes still hash
    to the FIRST log row for this id. A yaml with no row was never registered (hand-written, or
    the log append failed and the yaml was not cleaned up); a yaml whose hash moved was edited
    after the claim became binding -- either way the claim cannot be judged."""
    path = prereg_path(paths, prereg_id)
    if not path.is_file():
        raise ValidationFailed(
            f"not_found: pre-registration {prereg_id!r} ({path})", fields={"prereg": prereg_id}
        )
    entry = _first_prereg_entry(paths, prereg_id)
    if entry is None:
        raise ValidationFailed(
            f"not_found: pre-registration {prereg_id!r} has no row in {paths.prereg_log.name}; "
            "it was never registered",
            fields={"prereg": prereg_id},
        )
    _assert_as_logged(path, entry)
    return load_yaml_model(path, PreRegistration)


def _assert_as_logged(path: Path, entry: PreregLogEntry) -> None:
    """The yaml must still be the bytes its first log row recorded."""
    digest = sha256_file(path)
    if entry.sha256 != digest:
        raise IntegrityError(
            f"mismatch: pre-registration {entry.prereg_id!r} SHA256 differs from its first log "
            f"entry ({digest[:12]} != {entry.sha256[:12]}); the yaml was edited after "
            "registration, register the changed claim under a new id",
            location=str(path),
            fields={"prereg": entry.prereg_id},
        )


def _first_prereg_entry(paths: DatasetPaths, prereg_id: str) -> PreregLogEntry | None:
    """The first append-only identity row for this id, or ``None``."""
    for row in read_rows(paths.prereg_log, PreregLogEntry):
        if row.prereg_id == prereg_id:
            return row
    return None


def claim_shas(paths: DatasetPaths) -> dict[str, str]:
    """Every claim id in this configs root's ``prereg.log.jsonl`` -> the sha256 of its FIRST
    row, the identity ``load_prereg`` holds the yaml to. ``{}`` when there is no log."""
    first: dict[str, str] = {}
    for row in read_rows(paths.prereg_log, PreregLogEntry):
        first.setdefault(row.prereg_id, row.sha256)
    return first


def bound_judgements(paths: DatasetPaths) -> tuple[list[Judgement], int]:
    """The judgement rows that belong to this configs root, in ledger order, and how many rows
    were left out.

    The ledger lives in the data root, which several checkouts can share; a claim lives in one
    configs root. A row belongs here when it records no claim sha (written before 1.0, read as
    it always was) or the sha this configs root logged for that id. A row made under another
    claim text -- another checkout's claim of the same id, or a claim this root never
    registered -- decided a different question and answers nothing here. Read strictly: a row
    this schema cannot load fails the caller."""
    shas = claim_shas(paths)
    kept: list[Judgement] = []
    foreign = 0
    for j in read_rows(paths.measure_dir / JUDGEMENTS_LEDGER, Judgement):
        if j.prereg_sha256 is None or shas.get(j.prereg_id) == j.prereg_sha256:
            kept.append(j)
        else:
            foreign += 1
    return kept, foreign


def prereg_time(paths: DatasetPaths, prereg_id: str) -> str | None:
    """When this id was FIRST logged, or ``None`` if it never was.

    The first line wins: the log is append-only, so a second line for the same id could only
    ever move the deadline forwards and make an already-measured candidate look legal.
    """
    entry = _first_prereg_entry(paths, prereg_id)
    return entry.ts if entry is not None else None


def registered_claims(paths: DatasetPaths) -> list[tuple[PreRegistration, str]]:
    """Every claim that became binding, with the moment it did (the first log row of its id),
    in log order.

    For rules that ask about the claims as a whole -- which cells were claimed for a candidate,
    which claims rest on a file -- rather than judge one. Each yaml is held to its log row the
    way ``load_prereg`` holds it: a logged claim whose yaml is gone (``not_found:``) or was
    edited (``mismatch:``) fails the caller, because a rule that skipped it could be switched
    off by deleting or rewriting the claim it enforces. A yaml with no log row was never
    registered and is not a claim. The claims are those of this configs root: another checkout
    of the same data root sees its own.
    """
    first: dict[str, PreregLogEntry] = {}
    for row in read_rows(paths.prereg_log, PreregLogEntry):
        first.setdefault(row.prereg_id, row)
    out: list[tuple[PreRegistration, str]] = []
    for prereg_id, entry in first.items():
        path = prereg_path(paths, prereg_id)
        if not path.is_file():
            raise ValidationFailed(
                f"not_found: pre-registration {prereg_id!r} is in {paths.prereg_log.name} but "
                f"its yaml is gone ({path}); a registered claim is never removed, put it back",
                fields={"prereg": prereg_id},
            )
        _assert_as_logged(path, entry)
        out.append((load_yaml_model(path, PreRegistration), entry.ts))
    return out


def claimed_cells(paths: DatasetPaths, metric: str, params_hash: str) -> dict[tuple[str, str], str]:
    """``(run, subset)`` -> when the first registered claim on this metric and these params that
    names ``run`` as its candidate on ``subset`` became binding.

    A reading in such a cell is the answer to a claim. One the same run has in another cell --
    another metric, other params, a subset no claim of its names -- answers nothing that was
    claimed, like the reading of a baseline."""
    out: dict[tuple[str, str], str] = {}
    for pr, ts in registered_claims(paths):
        if pr.metric != metric or claim_params_key(pr) != params_hash:
            continue
        for subset in pr.subsets:
            cell = (pr.candidate_run, subset)
            if cell not in out or ts < out[cell]:
                out[cell] = ts
    return out


def claim_params_key(pr: PreRegistration) -> str:
    """The params key the readings of this claim carry.

    ``create_prereg`` writes the metric's effective params into the yaml; a hand-written claim
    may hold fewer, so they are normalised here the way the judge does it. A metric this
    command does not know (a plugin it was not given), or params the metric refuses, leave the
    params as written: the callers only look, and a claim nobody can judge must not fail them.
    """
    try:
        return params_key(effective_params(get_metric(pr.metric), pr.params))
    except (RegistryError, ValidationFailed):
        return params_key(pr.params)


def claims_measured_on(
    claims: Iterable[PreRegistration],
    rows: Iterable[Reading],
    run_id: str,
    subset: str,
    sha256: str,
) -> list[str]:
    """The claims that name ``run_id`` -- as baseline or candidate -- on ``subset`` and have a
    reading of it, for their own metric and params, taken on the file ``sha256``.

    These are the claims ``eval judge`` records as ``prediction_replaced`` once that file is
    replaced by other bytes (``mlverify.measure.judge.replaced_shas``: every registered claim is
    older than a replacement made now). Asked by the commands that replace a file, so they can
    say so while the file can still be put back.
    """
    taken = [r for r in rows if r.run_id == run_id and r.subset == subset]
    found: list[str] = []
    for pr in claims:
        if run_id not in (pr.baseline_run, pr.candidate_run) or subset not in pr.subsets:
            continue
        pk = claim_params_key(pr)
        if any(
            r.metric == pr.metric and params_key(r.params) == pk and r.prediction_sha == sha256
            for r in taken
        ):
            found.append(pr.prereg_id)
    return sorted(found)


def claims_resting_on(paths: DatasetPaths, run_id: str, subset: str, sha256: str) -> list[str]:
    """``claims_measured_on`` over this dataset's registered claims and its readings ledger, as
    they are now. Called before a replacement writes the file or its history row, so a claim
    or a ledger row that cannot be read fails the replacement instead of hiding what it takes
    away."""
    return claims_measured_on(
        [pr for pr, _ in registered_claims(paths)],
        ReadingsLedger(paths.measure_dir / READINGS_LEDGER).rows,
        run_id,
        subset,
        sha256,
    )


def _dataset_task(paths: DatasetPaths) -> str:
    """The task this dataset poses, read from its card alone (the samples are not needed)."""
    if not paths.card_yaml.is_file():
        raise ValidationFailed(f"not_found: dataset card not found: {paths.card_yaml}")
    return load_yaml_model(paths.card_yaml, DatasetCard).task


def measured_subsets(readings: ReadingsLedger, pr: PreRegistration, params_hash: str) -> list[str]:
    """The claimed subsets on which the candidate already has a reading for this metric.

    Public because ``mlverify fuse ablate`` must ask this BEFORE it writes anything
    (all-or-nothing), while ``create_prereg`` asks it again at the moment of writing; one
    implementation, two callers.
    """
    return sorted(
        {
            r.subset
            for r in readings.rows
            if r.run_id == pr.candidate_run
            and r.metric == pr.metric
            and params_key(r.params) == params_hash
            and r.subset in pr.subsets
        }
    )


def measured_elsewhere(
    readings: ReadingsLedger, pr: PreRegistration, params_hash: str, paths: DatasetPaths
) -> list[str]:
    """The claimed subsets whose CURRENT candidate predictions were already measured under
    another run id, as ``"<subset> (as <run_id>)"``.

    ``measured_subsets`` asks about the candidate's run id only, so the same bytes ingested
    again under a fresh id would pass it with the answer already known. A reading carries the
    sha of the predictions it was taken on; that sha, not the run id, is what was measured.
    A candidate with no run.yaml yet has no predictions to compare (``judge`` checks again).

    For a fused candidate the other run's reading counts only when it answered a claim: the
    other run is the candidate of a registered claim on this metric, these params and that
    subset (``claimed_cells``). A fused run is built from a recipe, not re-ingested, and the
    reduced recipe after a failed admission has exactly the bytes of a variant an ablation
    built and measured -- as a baseline, so nothing was claimed on them. The same recipe under
    a new id is another matter: its twin was the candidate, and the answer to that claim is
    known. The claims are read only when there is a twin to ask about.
    """
    data_root = paths.data_root
    if not (run_dir(data_root, pr.candidate_run) / "run.yaml").is_file():
        return []
    card = load_run(data_root, pr.candidate_run)
    current = {s: card.predictions[s].sha256 for s in pr.subsets if s in card.predictions}
    twins = {
        (r.subset, r.run_id)
        for r in readings.rows
        if r.run_id != pr.candidate_run
        and r.metric == pr.metric
        and params_key(r.params) == params_hash
        and r.subset in current
        and r.prediction_sha == current[r.subset]
    }
    if twins and is_recorded_fusion(data_root, card):
        claimed = claimed_cells(paths, pr.metric, params_hash)
        twins = {(subset, run) for subset, run in twins if (run, subset) in claimed}
    return sorted(f"{subset} (as {run})" for subset, run in twins)


def refuse_measured_elsewhere(
    readings: ReadingsLedger, pr: PreRegistration, params_hash: str, paths: DatasetPaths
) -> None:
    """``already_measured:`` when ``measured_elsewhere`` finds anything. One refusal for
    ``create_prereg`` and for ``mlverify fuse ablate``, which asks before it writes when it can."""
    elsewhere = measured_elsewhere(readings, pr, params_hash, paths)
    if elsewhere:
        raise ValidationFailed(
            f"{ALREADY_MEASURED}: candidate {pr.candidate_run!r} has the same predictions as an "
            f"already measured run on {elsewhere}; a claim must be written before its "
            "predictions are measured under any run id (a claim that names only subsets not "
            "listed here is not refused for this: --subsets, or --bases for fuse ablate, with "
            "--min-bases no larger than their number)",
            fields={"run": pr.candidate_run},
        )


def create_prereg(paths: DatasetPaths, pr: PreRegistration, readings: ReadingsLedger) -> Path:
    """Write the claim down, then log the moment it became binding.

    Refuses a candidate that has already been measured on a claimed subset: a claim written
    after the answer is max-of-N with extra steps. The baseline may be measured -- it is the
    thing being improved on, and knowing its value is what makes a claim worth making.
    """
    path = prereg_path(paths, pr.prereg_id)
    if path.exists():
        raise ValidationFailed(f"pre-registration {pr.prereg_id!r} already exists: {path}")
    if not pr.subsets:
        raise ValidationFailed(f"pre-registration {pr.prereg_id!r} names no subsets to judge on")
    if len(set(pr.subsets)) != len(pr.subsets):
        # Minor 1: an unnoticed duplicate (e.g. a copy-pasted --subsets valA,valA) would count
        # the same subset toward bases_positive as if it were two independent ones, producing a
        # permanent, confusingly-worded FAIL every time the claim is judged.
        raise ValidationFailed(
            f"pre-registration {pr.prereg_id!r} names duplicate subsets: {pr.subsets}"
        )
    if pr.min_bases > len(pr.subsets):
        # The same kind of mistake: a claim that can only ever FAIL -- and once its candidate
        # is measured, no other claim can be written for those predictions.
        raise ValidationFailed(
            f"pre-registration {pr.prereg_id!r} asks for min_bases {pr.min_bases} but names "
            f"{len(pr.subsets)} subset(s) {pr.subsets}: it could never pass; lower --min-bases "
            "or name more subsets"
        )
    metric = get_metric(pr.metric)
    task = _dataset_task(paths)
    if task not in metric.tasks:
        # A claim on a metric this dataset's task cannot produce could never be judged, and it
        # would be committed to git before anyone noticed.
        raise ValidationFailed(f"metric {pr.metric!r} is not applicable to task {task!r}")
    params = effective_params(metric, pr.params)
    measured = measured_subsets(readings, pr, params_key(params))
    if measured:
        raise ValidationFailed(
            f"{ALREADY_MEASURED}: candidate {pr.candidate_run!r} has {pr.metric} readings on "
            f"{measured}; pre-register before measuring the candidate"
        )
    refuse_measured_elsewhere(readings, pr, params_key(params), paths)
    write_once_text(path, dump_yaml_text(pr.model_copy(update={"params": params})))
    try:
        append_row(
            paths.prereg_log,
            # ruling 5: the log reads the clock itself. A log whose timestamps are what make a
            # claim provably earlier than a reading may not record a caller-supplied time.
            PreregLogEntry(prereg_id=pr.prereg_id, sha256=sha256_file(path), ts=stamp()),
        )
    except Exception:
        # 3-9: the two writes are one act. A yaml with no log line is a claim that never became
        # binding, so `judge` refuses it -- and `create_prereg` refuses to write the id again,
        # because the path exists. That leaves an id that can neither be used nor re-used, in a
        # directory that goes to git. The log line is the half that cannot be undone (the log is
        # append-only), so the yaml is the half that goes back.
        path.unlink(missing_ok=True)
        raise
    return path
