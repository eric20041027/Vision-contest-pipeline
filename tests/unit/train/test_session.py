import os
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import det_samples, make_card, make_label_set, seed_tiny, write_images
from mlverify.core.errors import ValidationFailed
from mlverify.core.hashing import sha256_file
from mlverify.core.legacy import ENV_RENAMED
from mlverify.core.paths import DatasetPaths
from mlverify.data.access.receipt import read_receipt
from mlverify.data.dataset import Dataset
from mlverify.data.evidence import RunScope, attach_evidence
from mlverify.data.split import DEFAULT_SUBSETS, build_plan, parse_subsets, save_plan
from mlverify.measure.runs import run_dir, save_run
from mlverify.measure.schema import RunCard, RunSource
from mlverify.train import Session
from mlverify.train import checkpoints as ckptmod
from mlverify.train import session as sessionmod
from mlverify.train.records import load_record, read_events, save_record
from mlverify.train.schema import Attempt, TrainRecord
from mlverify.train.session import SessionBinding

STAMP = "2026-09-05T00:00:00.000Z"


def _running(roots):
    rec = TrainRecord(
        run_id="r1",
        dataset="tiny",
        plan_id="fixed-v1",
        trained_on=["train"],
        config_hash="ab" * 32,
        cwd="work",
        command=["python"],
        attempts=[Attempt(n=2, started_at=STAMP, console="train/console.2.log")],
    )
    save_record(roots.data, rec)
    return rec


def test_current_requires_the_wrapper_env(roots, monkeypatch):
    monkeypatch.delenv("MLVERIFY_RUN_ID", raising=False)
    with pytest.raises(ValidationFailed, match="MLVERIFY_RUN_ID"):
        Session.current()
    monkeypatch.setenv("MLVERIFY_RUN_ID", "ghost")
    with pytest.raises(ValidationFailed, match="no training record"):
        Session.current(roots.data)


def test_current_survives_a_trace_module_that_cannot_be_imported(roots, monkeypatch, capsys):
    """Spec 2026-10-31 §5.2: the whole trace is inside the guard, its import included -- a trace
    that cannot even load is one stderr line, never a ``Session.current()`` that raises."""
    import mlverify.code

    _running(roots)
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    monkeypatch.delattr(mlverify.code, "trace", raising=False)
    monkeypatch.setitem(sys.modules, "mlverify.code.trace", None)  # the import raises
    s = Session.current(roots.data)
    assert (s.run_id, s.data_root) == ("r1", roots.data)
    err = capsys.readouterr().err
    assert err.startswith("[mlverify] code trace skipped: ModuleNotFoundError: ")
    assert err.count("\n") == 1


def test_attempt_is_the_exported_one_or_else_the_records(roots, monkeypatch):
    """VCP-043: a public, read-only attempt number (the contest had to call ``_attempt()``)."""
    _running(roots)  # the record's current attempt is 2
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    monkeypatch.delenv("MLVERIFY_ATTEMPT", raising=False)
    s = Session("r1", roots.data)
    assert s.attempt == 2
    monkeypatch.setenv("MLVERIFY_ATTEMPT", "3")  # what `mlverify train run` exported wins ...
    assert s.attempt == 3
    monkeypatch.setenv("MLVERIFY_RUN_ID", "other")  # ... for the run it was exported for only
    assert s.attempt == 2
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    for junk in ("", "0", "two", "-1", " 3", chr(0x663)):  # the last is an Arabic-Indic 3
        monkeypatch.setenv("MLVERIFY_ATTEMPT", junk)
        assert s.attempt == 2, junk
    with pytest.raises(AttributeError):
        s.attempt = 5


def test_register_and_note_in_process(roots, monkeypatch, tmp_path):
    _running(roots)
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    monkeypatch.setenv("MLVERIFY_DATA_ROOT", str(roots.data))
    ckpt = tmp_path / "epoch3.pt"
    ckpt.write_bytes(b"e3")
    s = Session.current()
    rec = s.register_checkpoint(ckpt)
    assert (
        rec.sha256 == sha256_file(ckpt)
        and rec.attempt == 2
        and rec.source == "session"
        and not rec.final
    )
    best = tmp_path / "best.pt"
    best.write_bytes(b"b")
    final = s.register_checkpoint(best, final=True)
    assert final.final
    s.note("val_auc", 0.91)
    stored = load_record(roots.data, "r1")
    assert [c.final for c in stored.checkpoints] == [False, True]
    events = read_events(roots.data, "r1")
    assert [e["event"] for e in events] == ["checkpoint", "checkpoint", "note"]
    assert events[2] == {**events[2], "key": "val_auc", "value": 0.91, "attempt": 2}
    assert s.register_checkpoint(ckpt).sha256 == rec.sha256  # same bytes: no duplicate
    assert len(load_record(roots.data, "r1").checkpoints) == 2
    with pytest.raises(ValidationFailed, match="not a file"):
        s.register_checkpoint(tmp_path / "nope.pt")


def test_register_checkpoint_hashes_the_file_once(roots, monkeypatch, tmp_path):
    """5-5: the session hashed the checkpoint, then `register` hashed the same bytes again --
    twice through a multi-GB file on every epoch that saved one. One read, one digest, shared."""
    _running(roots)
    real = sha256_file
    hashed: list[Path] = []

    def counting(path):
        hashed.append(Path(path))
        return real(path)

    monkeypatch.setattr(sessionmod, "sha256_file", counting)
    monkeypatch.setattr(ckptmod, "sha256_file", counting)
    ckpt = tmp_path / "big.pt"
    ckpt.write_bytes(b"weights")
    entry = Session("r1", roots.data).register_checkpoint(ckpt, final=True)
    assert hashed == [ckpt.resolve()]
    assert entry.sha256 == real(ckpt) and entry.final and entry.attempt == 2


def test_session_writes_belong_to_attempt_one_before_any_attempt_exists(roots, tmp_path):
    """5-5: Session and register_checkpoint answer "which attempt is this?" the same way --
    one helper, so a record with no attempt yet cannot number the two writes differently."""
    rec = TrainRecord(
        run_id="r1",
        dataset="tiny",
        plan_id="fixed-v1",
        trained_on=["train"],
        config_hash="ab" * 32,
        cwd="work",
        command=["python"],
    )
    save_record(roots.data, rec)
    ckpt = tmp_path / "e1.pt"
    ckpt.write_bytes(b"e1")
    s = Session("r1", roots.data)
    assert s.register_checkpoint(ckpt).attempt == 1
    s.note("epoch", 1)
    assert [e["attempt"] for e in read_events(roots.data, "r1")] == [1, 1]


def test_session_from_a_child_process(roots, tmp_path):
    _running(roots)
    ckpt = tmp_path / "child.pt"
    ckpt.write_bytes(b"child")
    code = (
        "from mlverify.train import Session; import sys; "
        "s = Session.current(); s.register_checkpoint(sys.argv[1], final=True); s.note('epoch', 1)"
    )
    env = {**os.environ, "MLVERIFY_RUN_ID": "r1", "MLVERIFY_DATA_ROOT": str(roots.data)}
    proc = subprocess.run(
        [sys.executable, "-c", code, str(ckpt)], capture_output=True, text=True, env=env
    )
    assert proc.returncode == 0, proc.stderr
    stored = load_record(roots.data, "r1")
    assert stored.checkpoints[0].final and stored.checkpoints[0].sha256 == sha256_file(ckpt)
    assert read_events(roots.data, "r1")[-1]["key"] == "epoch"


def _dataset(roots):
    paths = DatasetPaths.resolve("tiny", data_root=roots.data, configs_root=roots.configs)
    samples = det_samples(40, seed=0)
    write_images(roots.data / "raw" / "tiny", samples)
    ds = Dataset.from_parts(make_card("det", name="tiny", image_root="raw/tiny"), samples)
    ds.save(paths)
    plan = build_plan(ds, plan_id="fixed-v1", subsets=parse_subsets(DEFAULT_SUBSETS), seed=0)
    save_plan(plan, paths)
    return plan


def test_session_access_binds_receipts_to_the_current_attempt(roots, monkeypatch):
    plan = _dataset(roots)
    _running(roots)  # attempt 2 is running
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    session = Session.current(roots.data)
    binding = SessionBinding(session)
    assert (binding.run_id, binding.attempt, binding.next_seq()) == ("r1", 2, 1)
    assert binding.receipt_id(3) == "r1-a2-3"
    with session.access(subsets={"train"}) as access:
        assert access.receipt_id == "r1-a2-1" and access.purpose == "train"
        list(access.iter("train"))
    with session.access(roles={"train"}, notes="second") as again:
        pass
    assert again.receipt_id == "r1-a2-2"
    record = load_record(roots.data, "r1")
    assert [r.artifact_id for r in record.access] == ["r1-a2-1", "r1-a2-2"]
    assert record.access[0].subsets == ["train"] and record.access[0].binding == "session"
    assert record.access[0].receipt_sha256 == read_receipt(roots.data, "r1-a2-1").sha256
    events = [e for e in read_events(roots.data, "r1") if e["event"] == "access"]
    assert [e["artifact_id"] for e in events] == ["r1-a2-1", "r1-a2-2"]
    assert events[0]["attempt"] == 2 and events[0]["subsets"] == ["train"]
    assert events[0]["denied"] == 0 and events[0]["sealed_accessed"] is False
    receipt = read_receipt(roots.data, "r1-a2-1").receipt
    assert receipt.run_id == "r1" and receipt.attempt == 2 and receipt.plan_id == plan.plan_id


def test_attach_evidence_and_labels_in_process(roots, monkeypatch, tmp_path):
    """VCP-040 / 042: what a loop read lands in train.yaml and the event log, once."""
    ds, plan = seed_tiny(roots)
    make_label_set(roots, tmp_path, plan)
    _running(roots)  # train.yaml of r1 on tiny / fixed-v1 / train, attempt 2
    save_run(
        roots.data,
        RunCard(
            run_id="r1",
            dataset="tiny",
            samples_hash=ds.card.samples_hash,
            plan_id="fixed-v1",
            trained_on=["train"],
            source=RunSource(),
            created_at=STAMP,
        ),
    )
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    monkeypatch.delenv("MLVERIFY_ATTEMPT", raising=False)
    s = Session("r1", roots.data)
    teacher = tmp_path / "teacher.jsonl"
    teacher.write_text("t", encoding="utf-8")
    ref = s.attach_evidence("teacher", teacher)
    assert (ref.kind, ref.role, ref.attempt, ref.binding) == ("evidence", "teacher", 2, "session")
    assert s.attach_evidence("teacher", teacher) == ref  # same bytes: no second row
    labels = s.attach_labels("pseudo-v1")
    assert (labels.kind, labels.role, labels.name) == ("label_set", "labels", "pseudo-v1")
    assert [r.name for r in load_record(roots.data, "r1").evidence] == ["teacher", "pseudo-v1"]
    events = [e for e in read_events(roots.data, "r1") if e["event"] == "evidence"]
    assert [(e["name"], e["attempt"]) for e in events] == [("teacher", 2), ("pseudo-v1", 2)]
    with pytest.raises(ValidationFailed, match="role_reserved"):
        s.attach_evidence("x", teacher, role="labels")


def _card(ds, evidence=()):
    return RunCard(
        run_id="r1",
        dataset="tiny",
        samples_hash=ds.card.samples_hash,
        plan_id="fixed-v1",
        trained_on=["train"],
        source=RunSource(),
        created_at=STAMP,
        evidence=list(evidence),
    )


def test_attach_labels_checks_the_name_against_run_yaml_too(roots, monkeypatch, tmp_path):
    """A name `eval ingest --evidence` bound on run.yaml cannot come back from the loop as a
    label set: run.yaml would carry one name under two kinds."""
    ds, plan = seed_tiny(roots)
    make_label_set(roots, tmp_path, plan)  # "pseudo-v1" fits the run
    _running(roots)
    raw = tmp_path / "raw-pseudo.csv"
    raw.write_text("id,y\n", encoding="utf-8")
    scope = RunScope("r1", "tiny", ds.card.samples_hash, "fixed-v1", ("train",))
    ingested = attach_evidence(
        roots.data, scope, "pseudo-v1", raw, role="pseudo-v1", attempt=None, binding="manual"
    )
    save_run(roots.data, _card(ds, [ingested]))
    train_yaml = run_dir(roots.data, "r1") / "train.yaml"
    before = train_yaml.read_bytes()
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    with pytest.raises(ValidationFailed, match="evidence_conflict") as ei:
        Session("r1", roots.data).attach_labels("pseudo-v1")
    assert ei.value.fields == {"evidence_name": "pseudo-v1"}
    assert train_yaml.read_bytes() == before


def test_a_conflicting_attach_evidence_copies_nothing(roots, monkeypatch, tmp_path):
    """The name is checked before the copy: no orphan artifact, and the same bytes under
    another role are `evidence_conflict:` rather than the store's `spec_mismatch:`."""
    ds, _ = seed_tiny(roots)
    _running(roots)
    save_run(roots.data, _card(ds))
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    monkeypatch.delenv("MLVERIFY_ATTEMPT", raising=False)
    s = Session("r1", roots.data)
    first = tmp_path / "teacher.jsonl"
    first.write_text("v1", encoding="utf-8")
    s.attach_evidence("teacher", first)  # role "teacher"
    evidence_dir = roots.data / "artifacts" / "evidence"
    before = sorted(p.name for p in evidence_dir.iterdir())
    other = tmp_path / "teacher2.jsonl"
    other.write_text("v2", encoding="utf-8")
    for f in (other, first):  # other bytes, then the very same bytes
        with pytest.raises(ValidationFailed, match="evidence_conflict"):
            s.attach_evidence("teacher", f, role="soft")
        assert sorted(p.name for p in evidence_dir.iterdir()) == before
    assert [r.role for r in load_record(roots.data, "r1").evidence] == ["teacher"]


@pytest.mark.parametrize(
    ("name", "role"),
    [("code.cwd", None), ("code_trace.a2.1", None), ("authorization", None), ("x", "code")],
)
def test_session_attach_evidence_refuses_a_reserved_name(roots, monkeypatch, tmp_path, name, role):
    """The code layer's refs are written by mlverify itself; a loop cannot claim their names or
    roles, and nothing is copied or recorded when it tries."""
    ds, _ = seed_tiny(roots)
    _running(roots)
    save_run(roots.data, _card(ds))
    monkeypatch.setenv("MLVERIFY_RUN_ID", "r1")
    monkeypatch.delenv("MLVERIFY_ATTEMPT", raising=False)
    train_yaml = run_dir(roots.data, "r1") / "train.yaml"
    before = train_yaml.read_bytes()
    f = tmp_path / "teacher.jsonl"
    f.write_text("t", encoding="utf-8")
    with pytest.raises(ValidationFailed, match="^role_reserved:") as ei:
        Session("r1", roots.data).attach_evidence(name, f, role=role)
    assert ei.value.fields == {"evidence_name": name}
    assert train_yaml.read_bytes() == before
    assert not (roots.data / "artifacts" / "evidence").exists()
    assert not [e for e in read_events(roots.data, "r1") if e["event"] == "evidence"]


def test_session_current_raises_renamed(monkeypatch):
    new = "MLVERIFY_RUN_ID"
    monkeypatch.setattr(sessionmod, "ENV_RUN_ID", new)  # what the rename makes it
    monkeypatch.delenv(new, raising=False)
    monkeypatch.setenv(ENV_RENAMED[new], "r1")
    with pytest.raises(ValidationFailed, match="^renamed:"):
        Session.current()
