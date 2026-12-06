import json
import shutil
from pathlib import Path

import pytest

from helpers import det_samples, make_card, write_images
from mlverify.artifact import store
from mlverify.artifact.writer import ArtifactWriter
from mlverify.core.config import dump_yaml_model
from mlverify.core.errors import (
    AccessDeniedError,
    IntegrityError,
    SealedSubsetError,
    ValidationFailed,
)
from mlverify.core.hashing import sha256_file, sha256_json, sha256_text
from mlverify.core.paths import DatasetPaths, artifact_dir
from mlverify.data.access.access import DatasetAccess, index_samples
from mlverify.data.access.receipt import read_receipt, standalone_receipt_id
from mlverify.data.access.schema import AccessRef
from mlverify.data.dataset import Dataset
from mlverify.data.schema import sample_json_line
from mlverify.data.source_audit import KIND as AUDIT_KIND
from mlverify.data.source_audit import write_source_audit
from mlverify.data.split import DEFAULT_SUBSETS, build_plan, parse_subsets, save_plan

SECRET = "fakesecretfakesecretfakesecret1234"


def _seed(roots, name="tiny", n=40):
    paths = DatasetPaths.resolve(name, data_root=roots.data, configs_root=roots.configs)
    samples = det_samples(n, seed=0)
    write_images(roots.data / "raw" / name, samples)
    ds = Dataset.from_parts(make_card("det", name=name, image_root=f"raw/{name}"), samples)
    ds.save(paths)
    plan = build_plan(ds, plan_id="fixed-v1", subsets=parse_subsets(DEFAULT_SUBSETS), seed=0)
    save_plan(plan, paths)
    return ds, plan, paths


def _open(roots, **kw):
    if "roles" not in kw:
        kw.setdefault("subsets", {"train"})
    kw.setdefault("purpose", "custom")
    return DatasetAccess.open(
        "tiny", "fixed-v1", data_root=roots.data, configs_root=roots.configs, **kw
    )


def _sabotage(ds, plan, paths, *, keep=("train",)):
    """Corrupt the JSON of every row outside ``keep`` (the ``sample_id`` prefix stays), then
    re-point the card and the plan at the new bytes so identity still verifies."""
    lines = []
    for s in ds.samples:
        line = sample_json_line(s)
        if plan.assignment[s.sample_id] not in keep:
            line = line[:-1] + ", BROKEN}"
        lines.append(line)
    paths.samples_jsonl.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    digest = sha256_file(paths.samples_jsonl)
    dump_yaml_model(ds.card.model_copy(update={"samples_hash": digest}), paths.card_yaml)
    forged = plan.model_copy(update={"dataset_hash": digest})
    paths.plan_json("fixed-v1").write_text(
        json.dumps(forged.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return digest


def test_sample_json_line_starts_with_the_sample_id():
    line = sample_json_line(det_samples(1, seed=0)[0])
    assert line.startswith('{"sample_id": "s0000"')


def test_train_only_access_never_parses_other_rows(roots):
    ds, plan, paths = _seed(roots)
    digest = _sabotage(ds, plan, paths, keep=("train",))
    with _open(roots, purpose="train") as access:
        assert access.allowed == frozenset({"train"}) and access.roles == {"train": "train"}
        got = list(access.iter("train"))
        assert [s.sample_id for s in got] == sorted(plan.ids_in("train"))
        assert access.records("train")[got[0].sample_id] == got[0]
        assert access.by_id(got[0].sample_id) == got[0]
        assert access.subset_of(sorted(plan.ids_in("valA"))[0]) == "valA"
    r = access.receipt
    assert r is not None and r.outcome == "completed" and r.samples_hash == digest
    assert set(r.accessed) == {"train"}
    train = r.accessed["train"]
    assert train.role == "train" and train.ids_count == len(plan.ids_in("train"))
    assert train.records_parsed == train.ids_count
    assert train.ids_sha256 == sha256_text("\n".join(sorted(plan.ids_in("train"))))
    assert r.denied == 0 and not r.sealed_accessed and r.purpose == "train"
    # the same corrupted rows fail as soon as someone is authorised to read them
    with pytest.raises(ValidationFailed) as ei:
        with _open(roots, subsets={"valA"}) as bad:
            list(bad.iter("valA"))
    assert "BROKEN" not in str(ei.value) and paths.samples_jsonl.name in str(ei.value)


def test_unauthorized_subsets_fail_closed_and_are_counted(roots):
    ds, plan, paths = _seed(roots)
    valid = sorted(plan.ids_in("valA"))[0]
    with _open(roots) as access:
        with pytest.raises(
            AccessDeniedError, match="^denied: subset 'valA' is not authorized"
        ) as ei:
            access.iter("valA")
        assert ei.value.fields == {"subset": "valA"}
        with pytest.raises(AccessDeniedError, match="^denied: "):
            access.ids("valB")
        with pytest.raises(AccessDeniedError, match="^denied: "):
            access.records("holdout")
        with pytest.raises(AccessDeniedError, match="^denied: "):
            access.by_id(valid)
        with pytest.raises(ValidationFailed, match="^not_found: sample 'nope'"):
            access.by_id("nope")
        assert access.ids("train") == sorted(plan.ids_in("train"))
    r = access.receipt
    assert r.denied == 4 and r.denied_first == ["valA", "valB", "holdout", f"valA:{valid}"]
    assert set(r.accessed) == set()  # ids() alone is not a read


def test_a_missing_samples_file_is_not_found(roots):
    _, _, paths = _seed(roots)
    paths.samples_jsonl.unlink()
    with pytest.raises(ValidationFailed, match="^not_found: samples file not found"):
        _open(roots)


def test_reads_after_close_are_refused(roots):
    ds, plan, paths = _seed(roots)
    access = _open(roots, subsets={"train", "valA"})
    train_id = list(access.iter("train"))[0].sample_id
    access.close()
    with pytest.raises(ValidationFailed, match="^closed:") as ei:
        access.iter("valA")
    assert ei.value.fields == {"id": access.receipt_id}
    with pytest.raises(ValidationFailed, match="^closed:"):
        access.by_id(train_id)
    with pytest.raises(ValidationFailed, match="^closed:"):
        access.records("train")
    with pytest.raises(ValidationFailed, match="^closed:"):
        access.ids("valA")
    assert set(access.receipt.accessed) == {"train"}


def test_a_generator_consumed_after_close_is_refused(roots):
    ds, plan, paths = _seed(roots)
    access = _open(roots)
    gen = access.iter("train")
    next(gen)
    access.close()
    with pytest.raises(ValidationFailed, match="^closed:"):
        list(gen)


def test_roles_expand_to_subsets_and_sealed_needs_a_reason(roots):
    ds, plan, paths = _seed(roots)
    with _open(roots, roles={"eval"}) as access:
        assert access.allowed == frozenset({"valA", "valB"})
    with pytest.raises(SealedSubsetError, match="sealed"):
        _open(roots, subsets={"holdout"})
    assert not paths.unseal_jsonl("fixed-v1").is_file()
    with _open(roots, subsets={"train", "holdout"}, unseal_reason="final eval", caller="t") as a:
        rows = list(a.iter("holdout"))
        assert len(rows) == len(plan.ids_in("holdout"))
    lines = paths.unseal_jsonl("fixed-v1").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["caller"] == "t"
    r = a.receipt
    assert r.sealed_accessed and r.unseal_event_sha256 == sha256_text(lines[0] + "\n")
    assert r.roles == {"holdout": "sealed", "train": "train"}
    with pytest.raises(ValidationFailed, match="exactly one of subsets or roles"):
        _open(roots, subsets={"train"}, roles={"train"})
    with pytest.raises(ValidationFailed, match="exactly one of subsets or roles"):
        DatasetAccess.open("tiny", "fixed-v1", data_root=roots.data, configs_root=roots.configs)


def test_roles_matching_no_subset_is_refused(roots):
    ds, plan, paths = _seed(roots)
    with pytest.raises(ValidationFailed, match="^roles: no subset"):
        _open(roots, roles={"nope"})


def test_an_empty_subsets_is_refused(roots):
    _seed(roots)
    for empty in (set(), []):
        with pytest.raises(ValidationFailed, match="^subsets: ") as seen:
            _open(roots, subsets=empty)
        assert seen.value.fields == {"plan": "fixed-v1"}


def test_more_than_one_sealed_subset_is_refused(roots):
    ds, plan, paths = _seed(roots)
    plan2 = build_plan(
        ds,
        plan_id="two-sealed",
        subsets=parse_subsets("train:train:0.6,h1:sealed:0.2,h2:sealed:0.2"),
        seed=0,
    )
    save_plan(plan2, paths)
    with pytest.raises(ValidationFailed, match="sealed: an access may open at most one"):
        DatasetAccess.open(
            "tiny",
            "two-sealed",
            data_root=roots.data,
            configs_root=roots.configs,
            roles={"sealed"},
        )
    assert not paths.unseal_jsonl("two-sealed").is_file()


def test_an_unseal_failure_after_the_claim_still_leaves_a_failed_receipt(roots, monkeypatch):
    ds, plan, paths = _seed(roots)

    def _boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("mlverify.data.access.access.append_unseal", _boom)
    with pytest.raises(OSError):
        _open(roots, subsets={"holdout"}, unseal_reason="test")
    assert not paths.unseal_jsonl("fixed-v1").is_file()
    receipts_dir = roots.data / "artifacts" / "access_receipt"
    entries = [p for p in receipts_dir.iterdir() if p.is_dir()]
    assert len(entries) == 1
    receipt = read_receipt(roots.data, entries[0].name).receipt
    assert receipt.outcome == "failed"
    assert receipt.exception == "OSError"
    assert receipt.sealed_accessed is False
    assert receipt.unseal_event_sha256 is None


def test_a_row_that_changed_after_open_is_refused(roots):
    ds, plan, paths = _seed(roots)
    access = _open(roots)
    a = access.ids("train")[0]
    _, index = index_samples(paths.samples_jsonl)
    b = next(sid for sid in index if sid != a and len(sid) == len(a))
    rewritten = paths.samples_jsonl.read_bytes().replace(
        f'"sample_id": "{a}"'.encode(), f'"sample_id": "{b}"'.encode(), 1
    )
    paths.samples_jsonl.write_bytes(rewritten)
    with pytest.raises(IntegrityError, match="mismatch"):
        access.by_id(a)
    with pytest.raises(IntegrityError, match="drift"):
        access.close()


def test_identity_and_index_checks(roots):
    ds, plan, paths = _seed(roots)
    original = paths.samples_jsonl.read_bytes()
    paths.samples_jsonl.write_bytes(original.replace(b'"gold"', b'"none"', 1))
    with pytest.raises(IntegrityError, match="^mismatch: samples.jsonl"):
        _open(roots)
    paths.samples_jsonl.write_bytes(b"not a line\n" + original)
    with pytest.raises(ValidationFailed, match="not a samples.jsonl line") as ei:
        _open(roots)
    assert ei.value.location.endswith(":1")
    paths.samples_jsonl.write_bytes(original)
    forged = plan.model_copy(update={"assignment": {**plan.assignment, "ghost": "train"}})
    paths.plan_json("fixed-v1").write_text(
        json.dumps(forged.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    with pytest.raises(IntegrityError, match="mismatch:.*ghost"):
        _open(roots)
    # a failed open (the ghost coverage mismatch) writes no unseal line even when unseal_reason
    # was given for what would otherwise be a legitimate single-sealed-subset open
    with pytest.raises(IntegrityError, match="mismatch:.*ghost"):
        _open(roots, subsets={"train", "holdout"}, unseal_reason="ghost check", caller="t")
    assert not paths.unseal_jsonl("fixed-v1").is_file()


def test_receipt_is_an_artifact_claimed_at_open(roots):
    ds, plan, paths = _seed(roots)
    access = _open(roots, notes="hand-written loop")
    rid = access.receipt_id
    assert rid.startswith("custom-tiny-fixed-v1-") and len(rid) == len(
        standalone_receipt_id("custom", "tiny", "fixed-v1")
    )
    assert store.is_partial(roots.data, "access_receipt", rid)  # claimed, not yet committed
    list(access.iter("train"))
    receipt = access.close()
    assert access.close() is receipt  # idempotent
    loaded = read_receipt(roots.data, rid)
    assert loaded.receipt == receipt and loaded.receipt.notes == "hand-written loop"
    manifest = store.load_manifest(roots.data, "access_receipt", rid)
    assert [f.name for f in manifest.files] == ["receipt.json"]
    assert loaded.sha256 == manifest.files[0].sha256
    assert manifest.spec.dataset == "tiny" and manifest.spec.plan_id == "fixed-v1"
    card_sha = sha256_file(paths.card_yaml)
    plan_sha = sha256_file(paths.plan_json("fixed-v1"))
    assert manifest.spec.params == {
        "purpose": "custom",
        "card_sha256": card_sha,
        "plan_sha256": plan_sha,
    }
    assert card_sha == receipt.card_sha256 and plan_sha == receipt.plan_sha256
    # only samples.jsonl (under data_root) is an artifact input -- card.yaml and the plan json
    # live under configs_root, so recording them here would leak absolute filesystem paths
    inputs = {i.name: i for i in manifest.spec.inputs}
    assert set(inputs) == {"samples"}
    assert inputs["samples"].sha256 == ds.card.samples_hash
    assert all(i.path is None or not Path(i.path).is_absolute() for i in manifest.spec.inputs)
    assert receipt.authorization_sha256 == sha256_json(
        {
            "card_sha256": receipt.card_sha256,
            "samples_hash": receipt.samples_hash,
            "plan_sha256": receipt.plan_sha256,
            "allowed": ["train"],
        }
    )
    assert store.verify(roots.data, "access_receipt", rid) == store.VerifyResult([], [], [], False)
    # a second open gets a different id
    other = _open(roots)
    assert other.receipt_id != rid
    other.close()


def test_receipt_is_written_even_when_the_job_fails(roots):
    ds, plan, paths = _seed(roots)
    with pytest.raises(RuntimeError, match="upload"):
        with _open(roots, purpose="train") as access:
            list(access.iter("train"))
            raise RuntimeError(f"upload failed key={SECRET}")
    r = access.receipt
    assert r.outcome == "failed" and r.exception == "RuntimeError" and "train" in r.accessed
    d = artifact_dir(roots.data, "access_receipt", access.receipt_id)
    assert (d / "manifest.json").is_file()
    for p in d.rglob("*"):
        if p.is_file():
            assert SECRET.encode() not in p.read_bytes(), p


def test_unclosed_access_leaves_a_partial_and_drift_is_refused(roots):
    ds, plan, paths = _seed(roots)
    access = _open(roots)
    assert store.is_partial(roots.data, "access_receipt", access.receipt_id)
    del access
    access = _open(roots)
    list(access.iter("train"))
    paths.samples_jsonl.write_bytes(paths.samples_jsonl.read_bytes() + b"\n")
    with pytest.raises(IntegrityError, match="^drift: input 'samples'"):
        access.close()
    assert access.receipt is None
    assert store.is_partial(roots.data, "access_receipt", access.receipt_id)


def test_binding_names_the_receipt_and_is_told_on_commit(roots):
    ds, plan, paths = _seed(roots)
    seen: list[AccessRef] = []

    class Binding:
        run_id = "r1"
        attempt = 2

        def receipt_id(self, seq: int) -> str:
            return f"r1-a2-{seq}"

        def next_seq(self) -> int:
            return 1

        def on_commit(self, ref: AccessRef) -> None:
            seen.append(ref)

    with _open(roots, purpose="train", binding=Binding()) as first:
        list(first.iter("train"))
    assert first.receipt_id == "r1-a2-1" and first.receipt.run_id == "r1"
    assert first.receipt.attempt == 2
    with _open(roots, purpose="train", binding=Binding()) as second:  # seq 1 is taken -> 2
        pass
    assert second.receipt_id == "r1-a2-2"
    assert [r.artifact_id for r in seen] == ["r1-a2-1", "r1-a2-2"]
    assert seen[0].subsets == ["train"] and seen[0].binding == "session" and seen[0].denied == 0
    assert seen[1].subsets == [] and seen[0].purpose == "train"
    assert seen[0].receipt_sha256 == read_receipt(roots.data, "r1-a2-1").sha256
    manifest = store.load_manifest(roots.data, "access_receipt", "r1-a2-1")
    assert manifest.spec.params == {
        "purpose": "train",
        "run": "r1",
        "attempt": "2",
        "card_sha256": sha256_file(paths.card_yaml),
        "plan_sha256": sha256_file(paths.plan_json("fixed-v1")),
    }
    with _open(roots, purpose="measure", run_id="perfect") as m:
        pass
    assert m.receipt.run_id == "perfect" and m.receipt.attempt is None


def test_read_receipt_rejects_a_tampered_or_missing_artifact(roots):
    ds, plan, paths = _seed(roots)
    with _open(roots) as access:
        pass
    rid = access.receipt_id
    (artifact_dir(roots.data, "access_receipt", rid) / "receipt.json").write_text(
        "{}", encoding="utf-8"
    )
    with pytest.raises(IntegrityError, match="^mismatch: receipt"):
        read_receipt(roots.data, rid)
    with pytest.raises(ValidationFailed, match="^not_found: "):
        read_receipt(roots.data, "nope")


def _audit(roots, ds, paths):
    return write_source_audit(paths, ds.card, data_root=roots.data)


def test_an_audited_open_never_hashes_the_whole_file(roots, monkeypatch):
    ds, plan, paths = _seed(roots)
    res = _audit(roots, ds, paths)
    import mlverify.data.access.access as access_module

    def no_full_pass(path):
        raise AssertionError(f"whole-file pass over {path}")

    real_sha = access_module.sha256_file

    def guarded_sha(path):
        if Path(path).name == "samples.jsonl":
            raise AssertionError("samples.jsonl was hashed")
        return real_sha(path)

    monkeypatch.setattr(access_module, "index_samples", no_full_pass)
    monkeypatch.setattr(access_module, "sha256_file", guarded_sha)
    with _open(roots) as access:
        assert access.identity == "source_audit" and access.source_audit_id == res.artifact_id
        train = list(access.iter("train"))
    assert [s.sample_id for s in train] == sorted(plan.ids_in("train"))
    receipt = access.receipt
    assert receipt.identity == "source_audit" and receipt.source_audit == res.artifact_id
    assert receipt.source_audit_sha256 == res.manifest_sha256
    manifest = store.load_manifest(roots.data, "access_receipt", access.receipt_id)
    assert [i.name for i in manifest.spec.inputs] == ["source_audit"]
    assert all(not Path(i.path).is_absolute() for i in manifest.spec.inputs if i.path)
    assert manifest.spec.params["samples_hash"] == ds.card.samples_hash


def test_an_unaudited_open_is_full_hash(roots):
    ds, plan, paths = _seed(roots)
    with _open(roots) as access:
        assert access.identity == "full_hash" and access.source_audit_id is None
        list(access.iter("train"))
    assert access.receipt.identity == "full_hash" and access.receipt.source_audit is None
    manifest = store.load_manifest(roots.data, "access_receipt", access.receipt_id)
    assert [i.name for i in manifest.spec.inputs] == ["samples"]


def test_tampering_the_audit_fails_closed(roots):
    ds, plan, paths = _seed(roots)
    res = _audit(roots, ds, paths)
    d = artifact_dir(roots.data, AUDIT_KIND, res.artifact_id)
    original = (d / "index.jsonl").read_bytes()
    (d / "index.jsonl").write_bytes(original.replace(b'"length": ', b'"length":  ', 1))
    with pytest.raises(IntegrityError, match="^mismatch: source audit"):
        _open(roots)
    (d / "index.jsonl").write_bytes(original)
    with _open(roots) as access:  # restored: the audit holds again
        assert access.identity == "source_audit"
    paths.samples_jsonl.write_bytes(paths.samples_jsonl.read_bytes() + b"\n")
    with pytest.raises(IntegrityError, match="^mismatch: samples.jsonl is"):
        _open(roots)


def test_a_tampered_selected_row_is_refused_and_an_unselected_one_is_not(roots):
    ds, plan, paths = _seed(roots)
    _audit(roots, ds, paths)
    raw = paths.samples_jsonl.read_bytes()
    lines = raw.split(b"\n")
    by_id = {s.sample_id: i for i, s in enumerate(ds.samples)}
    train_id = sorted(plan.ids_in("train"))[0]
    val_id = sorted(plan.ids_in("valA"))[0]

    def flip(line: bytes) -> bytes:  # same length, one byte inside the JSON body changed
        pos = line.index(b'"views"')
        return line[:pos] + b'"viewz"' + line[pos + 7 :]

    tampered = list(lines)
    tampered[by_id[val_id]] = flip(lines[by_id[val_id]])
    paths.samples_jsonl.write_bytes(b"\n".join(tampered))
    with _open(roots) as access:  # never reads valA: the tamper is invisible to a train-only job
        assert len(list(access.iter("train"))) == len(plan.ids_in("train"))
    assert access.receipt.identity == "source_audit"
    tampered[by_id[train_id]] = flip(lines[by_id[train_id]])
    paths.samples_jsonl.write_bytes(b"\n".join(tampered))
    with pytest.raises(
        IntegrityError, match=f"^mismatch: row {train_id!r} differs from source audit"
    ):
        with _open(roots) as access:
            access.by_id(train_id)
    assert access.receipt.outcome == "failed" and access.receipt.exception == "IntegrityError"


def test_audited_and_full_hash_reads_are_equivalent(roots):
    ds, plan, paths = _seed(roots)
    res = _audit(roots, ds, paths)
    with _open(roots, subsets={"train", "valA"}) as audited:
        first = {s: audited.records(s) for s in ("train", "valA")}
    shutil.rmtree(artifact_dir(roots.data, AUDIT_KIND, res.artifact_id))
    with _open(roots, subsets={"train", "valA"}) as plain:
        second = {s: plain.records(s) for s in ("train", "valA")}
    assert audited.identity == "source_audit" and plain.identity == "full_hash"
    assert first == second
    assert audited.receipt.accessed == plain.receipt.accessed


def test_two_accesses_share_one_audit(roots):
    ds, plan, paths = _seed(roots)
    res = _audit(roots, ds, paths)
    assert _audit(roots, ds, paths).state == "reused"
    ids = []
    for _ in range(2):
        with _open(roots) as access:
            list(access.iter("train"))
        ids.append(access.receipt.source_audit)
    assert ids == [res.artifact_id, res.artifact_id]
    assert len([p for p in (roots.data / "artifacts" / AUDIT_KIND).iterdir() if p.is_dir()]) == 1


def test_standalone_receipt_ids_do_not_collide_within_one_second(monkeypatch):
    # Several stages within the same second used to draw a 16-bit nonce; the birthday bound
    # made two of them share an id often enough to break CI (PR #14, 2026-09-20). Freeze the
    # stamp so only the nonce separates the ids.
    from datetime import UTC, datetime

    frozen = datetime(2026, 9, 20, 20, 47, 13, tzinfo=UTC)
    monkeypatch.setattr("mlverify.data.access.receipt.utc_now", lambda: frozen)
    ids = {standalone_receipt_id("submit", "beach-test", "all-v1") for _ in range(3000)}
    assert len(ids) == 3000
    sample = next(iter(ids))
    prefix, nonce = sample.rsplit("-", 1)
    assert prefix == "submit-beach-test-all-v1-20260920T204713"
    assert len(nonce) == 16 and int(nonce, 16) >= 0


def test_a_receipt_with_schema_version_2_is_refused(roots):
    ds, plan, paths = _seed(roots)
    with _open(roots) as access:
        pass
    rid = access.receipt_id
    doc = access.receipt.model_dump(mode="json") | {"schema_version": 2}
    spec = store.load_manifest(roots.data, "access_receipt", rid).spec
    newer = spec.model_copy(update={"id": "newer-receipt"})
    with ArtifactWriter.create(newer, data_root=roots.data) as writer:
        writer.write_json("receipt.json", doc)
        writer.commit()
    with pytest.raises(ValidationFailed, match="^newer_format: receipt has schema_version 2"):
        read_receipt(roots.data, "newer-receipt")
