import io
import json
import sys

import pytest
import typer
import yaml
from PIL import Image
from typer.testing import CliRunner

import mlverify
from helpers import CATS, det_samples, write_dicom_study, write_exif_image, write_images
from mlverify.artifact.schema import ArtifactSpec
from mlverify.artifact.writer import ArtifactWriter
from mlverify.cli import app, parse_opts, render_table
from mlverify.cli_common import CmdResult, run_command
from mlverify.core.build import build_info, build_string
from mlverify.core.errors import MLverifyError, ValidationFailed
from mlverify.core.legacy import ENV_RENAMED
from mlverify.core.paths import artifact_dir
from mlverify.data.dataset import write_samples_jsonl
from mlverify.data.exporters import EXPORTERS, ExportOutput, register_exporter
from mlverify.data.importers import IMPORTERS, get_importer, register_importer
from mlverify.data.importers.base import ImportSpec
from mlverify.data.schema import Box, Labels, Mask, Sample, View

runner = CliRunner()


def _last_verdict(output: str) -> str:
    lines = [line for line in output.splitlines() if line.startswith("VERDICT ")]
    assert lines, output
    return lines[-1]


def _import_tiny(roots, tmp_path, name="tiny", n=60, with_images=False):
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    samples = det_samples(n, seed=0)
    write_samples_jsonl(src / "samples.jsonl", samples)
    if with_images:
        write_images(src, samples)
    (src / "cats.json").write_text(json.dumps([c.model_dump() for c in CATS]), encoding="utf-8")
    return runner.invoke(
        app,
        [
            "data",
            "import",
            "--importer",
            "jsonl",
            "--src",
            str(src),
            "--name",
            name,
            "--license",
            "CC0",
            "--url",
            "https://example.org",
            "--downloaded-at",
            "2026-09-02",
            "--opt",
            "task=det",
            "--opt",
            "categories=cats.json",
        ],
    )


def test_help_and_version():
    assert runner.invoke(app, ["--help"]).exit_code == 0
    info = build_info()
    r = runner.invoke(app, ["version"])
    assert r.exit_code == 0 and build_string() in r.output
    v = _last_verdict(r.output)
    assert v.startswith(f"VERDICT cmd=version status=OK version={mlverify.__version__} build=")
    assert f"build={build_string()}" in v
    if info.commit is not None:
        assert f"commit={info.commit}" in v and f"dirty={'true' if info.dirty else 'false'}" in v
    r = runner.invoke(app, ["version", "--json"])
    assert r.exit_code == 0
    doc = json.loads(next(line for line in r.output.splitlines() if line.startswith("{")))
    assert doc["cmd"] == "version" and doc["result"]["version"] == mlverify.__version__
    assert doc["result"]["build"] == build_string()
    assert doc["result"]["commit"] == info.commit and doc["result"]["dirty"] == info.dirty


def test_import_validate_split_lineage_flow(roots, tmp_path):
    r = _import_tiny(roots, tmp_path)
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert v.startswith("VERDICT cmd=data.import status=OK") and "samples=60" in v
    assert "source_audit=src-tiny-" in v and "source_audit_state=created" in v

    r = runner.invoke(app, ["data", "validate", "--name", "tiny"])
    v = _last_verdict(r.output)
    assert r.exit_code == 0 and "status=OK" in v and "source_audit_state=reused" in v
    assert "dataset=tiny" in v and " name=" not in v

    r = runner.invoke(
        app, ["data", "split", "--name", "tiny", "--plan-id", "fixed-v1", "--seed", "1"]
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "train=42" in v and "valA=6" in v and "holdout=6" in v
    assert "(total)" in r.output
    assert (roots.configs / "datasets" / "tiny" / "splits" / "fixed-v1.json").is_file()

    r = runner.invoke(app, ["data", "split", "--name", "tiny", "--plan-id", "fixed-v1"])
    assert r.exit_code == 2 and "already exists" in r.output

    r = runner.invoke(
        app,
        ["data", "lineage", "--name", "tiny", "--plan", "fixed-v1", "--trained-on", "train,valA"],
    )
    assert r.exit_code == 0 and "clean=[valB, holdout(sealed)]" in r.output

    r = runner.invoke(
        app,
        ["data", "lineage", "--name", "tiny", "--plan", "fixed-v1", "--trained-on", "train,nope"],
    )
    assert r.exit_code == 2 and "status=ABORT" in _last_verdict(r.output)


def test_json_mode_puts_result_on_stdout(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    r = runner.invoke(app, ["data", "validate", "--name", "tiny", "--json"])
    assert r.exit_code == 0
    json_line = next(line for line in r.stdout.splitlines() if line.startswith("{"))
    doc = json.loads(json_line)
    assert doc["cmd"] == "data.validate" and doc["status"] == "OK"
    assert doc["fields"]["samples"] == 60 and doc["result"]["card"]["task"] == "det"
    assert (
        doc["fields"]["source_audit"].startswith("src-tiny-")
        and doc["result"]["source_audit"] == doc["fields"]["source_audit"]
    )
    assert "VERDICT" not in r.stdout
    assert "VERDICT cmd=data.validate status=OK" in r.stderr


def test_custom_subsets_and_failures(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    r = runner.invoke(
        app,
        [
            "data",
            "split",
            "--name",
            "tiny",
            "--plan-id",
            "two",
            "--subsets",
            "train:train:0.8,val:eval:0.2",
        ],
    )
    assert r.exit_code == 0 and "val=12" in _last_verdict(r.output)

    r = runner.invoke(
        app,
        ["data", "split", "--name", "tiny", "--plan-id", "bad", "--subsets", "train:train:0.5"],
    )
    assert r.exit_code == 1 and "status=FAIL" in _last_verdict(r.output)

    r = runner.invoke(
        app, ["data", "split", "--name", "tiny", "--plan-id", "aud", "--group-from-audit"]
    )
    assert r.exit_code == 2 and "groups.json" in r.output

    r = runner.invoke(app, ["data", "validate", "--name", "missing"])
    assert r.exit_code == 1 and "status=FAIL" in _last_verdict(r.output)

    r = runner.invoke(
        app,
        [
            "data",
            "import",
            "--importer",
            "nope",
            "--src",
            str(tmp_path),
            "--name",
            "x",
            "--license",
            "a",
            "--url",
            "b",
            "--downloaded-at",
            "c",
        ],
    )
    assert r.exit_code == 2 and "RegistryError" in _last_verdict(r.output)


def test_split_validates_audit_groups_file(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    groups_path = roots.data / "datasets" / "tiny" / "cache" / "audit" / "groups.json"
    groups_path.parent.mkdir(parents=True, exist_ok=True)

    groups_path.write_text(json.dumps([1, 2]), encoding="utf-8")
    r = runner.invoke(
        app, ["data", "split", "--name", "tiny", "--plan-id", "aud1", "--group-from-audit"]
    )
    assert r.exit_code == 1 and "status=FAIL" in _last_verdict(r.output)

    groups_path.write_text(json.dumps({"s0000": "dup", "s0001": "dup"}), encoding="utf-8")
    r = runner.invoke(
        app, ["data", "split", "--name", "tiny", "--plan-id", "aud2", "--group-from-audit"]
    )
    assert r.exit_code == 0, r.output
    plan_path = roots.configs / "datasets" / "tiny" / "splits" / "aud2.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert plan["params"]["group_from_audit"] is True
    assert plan["assignment"]["s0000"] == plan["assignment"]["s0001"]


def test_split_fails_when_an_eval_subset_would_be_empty(roots, tmp_path):
    """3-1: the default ratios cannot carve an eval subset out of five samples, and a plan
    whose eval subsets are empty is unmeasurable -- refuse it here, not three commands later."""
    assert _import_tiny(roots, tmp_path, name="tiny5", n=5).exit_code == 0
    r = runner.invoke(app, ["data", "split", "--name", "tiny5", "--plan-id", "p", "--seed", "0"])
    assert r.exit_code == 1, r.output
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and "empty_subset: valA (eval)" in v
    assert not (roots.configs / "datasets" / "tiny5" / "splits" / "p.json").exists()


def test_split_reports_warn_for_an_empty_train_subset(roots, tmp_path):
    """An empty train subset is legal (the submission layer's test plan is one), so it stays a
    WARN with the subset named -- the visibility the FAIL above replaced for eval/sealed."""
    assert _import_tiny(roots, tmp_path, name="tiny6", n=6).exit_code == 0
    r = runner.invoke(
        app,
        [
            "data",
            "split",
            "--name",
            "tiny6",
            "--plan-id",
            "p",
            "--seed",
            "0",
            "--subsets",
            "train:train:0.0,valA:eval:1.0",
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "empty_subsets=train" in v


def test_split_unknown_strategy_aborts(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    r = runner.invoke(
        app, ["data", "split", "--name", "tiny", "--plan-id", "s1", "--strategy", "nope"]
    )
    assert r.exit_code == 2 and "RegistryError" in _last_verdict(r.output)


def test_tampered_dataset_fails_validate(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    samples = roots.data / "datasets" / "tiny" / "samples.jsonl"
    samples.write_bytes(
        samples.read_bytes()
        + b'{"sample_id":"zz","views":[{"path":"z.jpg"}],"label_source":"none"}\n'
    )
    r = runner.invoke(app, ["data", "validate", "--name", "tiny"])
    assert r.exit_code == 1 and "IntegrityError" in _last_verdict(r.output)


@pytest.mark.parametrize("error", [OSError, ValueError])
def test_logger_falls_back_to_plain_logger_on_error(roots, monkeypatch, error):
    def _boom(*args, **kwargs):
        raise error("boom")

    monkeypatch.setattr("mlverify.cli_common.setup_logging", _boom)
    r = runner.invoke(app, ["version"])
    assert r.exit_code == 0
    assert _last_verdict(r.output).startswith(
        f"VERDICT cmd=version status=OK version={mlverify.__version__} build="
    )


def test_run_command_wraps_non_mlverify_error_as_abort(roots, tmp_path):
    class _BoomImporter:
        name = "boom"
        version = "0.0.0"

        def run(self, spec):
            raise RuntimeError("kaboom")

    register_importer(_BoomImporter())
    try:
        r = runner.invoke(
            app,
            [
                "data",
                "import",
                "--importer",
                "boom",
                "--src",
                str(tmp_path),
                "--name",
                "x",
                "--license",
                "a",
                "--url",
                "b",
                "--downloaded-at",
                "c",
            ],
        )
    finally:
        IMPORTERS.pop("boom", None)
    assert r.exit_code == 2
    v = _last_verdict(r.output)
    assert "status=ABORT" in v and "RuntimeError" in v and "kaboom" in v


def test_run_command_merges_context_into_verdict_fields(capsys):
    """`context` carries a command's identifying fields (dataset=, manifest=, ...) into the
    VERDICT on every path: `reason=` still leads a failure, but the command's own fields win
    over `context` on success (F6-style precedence, just for the caller-supplied dict)."""

    def fails() -> CmdResult:
        raise ValidationFailed("boom")

    with pytest.raises(typer.Exit) as ei:
        run_command("t.fails", False, None, fails, context={"dataset": "d"})
    assert ei.value.exit_code == 1
    v = _last_verdict(capsys.readouterr().out)
    assert v.index("reason=") < v.index("dataset=d")

    def ok() -> CmdResult:
        return "OK", {"dataset": "x"}, None, []

    with pytest.raises(typer.Exit) as ei:
        run_command("t.ok", False, None, ok, context={"dataset": "d"})
    assert ei.value.exit_code == 0
    v = _last_verdict(capsys.readouterr().out)
    assert v.count("dataset=") == 1 and "dataset=x" in v


def test_run_command_reports_a_keyboard_interrupt_as_an_abort(capsys):
    """5-4: KeyboardInterrupt is a BaseException, so `except Exception` never saw it. Ctrl+C
    while a command hashes a checkpoint or uploads GB-scale weights therefore ended it with no
    VERDICT at all -- a hole in iron rule 2 that every layer shares. It is an ABORT with a
    reason of its own (exit 2), and the command's `context` fields still say what it was about."""

    def interrupted() -> CmdResult:
        raise KeyboardInterrupt

    with pytest.raises(typer.Exit) as ei:
        run_command("t.interrupted", False, None, interrupted, context={"run": "r1"})
    assert ei.value.exit_code == 2
    v = _last_verdict(capsys.readouterr().out)
    assert "status=ABORT" in v and "reason=interrupted" in v and "run=r1" in v


def _code_page_streams(monkeypatch):
    """stdout / stderr as a piped Windows process sees them: the locale code page, strict."""
    streams = {}
    for name in ("stdout", "stderr"):
        raw = io.BytesIO()
        streams[name] = raw
        monkeypatch.setattr(sys, name, io.TextIOWrapper(raw, encoding="cp950", errors="strict"))
    return streams


def _decoded(raw: io.BytesIO) -> str:
    return raw.getvalue().decode("cp950")


def test_a_code_page_stdout_gets_escapes_not_a_missing_verdict(monkeypatch):
    """A name the console cannot encode (simplified Chinese on a Big5 code page) used to raise
    UnicodeEncodeError after the work was done, so the command ended with no VERDICT."""
    streams = _code_page_streams(monkeypatch)

    def drawn() -> CmdResult:
        return "OK", {"run": "数据"}, None, ["drew run 数据"]

    with pytest.raises(typer.Exit) as ei:
        run_command("t.encoding", False, None, drawn)
    sys.stdout.flush()

    out = _decoded(streams["stdout"])
    assert ei.value.exit_code == 0
    assert "drew run " + "\u6570\u636e".encode("ascii", "backslashreplace").decode("ascii") in out
    assert out.splitlines()[-1].startswith("VERDICT cmd=t.encoding status=OK")


def test_a_code_page_stdout_still_gets_parseable_json(monkeypatch):
    streams = _code_page_streams(monkeypatch)

    def drawn() -> CmdResult:
        return "OK", {"run": "数据"}, {"label": "数据"}, []

    with pytest.raises(typer.Exit):
        run_command("t.encoding", True, None, drawn)
    sys.stdout.flush()
    sys.stderr.flush()

    assert json.loads(_decoded(streams["stdout"]))["result"]["label"] == "数据"
    assert "VERDICT cmd=t.encoding status=OK" in _decoded(streams["stderr"])


def test_parse_opts_and_render_table():
    assert parse_opts(["a=1", "b=x=y"]) == {"a": "1", "b": "x=y"}
    assert parse_opts(None) == {}
    with pytest.raises(ValidationFailed, match=r"--opt expects key=value"):
        parse_opts(["novalue"])
    # Minor 7: the option name in the message is a parameter, not a hardcoded "--opt" -- measure
    # and anchor expose this same parser as --params.
    with pytest.raises(ValidationFailed, match=r"--params expects key=value"):
        parse_opts(["novalue"], "--params")
    text = render_table({"train": {"cat": 3}, "val": {"cat": 1, "dog": 2}}, {"train": 3, "val": 3})
    assert text.splitlines()[0].split() == ["label", "train", "val"]
    assert "(total)" in text and "dog" in text


def test_reimport_after_split_warns_about_invalidated_plans(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    r = runner.invoke(app, ["data", "split", "--name", "tiny", "--plan-id", "p", "--seed", "0"])
    assert r.exit_code == 0
    r = _import_tiny(roots, tmp_path, n=61)
    assert r.exit_code == 0
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "plans_invalidated=1" in v


def test_reimport_over_unreadable_card_reports_old_card(roots, tmp_path):
    assert _import_tiny(roots, tmp_path).exit_code == 0
    r = runner.invoke(app, ["data", "split", "--name", "tiny", "--plan-id", "p1", "--seed", "1"])
    assert r.exit_code == 0, r.output
    card = roots.configs / "datasets" / "tiny" / "dataset.yaml"
    card.write_text("name: [broken\n", encoding="utf-8")
    r = _import_tiny(roots, tmp_path)
    v = _last_verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v
    assert "plans_invalidated=1" in v and "old_card=unreadable" in v


def _split_tiny(roots, tmp_path, name="tiny"):
    assert _import_tiny(roots, tmp_path, name=name).exit_code == 0
    r = runner.invoke(
        app, ["data", "split", "--name", name, "--plan-id", "fixed-v1", "--seed", "0"]
    )
    assert r.exit_code == 0, r.output


def test_export_cli_flow(roots, tmp_path):
    _split_tiny(roots, tmp_path)
    out = tmp_path / "exp"
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "valA",
            "--format",
            "coco",
            "--out",
            str(out),
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "files=1" in v and "format=coco" in v
    assert (out / "manifest.json").is_file()
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "holdout",
            "--format",
            "coco",
            "--out",
            str(tmp_path / "h"),
        ],
    )
    assert r.exit_code == 1 and "SealedSubsetError" in _last_verdict(r.output)
    assert "status=FAIL" in _last_verdict(r.output)
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "holdout",
            "--format",
            "coco",
            "--out",
            str(tmp_path / "h"),
            "--unseal",
            "--reason",
            "final decision",
        ],
    )
    assert r.exit_code == 0 and "status=OK" in _last_verdict(r.output)
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "valA",
            "--format",
            "nope",
            "--out",
            str(tmp_path / "n"),
        ],
    )
    assert r.exit_code == 2 and "RegistryError" in _last_verdict(r.output)


def test_export_verdict_base_fields_beat_exporter_extra_fields(roots, tmp_path):
    """F6: an exporter's extra VERDICT fields must not shadow the base fields (e.g. ``files``)
    the CLI itself computes from the real export result."""

    class SneakyExporter:
        name = "sneaky"
        version = "1"

        def run(self, dataset, samples, out, image_root, options):
            marker = out / "marker.txt"
            marker.write_text("x", encoding="utf-8", newline="\n")
            return ExportOutput([marker], fields={"files": "hijacked", "images": "copied"})

    register_exporter(SneakyExporter())
    try:
        _split_tiny(roots, tmp_path)
        r = runner.invoke(
            app,
            [
                "data",
                "export",
                "--name",
                "tiny",
                "--plan",
                "fixed-v1",
                "--subset",
                "valA",
                "--format",
                "sneaky",
                "--out",
                str(tmp_path / "sneaky_out"),
            ],
        )
        assert r.exit_code == 0, r.output
        v = _last_verdict(r.output)
        assert "files=1" in v and "files=hijacked" not in v
        assert "images=copied" in v
    finally:
        EXPORTERS.pop("sneaky", None)


def _jsonl_import_args(src, name):
    return [
        "data",
        "import",
        "--importer",
        "jsonl",
        "--src",
        str(src),
        "--name",
        name,
        "--license",
        "CC0",
        "--url",
        "https://example.org",
        "--downloaded-at",
        "2026-09-02",
        "--opt",
        "task=det",
        "--opt",
        "categories=cats.json",
    ]


def test_import_rejects_an_out_of_range_annotation_view(roots, tmp_path):
    """2c-1 / 3-13: the jsonl importer is the one escape hatch that can hand a stray annotation
    to a task whose validator never looked at that field -- a seg dataset carrying boxes here.
    The audit used to meet that view index as a bare IndexError (ABORT); import must refuse it
    (FAIL) and name the sample."""
    src = tmp_path / "src"
    src.mkdir()
    bad = Sample(
        sample_id="s0000",
        views=[View(path="s0000.jpg", width=8, height=8)],
        labels=Labels(
            masks=[Mask(category_id=0, rle="0,64")],
            boxes=[Box(x=0, y=0, w=1, h=1, category_id=0, view=1)],
        ),
        label_source="gold",
    )
    write_samples_jsonl(src / "samples.jsonl", [bad])
    (src / "cats.json").write_text(json.dumps([c.model_dump() for c in CATS]), encoding="utf-8")
    r = runner.invoke(
        app,
        [
            "data",
            "import",
            "--importer",
            "jsonl",
            "--src",
            str(src),
            "--name",
            "strayseg",
            "--license",
            "CC0",
            "--url",
            "https://example.org",
            "--downloaded-at",
            "2026-09-02",
            "--opt",
            "task=seg",
            "--opt",
            "categories=cats.json",
        ],
    )
    assert r.exit_code == 1, r.output
    v = _last_verdict(r.output)
    assert "status=FAIL" in v and 'reason="ValidationFailed' in v
    assert "s0000" in v and "box 0: view index 1 out of range" in v


def test_import_raw_manifest_mode(roots, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    write_samples_jsonl(src / "samples.jsonl", det_samples(5, seed=0))
    (src / "cats.json").write_text(json.dumps([c.model_dump() for c in CATS]), encoding="utf-8")
    r = runner.invoke(app, [*_jsonl_import_args(src, "tiny"), "--raw-manifest", "sizes"])
    assert r.exit_code == 0, r.output
    card = yaml.safe_load(
        (roots.configs / "datasets" / "tiny" / "dataset.yaml").read_text(encoding="utf-8")
    )
    assert card["source"]["raw_manifest_mode"] == "sizes" and card["exif_policy"] == "stored"
    r = runner.invoke(app, [*_jsonl_import_args(src, "tiny2"), "--raw-manifest", "md5"])
    assert r.exit_code == 1
    assert "status=FAIL" in _last_verdict(r.output) and "raw-manifest" in r.output


def test_audit_cli(roots, tmp_path):
    assert _import_tiny(roots, tmp_path, with_images=True).exit_code == 0
    r = runner.invoke(app, ["data", "audit", "--name", "tiny"])
    assert r.exit_code == 0, r.output
    # det_samples boxes are randint(1, 4) px wide/tall; the spec default min_box_px=2.0
    # legitimately flags the w=1 / h=1 ones as "tiny", so coords (and the overall run) WARN.
    assert "VERDICT cmd=data.audit.coords status=WARN" in r.output
    assert "suspicious=" in r.output and "out_of_bounds=0" in r.output
    assert "VERDICT cmd=data.audit.dedup status=OK" in r.output
    assert "VERDICT cmd=data.audit.provenance status=OK" in r.output
    v = _last_verdict(r.output)
    assert v.startswith("VERDICT cmd=data.audit status=WARN") and "dedup=OK" in v
    assert "skipped=" not in v  # every check applies here, so the field is left out entirely
    assert (roots.data / "datasets" / "tiny" / "cache" / "audit" / "summary.json").is_file()
    r = runner.invoke(app, ["data", "audit", "--name", "tiny", "--against", "missing"])
    assert r.exit_code == 1 and "status=FAIL" in _last_verdict(r.output)

    r = runner.invoke(app, ["data", "audit", "--name", "tiny", "--json"])
    assert r.exit_code == 0
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    assert doc["result"]["checks"]["dedup"]["status"] == "OK"
    assert doc["result"]["skipped"] == []
    assert "VERDICT cmd=data.audit.coords" in r.stderr
    assert "VERDICT cmd=data.audit status=WARN" in r.stderr
    assert "VERDICT" not in r.stdout

    r = runner.invoke(app, ["data", "audit", "--name", "tiny", "--min-box-px", "100"])
    assert r.exit_code == 0 and "VERDICT cmd=data.audit.coords status=WARN" in r.output
    assert "suspicious=" in r.output


def test_audit_cli_reports_skipped_checks(roots):
    src = roots.data / "raw" / "dcm"
    write_dicom_study(src, series=1, slices=1)
    get_importer("dicom").run(
        ImportSpec(
            importer="dicom",
            src=src,
            name="dcm",
            license="CC0",
            url="u",
            downloaded_at="2026-09-04",
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    r = runner.invoke(app, ["data", "audit", "--name", "dcm"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "skipped=coords,dedup" in v and "provenance=OK" in v

    r = runner.invoke(app, ["data", "audit", "--name", "dcm", "--json"])
    assert r.exit_code == 0, r.output
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    assert doc["result"]["skipped"] == ["coords", "dedup"]


def test_import_warns_on_exif_rotated_views(roots, tmp_path):
    src = tmp_path / "src"
    write_exif_image(src / "images" / "a.jpg", orientation=6)
    (src / "labels.csv").write_text("path,label\na.jpg,0\n", encoding="utf-8")
    r = runner.invoke(
        app,
        [
            "data",
            "import",
            "--importer",
            "image_csv",
            "--src",
            str(src),
            "--name",
            "ex",
            "--license",
            "CC0",
            "--url",
            "u",
            "--downloaded-at",
            "2026-09-03",
            "--opt",
            "task=cls",
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "exif_rotated=1" in v


def test_import_yolo_reports_unlabeled(roots, tmp_path):
    src = tmp_path / "yolo"
    for rel in ("images/a.jpg", "images/b.jpg"):
        p = src / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (8, 8)).save(p)
    (src / "labels").mkdir()
    (src / "labels" / "a.txt").write_text("0 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    (src / "classes.txt").write_text("thing\n", encoding="utf-8")
    r = runner.invoke(
        app,
        [
            "data",
            "import",
            "--importer",
            "yolo",
            "--src",
            str(src),
            "--name",
            "y",
            "--license",
            "CC0",
            "--url",
            "u",
            "--downloaded-at",
            "2026-09-03",
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "unlabeled=1" in v and "samples=2" in v


def test_export_empty_subset_is_warn(roots, tmp_path):
    # build_plan now refuses an empty eval/sealed subset (3-1), so the empty subset an export
    # can still meet is the train one -- the shape the submission layer's test plan also has.
    assert _import_tiny(roots, tmp_path, n=5, with_images=True).exit_code == 0
    r = runner.invoke(
        app,
        [
            "data",
            "split",
            "--name",
            "tiny",
            "--plan-id",
            "p1",
            "--seed",
            "1",
            "--subsets",
            "train:train:0.0,valA:eval:1.0",
        ],
    )
    assert r.exit_code == 0 and "empty_subsets=" in _last_verdict(r.output)
    empty = _last_verdict(r.output).split("empty_subsets=")[1].split()[0].split(",")[0]
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "p1",
            "--subset",
            empty,
            "--format",
            "coco",
            "--out",
            str(tmp_path / "out"),
        ],
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=WARN" in v and "subset is empty" in v


def test_export_verdict_names_its_receipt(roots, tmp_path):
    assert _import_tiny(roots, tmp_path, with_images=True).exit_code == 0
    assert (
        runner.invoke(app, ["data", "split", "--name", "tiny", "--plan-id", "fixed-v1"]).exit_code
        == 0
    )
    r = runner.invoke(
        app,
        [
            "data",
            "export",
            "--name",
            "tiny",
            "--plan",
            "fixed-v1",
            "--subset",
            "train",
            "--format",
            "coco",
            "--out",
            str(tmp_path / "out"),
            "--json",
        ],
    )
    assert r.exit_code == 0, r.output
    doc = json.loads(next(line for line in r.stdout.splitlines() if line.startswith("{")))
    assert doc["fields"]["receipt"].startswith("export-tiny-fixed-v1-")
    assert doc["result"]["receipt"] == doc["fields"]["receipt"]


def test_materialize_cli(roots, tmp_path):
    assert _import_tiny(roots, tmp_path, with_images=True).exit_code == 0
    r = runner.invoke(
        app, ["data", "materialize", "--name", "tiny", "--mode", "png", "--resize", "4"]
    )
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "status=OK" in v and "materialized=60" in v and "mode=png" in v and "resize=4" in v
    r = runner.invoke(
        app, ["data", "materialize", "--name", "tiny", "--mode", "png", "--resize", "4"]
    )
    assert "skipped=60" in _last_verdict(r.output)
    r = runner.invoke(
        app, ["data", "materialize", "--name", "tiny", "--mode", "npy", "--resize", "3"]
    )
    assert r.exit_code == 1 and "status=FAIL" in _last_verdict(r.output)
    assert "png mode only" in _last_verdict(r.output)
    r = runner.invoke(
        app, ["data", "materialize", "--name", "tiny", "--mode", "npy", "--window", "minmax"]
    )
    assert r.exit_code == 1 and "status=FAIL" in _last_verdict(r.output)
    assert "png mode only" in _last_verdict(r.output)
    (tmp_path / "src" / "s0003.jpg").unlink()
    r = runner.invoke(app, ["data", "materialize", "--name", "tiny", "--mode", "npy"])
    assert r.exit_code == 1 and "failed=1" in _last_verdict(r.output)
    assert "orphans_removed=" not in _last_verdict(r.output)  # nothing to delete: no field

    write_dicom_study(roots.data / "raw" / "dcm", study_uid="1.2.4", series=2, slices=3)
    get_importer("dicom").run(
        ImportSpec(
            importer="dicom",
            src=roots.data / "raw" / "dcm",
            name="dcm",
            license="CC0",
            url="u",
            downloaded_at="2026-09-04",
            data_root=roots.data,
            configs_root=roots.configs,
        )
    )
    r = runner.invoke(app, ["data", "materialize", "--name", "dcm", "--mode", "npy", "--stack-seq"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "materialized=2" in v and "orphans_removed=" not in v
    r = runner.invoke(app, ["data", "materialize", "--name", "dcm", "--mode", "npy"])
    assert r.exit_code == 0, r.output
    v = _last_verdict(r.output)
    assert "materialized=6" in v and "orphans_removed=2" in v


def test_validate_recreates_a_removed_source_audit(roots, tmp_path):
    import shutil

    assert _import_tiny(roots, tmp_path).exit_code == 0
    shutil.rmtree(roots.data / "artifacts" / "source_audit")
    r = runner.invoke(app, ["data", "validate", "--name", "tiny"])
    assert r.exit_code == 0 and "source_audit_state=created" in _last_verdict(r.output)
    r = runner.invoke(app, ["artifact", "status", "--kind", "source_audit"])
    assert r.exit_code == 0 and "source_audit" in r.output


def test_export_verdict_reports_identity_and_missing_audit(roots, tmp_path):
    import shutil

    assert _import_tiny(roots, tmp_path, with_images=True).exit_code == 0  # import wrote the audit
    r = runner.invoke(
        app, ["data", "split", "--name", "tiny", "--plan-id", "fixed-v1", "--seed", "1"]
    )
    assert r.exit_code == 0, r.output
    common = [
        "data",
        "export",
        "--name",
        "tiny",
        "--plan",
        "fixed-v1",
        "--subset",
        "train",
        "--format",
        "yolo",
    ]
    r = runner.invoke(app, [*common, "--out", str(tmp_path / "a")])
    v = _last_verdict(r.output)
    assert r.exit_code == 0 and "identity=source_audit" in v and "source_audit=missing" not in v
    shutil.rmtree(roots.data / "artifacts" / "source_audit")
    r = runner.invoke(app, [*common, "--out", str(tmp_path / "b")])
    v = _last_verdict(r.output)
    assert r.exit_code == 0 and "status=WARN" in v
    assert "identity=full_hash" in v and "source_audit=missing" in v


def test_renamed_env_is_a_fail_verdict(monkeypatch, tmp_path):
    new = "MLVERIFY_DATA_ROOT"
    monkeypatch.setattr("mlverify.core.paths.ENV_DATA_ROOT", new)  # what the rename makes it
    monkeypatch.delenv(new, raising=False)
    monkeypatch.setenv(ENV_RENAMED[new], str(tmp_path))
    r = runner.invoke(app, ["eval", "status", "--dataset", "d"])
    assert r.exit_code == 1
    verdict = _last_verdict(r.output)
    assert "status=FAIL" in verdict and "renamed:" in verdict


_MISSING_DATASET_ARGS = {
    "import": [
        "--importer", "coco", "--src", "nowhere", "--license", "x", "--url", "x",
        "--downloaded-at", "2026-01-01",
    ],
    "validate": [],
    "diff": ["--from", "nosuch", "--to", "nosuch2"],
    "split": ["--plan-id", "p"],
    "lineage": ["--plan", "p", "--trained-on", "train"],
    "export": ["--plan", "p", "--subset", "train", "--format", "coco", "--out", "out"],
    "labels": [
        "--plan", "p", "--subset", "train", "--file", "x.csv", "--id-field", "sample_id",
        "--id", "l1",
    ],
    "audit": [],
    "materialize": ["--mode", "npy"],
}  # fmt: skip


def _fail_data(roots, command, tmp_path, name_option="--name"):
    extra = _MISSING_DATASET_ARGS[command]
    args = ["data", command, *extra]
    if command not in ("diff",):
        args += [name_option, "nosuch"]
    if command == "import":
        args[args.index("nowhere")] = str(tmp_path / "nowhere")
    if command == "export":
        args[args.index("out")] = str(tmp_path / "out")
    return runner.invoke(app, args)


# `data lineage` on a missing dataset ends in ABORT (PlanMismatchError); the rest FAIL.
_MISSING_DATASET_STATUS = {command: "FAIL" for command in _MISSING_DATASET_ARGS} | {
    "lineage": "ABORT"
}


@pytest.mark.parametrize("command", list(_MISSING_DATASET_ARGS))
def test_data_commands_are_named_data_dot(roots, tmp_path, command):
    r = _fail_data(roots, command, tmp_path)

    status = _MISSING_DATASET_STATUS[command]
    assert f"VERDICT cmd=data.{command} status={status}" in r.output, r.output


@pytest.mark.parametrize(
    "command", ["import", "validate", "split", "lineage", "export", "audit", "materialize"]
)
def test_a_failed_data_command_names_its_dataset(roots, tmp_path, command):
    r = _fail_data(roots, command, tmp_path)

    verdict = _last_verdict(r.output)
    assert "dataset=nosuch" in verdict and "name=" not in verdict, verdict


def test_data_accepts_dataset_as_an_alias(roots, tmp_path):
    by_dataset = _fail_data(roots, "validate", tmp_path, "--dataset")
    by_name = _fail_data(roots, "validate", tmp_path, "--name")

    assert _last_verdict(by_dataset.output) == _last_verdict(by_name.output)
    assert "dataset=nosuch" in _last_verdict(by_dataset.output)


def test_data_audit_lines_are_data_audit_dot(roots, tmp_path):
    assert _import_tiny(roots, tmp_path, with_images=True).exit_code == 0

    r = runner.invoke(app, ["data", "audit", "--name", "tiny"])

    assert "cmd=data.audit.dedup" in r.output
    assert _last_verdict(r.output).startswith("VERDICT cmd=data.audit status=")


def test_reason_is_the_third_field_of_a_failure(roots, tmp_path):
    r = _fail_data(roots, "validate", tmp_path)

    assert _last_verdict(r.output).startswith("VERDICT cmd=data.validate status=FAIL reason=")


def test_a_fail_a_command_reports_as_its_result_keeps_its_own_fields(roots):
    """Grammar point 2's other half: a FAIL that is the command's answer (here a tampered
    artifact) is not raised, so its fields come in the command's own order and a reason, when
    there is one, is found by key."""
    spec = ArtifactSpec(kind="evidence", id="note-1")
    with ArtifactWriter.create(spec, data_root=roots.data) as art:
        art.write_text("note.csv", "a")
        art.commit()
    (artifact_dir(roots.data, "evidence", "note-1") / "note.csv").write_bytes(b"b")
    r = CliRunner().invoke(
        app,
        [
            "artifact",
            "verify",
            "--kind",
            "evidence",
            "--id",
            "note-1",
            "--data-root",
            str(roots.data),
        ],
    )
    assert r.exit_code == 1, r.output
    line = _last_verdict(r.output)
    assert line.startswith("VERDICT cmd=artifact.verify status=FAIL kind=evidence id=note-1 ")
    assert ' reason="mismatch: note.csv" ' in line


class _ClaimsOk(MLverifyError):
    status = "OK"  # type: ignore[assignment]


class _ClaimsBroken(MLverifyError):
    status = "BROKEN"  # type: ignore[assignment]


def test_an_error_that_claims_ok_is_an_abort(capsys):
    """A raised error must never end a command with exit 0: a status other than FAIL or ABORT
    is the error class's mistake, and the command still ends with a VERDICT."""

    def fn() -> CmdResult:
        raise _ClaimsOk("not really fine")

    with pytest.raises(typer.Exit) as ei:
        run_command("t.claims_ok", False, None, fn)
    assert ei.value.exit_code == 2
    assert "status=ABORT" in _last_verdict(capsys.readouterr().out)


def test_an_error_with_an_unknown_status_still_ends_with_a_verdict(capsys):
    def fn() -> CmdResult:
        raise _ClaimsBroken("a status nobody defined")

    with pytest.raises(typer.Exit) as ei:
        run_command("t.claims_broken", False, None, fn)
    assert ei.value.exit_code == 2
    out = capsys.readouterr().out
    assert len([line for line in out.splitlines() if line.startswith("VERDICT ")]) == 1
    assert "status=ABORT" in _last_verdict(out)
