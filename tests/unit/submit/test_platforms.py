import dataclasses
import json
import logging
import os
import subprocess
import sys
import time
from datetime import timedelta

import pytest

from mlverify.core.errors import MLverifyError, PlatformError, PlatformTimeout, ValidationFailed
from mlverify.core.proc import default_runner, timed_runner
from mlverify.core.time import parse_stamp, stamp
from mlverify.submit.platforms import (
    PlatformList,
    PlatformSubmission,
    as_platform_list,
    get_platform,
    kaggle,
    merge_warnings,
    with_cli_warnings,
)
from mlverify.submit.platforms import kaggle as kaggle_mod
from mlverify.submit.platforms.base import redact
from mlverify.submit.platforms.kaggle import parse_date, parse_score, parse_submissions
from mlverify.submit.schema import Artifact, Gate, Pairing, PlatformProfile, Staged
from submit_fixtures import OUTDATED_WARNING

SECRET = "fakesecretfakesecretfakesecret1234"
STAMP = "2026-09-05T00:00:00.000Z"
NOW = parse_stamp("2026-09-25T08:00:00.000Z")
LIST = [
    "fake-kaggle",
    "competitions",
    "submissions",
    "--format",
    "json",
    "--page-size",
    "200",
    "c1",
]
# Kaggle CLI 2.2.4 answers a code submission with the server's message alone
# (competition_submit_code; -q drops the rest): no success phrase, no ref. Its words were
# never recorded -- any text without those two is the real shape.
KERNEL_REPLY = "Your submission was queued"


@pytest.fixture
def no_wait(monkeypatch):
    """Read-backs look at once, at a fixed now."""
    monkeypatch.setattr(kaggle, "READBACK_DELAYS", tuple(0.0 for _ in kaggle.READBACK_DELAYS))
    monkeypatch.setattr(kaggle, "utc_now", lambda: NOW)


def _listing(*rows):
    """One ``competitions submissions --format json`` answer from ``(ref, description,
    minutes before NOW)`` rows."""
    items = [
        {
            "ref": ref,
            "fileName": "submission.csv",
            "date": stamp(NOW - timedelta(minutes=ago)),
            "description": description,
            "status": "pending",
        }
        for ref, description, ago in rows
    ]
    return 0, json.dumps(items) if items else "No submissions found", ""  # 2.2.4's empty list


def _profile(**over):
    base = dict(
        dataset="t",
        eval_dataset="d",
        plan_id="p",
        sealed_subset="holdout",
        platform="kaggle",
        competition="c1",
        board_rule="best",
        metric="accuracy",
        writer="scores_csv",
        kaggle_command=["fake-kaggle"],
        created_at=STAMP,
    )
    return PlatformProfile(**{**base, **over})


def _staged(kind="file"):
    artifact = (
        Artifact(
            kind="file",
            path="submission.csv",
            bytes=3,
            sha256="a" * 64,
            md5="b" * 32,
            writer="scores_csv",
            writer_version="1",
            rows=1,
            samples=1,
            missing=0,
        )
        if kind == "file"
        else Artifact(
            kind="kernel",
            kernel="u/nb",
            version=7,
            output="submission.csv",
            weights=[{"run": "e", "sha256": "c" * 64}],
        )
    )
    return Staged(
        submission_id="S1",
        dataset="t",
        kind="candidate",
        eval_run="e",
        test_run="t1" if kind == "file" else None,
        pairing=Pairing(mode="single" if kind == "file" else "kernel"),
        artifact=artifact,
        gate=Gate(admission="PASS"),
        profile_sha256="p" * 64,
        staged_at=STAMP,
        mlverify_version="0",
    )


class FakeRunner:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, args):
        self.calls.append(args)
        code, out, err = self.responses.pop(0)
        return subprocess.CompletedProcess(args, code, out, err)


def test_redact():
    assert redact(f"KAGGLE_KEY={SECRET} done") == "KAGGLE_KEY=<redacted>"
    assert redact("Authorization: Bearer abc.def") == "Authorization=<redacted>"
    assert redact("token: xyz") == "token=<redacted>"
    assert redact(f"echo {SECRET}") == "echo <redacted>"
    assert redact("short id S1 ok") == "short id S1 ok"


def test_manual_platform_refuses(tmp_path):
    p = get_platform("manual")
    with pytest.raises(ValidationFailed, match="manual_platform"):
        p.upload(_staged(), tmp_path / "s.csv", "S1", _profile(platform="manual"), None)
    with pytest.raises(ValidationFailed, match="manual_platform"):
        p.list_submissions(_profile(platform="manual"), None)


def test_a_platform_list_holds_what_the_platform_listed_and_what_the_cli_warned():
    sub = PlatformSubmission("1", "s.csv", STAMP, "S1", None, None, "pending", None)
    listed = PlatformList([sub], ("Warning: a",))
    assert (listed.submissions, listed.warnings) == ([sub], ("Warning: a",))
    assert PlatformList([sub]).warnings == ()
    with pytest.raises(dataclasses.FrozenInstanceError):
        listed.warnings = ()  # type: ignore[misc]
    assert as_platform_list(listed) is listed
    wrapped = as_platform_list([sub])  # a platform written against the old contract
    assert wrapped == PlatformList([sub], ())


def test_merge_warnings_drops_repeats_and_keeps_the_order_of_first_sight():
    assert merge_warnings() == ()
    assert merge_warnings(("b", "a"), (), ["a", "c"], ("b",)) == ("b", "a", "c")
    assert merge_warnings(iter(["x", "x"])) == ("x",)


def test_kaggle_upload_commands_and_outcomes(tmp_path, no_wait):
    p = get_platform("kaggle")
    art = tmp_path / "submission.csv"
    art.write_text("id\n", encoding="utf-8")
    runner = FakeRunner([(0, f"KAGGLE_KEY={SECRET}\nSuccessfully submitted to c1", "")])
    res = p.upload(_staged(), art, "S1 note", _profile(), runner)
    assert res.confirmed and res.platform_ref is None and SECRET not in res.detail
    assert runner.calls == [  # the success phrase confirms it: no read-back
        ["fake-kaggle", "competitions", "submit", "-f", str(art), "-m", "S1 note", "-q", "c1"]
    ]
    # a failed CLI is read back (VCP-047): nothing listed, so nothing was submitted
    looks = [_listing()] * len(kaggle.READBACK_DELAYS)
    runner = FakeRunner([(1, "", f"401 Unauthorized key={SECRET}"), *looks])
    with pytest.raises(PlatformError, match=r"upload_failed: kaggle CLI failed \(exit 1\)") as ei:
        p.upload(_staged(), art, "S1", _profile(), runner)
    assert SECRET not in str(ei.value)
    assert ei.value.fields == {"exit_code": 1, "readback": "not_listed"}
    assert ei.value.status == "FAIL" and runner.calls[1:] == [LIST] * len(looks)


def _kernel_upload(runner):
    return get_platform("kaggle").upload(
        _staged("kernel"), None, "S1", _profile(submission_kind="kernel"), runner
    )


def test_kaggle_kernel_upload_confirms_by_reading_the_submission_back(no_wait):
    runner = FakeRunner(
        [
            (0, KERNEL_REPLY, ""),
            _listing(
                (51234, "S1", 0.05),
                (51233, "S10 other", 0.5),
                (51232, "S2 same as S1 + tta", 0.5),  # names S1, but it is S2's
                (50000, "S1", 60 * 24),
            ),
        ]
    )
    res = _kernel_upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (True, "51234", "matched")
    assert res.detail == KERNEL_REPLY
    assert runner.calls[0][:9] == [
        "fake-kaggle",
        "competitions",
        "submit",
        "-k",
        "u/nb",
        "-v",
        "7",
        "-f",
        "submission.csv",
    ]
    assert runner.calls[1:] == [LIST]


def test_a_submission_the_list_shows_late_is_confirmed_on_a_later_look(no_wait):
    # CLI 2.2.4 answers an empty list in plain text: a look with nothing in it, not a failure
    runner = FakeRunner([(0, KERNEL_REPLY, ""), _listing(), _listing((51234, "S1 note", 0))])
    res = _kernel_upload(runner)
    assert (res.platform_ref, res.readback) == ("51234", "matched")
    assert runner.calls[1:] == [LIST, LIST]


@pytest.mark.parametrize(
    "listed",
    [
        (50000, "S1", 60 * 24),
        (50000, "S1", 5),  # an earlier upload of S1, listed while this one is not yet
        (50000, "S1", -5),  # stamped after the window closed
        (50000, "S2 same as S1", 0),
    ],
    ids=["a-day-ago", "an-earlier-upload", "after-the-window", "another-ids-description"],
)
def test_an_upload_the_list_never_shows_stays_unconfirmed(no_wait, listed):
    looks = len(kaggle.READBACK_DELAYS)
    runner = FakeRunner([(0, KERNEL_REPLY, ""), *[_listing(listed)] * looks])
    res = _kernel_upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (False, None, "not_listed")
    assert res.detail == KERNEL_REPLY and runner.calls[1:] == [LIST] * looks


def test_the_window_opens_before_the_cli_started_and_closes_after_it_returned(no_wait, monkeypatch):
    """A big file can keep the CLI busy for minutes; the window is its whole run, give or take
    READBACK_SKEW, not a span around either end."""
    looks = len(kaggle.READBACK_DELAYS)
    for ago, outcome in ((-1, "matched"), (-11, "matched"), (3, "not_listed"), (-13, "not_listed")):
        clock = iter([NOW, NOW + timedelta(minutes=10)])  # the CLI started, then returned
        monkeypatch.setattr(kaggle, "utc_now", lambda clock=clock: next(clock))
        runner = FakeRunner([(0, KERNEL_REPLY, ""), *[_listing((7, "S1", ago))] * looks])
        assert _kernel_upload(runner).readback == outcome, ago


def test_two_uploads_of_one_id_in_the_window_confirm_neither(no_wait):
    runner = FakeRunner([(0, KERNEL_REPLY, ""), _listing((51234, "S1", 0), (51230, "S1 b", 1))])
    res = _kernel_upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (False, None, "ambiguous")
    assert len(runner.calls) == 2  # another look cannot make two into one
    # one submission listed twice (a page boundary moved) is still one submission
    runner = FakeRunner([(0, KERNEL_REPLY, ""), _listing((51234, "S1", 0), (51234, "S1", 0))])
    assert _kernel_upload(runner).platform_ref == "51234"


OUT_OF_RANGE = {"ref": 1, "fileName": "s.csv", "date": "0001-01-01T00:00:00+01:00"}


@pytest.mark.parametrize(
    "answer",
    [
        (2, "", f"503 Service Unavailable key={SECRET}"),
        (0, "<html>", ""),
        (0, json.dumps([{"date": "2026-09-25T08:00:00Z"}]), ""),
        (0, json.dumps([{**OUT_OF_RANGE, "description": "S1"}]), ""),  # OverflowError
    ],
    ids=["exit-2", "not-json", "missing-key", "date-out-of-range"],
)
def test_a_failing_read_back_leaves_the_upload_unconfirmed_instead_of_failing(
    no_wait, answer, caplog, monkeypatch
):
    monkeypatch.setattr(
        logging.getLogger("mlverify"), "propagate", True
    )  # setup_logging turns it off
    runner = FakeRunner([(0, KERNEL_REPLY, ""), answer])
    with caplog.at_level(logging.WARNING, logger="mlverify"):
        res = _kernel_upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (False, None, "failed")
    assert res.detail == KERNEL_REPLY
    assert len(runner.calls) == 2  # a list that fails is not asked again
    assert "kaggle read-back failed" in caplog.text and SECRET not in caplog.text


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (OSError("kaggle vanished"), "failed"),
        (RuntimeError("anything at all"), "failed"),
        (subprocess.TimeoutExpired(["kaggle"], 120), "failed"),  # a list that hung (VCP-047)
        (KeyboardInterrupt(), "interrupted"),
    ],
)
def test_a_read_back_cut_short_still_returns_the_upload(no_wait, error, outcome):
    """The CLI accepted the upload: a missing CLI, any error, or a Ctrl+C during the read-back
    stops the confirmation only, so the ledger row is still written."""
    calls = []

    def runner(args):
        calls.append(args)
        if len(calls) == 1:
            return subprocess.CompletedProcess(args, 0, KERNEL_REPLY, "")
        raise error

    res = _kernel_upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (False, None, outcome)
    assert len(calls) == 2


def test_a_printed_submission_ref_confirms_without_reading_back(no_wait):
    # Kaggle CLIs after 2.2.4 print the ref ahead of the server's message.
    runner = FakeRunner([(0, f"Submission ref: 51234\n{KERNEL_REPLY}", "")])
    res = _kernel_upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (True, "51234", None)
    assert res.detail == KERNEL_REPLY and len(runner.calls) == 1


def test_a_file_the_cli_could_not_submit_fails_although_the_cli_exited_0(tmp_path, no_wait):
    """CLI 2.2.4 exits 0 when the file never reached Kaggle: nothing was submitted, so there is
    nothing to read back and no row to write."""
    art = tmp_path / "submission.csv"
    art.write_text("id\n", encoding="utf-8")
    runner = FakeRunner([(0, "Could not submit to competition", "")])
    with pytest.raises(PlatformError, match="upload_failed") as ei:
        get_platform("kaggle").upload(_staged(), art, "S1", _profile(), runner)
    assert ei.value.status == "FAIL" and len(runner.calls) == 1


def test_kaggle_command_must_exist_without_a_runner(tmp_path):
    with pytest.raises(MLverifyError, match="kaggle_not_found"):
        get_platform("kaggle").list_submissions(_profile(kaggle_command=["no-such-exe-xyz"]), None)


def test_parse_submissions_shapes_and_paging():
    rows = [
        {
            "ref": 11,
            "fileName": "submission.csv",
            "date": "2026-08-31T21:28:00Z",
            "description": "S1",
            "status": "complete",
            "publicScore": "0.79",
            "privateScore": None,
            "submittedBy": "eric",
        },
        {"fileName": "x.csv", "date": "2026-08-31 22:00:00", "publicScore": ""},
    ]
    subs, token, _ = parse_submissions(json.dumps(rows))
    assert token is None and len(subs) == 2
    assert subs[0].platform_ref == "11" and subs[0].public == 0.79 and subs[0].private is None
    assert subs[0].at == "2026-08-31T21:28:00.000Z" and subs[0].submitted_by == "eric"
    assert subs[1].platform_ref and subs[1].public is None and subs[1].submitted_by is None
    subs, token, _ = parse_submissions(json.dumps({"submissions": rows[:1], "nextPageToken": "p2"}))
    assert token == "p2" and len(subs) == 1
    with pytest.raises(ValidationFailed, match="platform_response") as ei:
        parse_submissions(json.dumps([{"date": "2026-08-31T21:28:00Z"}]))
    assert ei.value.fields == {"key": "fileName"}
    with pytest.raises(ValidationFailed, match="not JSON"):
        parse_submissions("<html>")
    assert parse_submissions("No submissions found\n") == ([], None, ())  # CLI 2.2.4, no JSON
    assert parse_score("null", "publicScore") is None and parse_score(0.5, "x") == 0.5
    with pytest.raises(ValidationFailed, match="unparsable score"):
        parse_score("n/a", "publicScore")
    assert parse_date("2026-08-31T21:28:00+02:00") == "2026-08-31T19:28:00.000Z"
    with pytest.raises(ValidationFailed, match="unparsable date"):
        parse_date("yesterday")


OUTDATED = OUTDATED_WARNING  # what CLI 2.2.4 printed ahead of its JSON (tests/submit_fixtures.py)


def test_warning_lines_ahead_of_the_answer_are_skipped_and_logged(caplog):
    rows = [{"ref": 11, "fileName": "submission.csv", "date": "2026-08-31T21:28:00Z"}]
    with caplog.at_level(logging.WARNING, logger="mlverify"):
        subs, token, warnings = parse_submissions(f"{OUTDATED}\n{json.dumps(rows)}\n")
    assert [s.platform_ref for s in subs] == ["11"] and token is None and warnings == (OUTDATED,)
    assert "outdated `kaggle` version" in caplog.text
    two = f"{OUTDATED}\n\n  Warning: {SECRET}\n" + json.dumps({"submissions": rows})
    with caplog.at_level(logging.WARNING, logger="mlverify"):
        assert len(parse_submissions(two)[0]) == 1
    assert "Warning: <redacted>" in caplog.text and SECRET not in caplog.text
    assert parse_submissions(f"{OUTDATED}\nNo submissions found\n") == ([], None, (OUTDATED,))


def test_parse_returns_the_redacted_warning_lines_it_skipped():
    rows = [{"ref": 11, "fileName": "submission.csv", "date": "2026-08-31T21:28:00Z"}]
    text = f"{OUTDATED}\n\n  Warning: {SECRET}\n{json.dumps(rows)}"
    subs, token, warnings = parse_submissions(text)
    assert len(subs) == 1 and token is None and warnings == (OUTDATED, "Warning: <redacted>")
    assert parse_submissions(json.dumps(rows))[2] == ()


@pytest.mark.parametrize(
    "text",
    [
        f"Error: 401 Unauthorized\n{json.dumps([])}",
        f"{OUTDATED}\nsomething else\n{json.dumps([])}",
        f"{OUTDATED}\n",
        f"{json.dumps([])}\n{OUTDATED}\n",
    ],
)
def test_only_warning_lines_before_the_answer_are_skipped(text):
    """Any other line, a warning without an answer, or a warning after it is still not JSON."""
    with pytest.raises(ValidationFailed, match="not JSON"):
        parse_submissions(text)


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_sync_reads_a_list_the_cli_prefixed_with_a_warning(newline):
    """RSNA's ``submit sync`` failed with ``platform_response: not JSON`` on such answers: the CLI
    warns ahead of every page, and ahead of its word that there are none."""
    page1 = json.dumps(
        {
            "submissions": [{"fileName": "a.csv", "date": "2026-09-01T00:00:00Z"}],
            "nextPageToken": "t2",
        }
    )
    page2 = json.dumps([{"fileName": "b.csv", "date": "2026-09-02T00:00:00Z"}])
    runner = FakeRunner([(0, f"{OUTDATED}{newline}{page}", "") for page in (page1, page2)])
    p = get_platform("kaggle")
    listed = p.list_submissions(_profile(), runner)
    assert [s.file_name for s in listed.submissions] == ["a.csv", "b.csv"]
    runner = FakeRunner([(0, f"{OUTDATED}{newline}No submissions found{newline}", "")])
    assert p.list_submissions(_profile(), runner).submissions == []


def _two_pages():
    page1 = json.dumps(
        {
            "submissions": [{"fileName": "a.csv", "date": "2026-09-01T00:00:00Z"}],
            "nextPageToken": "t2",
        }
    )
    page2 = json.dumps([{"fileName": "b.csv", "date": "2026-09-02T00:00:00Z"}])
    return page1, page2


def test_a_warning_printed_on_every_page_is_one_line():
    page1, page2 = _two_pages()
    runner = FakeRunner([(0, f"{OUTDATED}\n{page}", "") for page in (page1, page2)])
    listed = get_platform("kaggle").list_submissions(_profile(), runner)
    assert isinstance(listed, PlatformList) and listed.warnings == (OUTDATED,)
    assert [s.file_name for s in listed.submissions] == ["a.csv", "b.csv"]


def test_warnings_of_different_pages_keep_the_order_they_first_appeared_in():
    page1, page2 = _two_pages()
    runner = FakeRunner(
        [
            (0, f"Warning: maintenance tonight\n{OUTDATED}\n{page1}", ""),
            (0, f"{OUTDATED}\nWarning: maintenance tonight\nWarning: rate limited\n{page2}", ""),
        ]
    )
    listed = get_platform("kaggle").list_submissions(_profile(), runner)
    assert listed.warnings == ("Warning: maintenance tonight", OUTDATED, "Warning: rate limited")
    clean = FakeRunner([(0, page, "") for page in _two_pages()])
    assert get_platform("kaggle").list_submissions(_profile(), clean).warnings == ()


def test_a_later_page_that_fails_keeps_the_warnings_of_the_pages_before_it():
    """Page one printed a warning and was read; page two fails. The warning is a fact about the
    CLI the command already learned, so it rides on the error for the VERDICT's count."""
    page1, _ = _two_pages()
    runner = FakeRunner([(0, f"{OUTDATED}\n{page1}", ""), (2, "", f"boom {SECRET}")])
    with pytest.raises(PlatformError, match="kaggle CLI failed") as ei:
        get_platform("kaggle").list_submissions(_profile(), runner)
    assert ei.value.cli_warnings == (OUTDATED,)
    assert ei.value.fields == {"exit_code": 2} and SECRET not in str(ei.value)


def test_a_later_page_that_times_out_keeps_the_warnings_of_the_pages_before_it():
    page1, _ = _two_pages()
    pages = iter([f"{OUTDATED}\n{page1}", None])

    def runner(args):
        page = next(pages)
        if page is None:
            raise subprocess.TimeoutExpired(args, 120.0)
        return subprocess.CompletedProcess(args, 0, page, "")

    with pytest.raises(PlatformTimeout) as ei:
        get_platform("kaggle").list_submissions(_profile(), runner)
    assert ei.value.cli_warnings == (OUTDATED,)


def test_the_warnings_an_error_already_carries_follow_the_earlier_pages_each_line_once():
    page1, _ = _two_pages()
    pages = iter([f"Warning: maintenance tonight\n{OUTDATED}\n{page1}"])

    def runner(args):
        try:
            return subprocess.CompletedProcess(args, 0, next(pages), "")
        except StopIteration:
            raise PlatformError(
                "wrapper failed", cli_warnings=(OUTDATED, "Warning: rate limited")
            ) from None

    with pytest.raises(PlatformError, match="wrapper failed") as ei:
        get_platform("kaggle").list_submissions(_profile(), runner)
    assert ei.value.cli_warnings == (
        "Warning: maintenance tonight",
        OUTDATED,
        "Warning: rate limited",
    )


def test_a_first_page_that_fails_carries_no_warnings():
    runner = FakeRunner([(2, "", "boom")])
    with pytest.raises(PlatformError) as ei:
        get_platform("kaggle").list_submissions(_profile(), runner)
    assert ei.value.cli_warnings == ()


def test_a_list_that_never_ends_keeps_the_warnings_it_collected(monkeypatch):
    monkeypatch.setattr(kaggle, "MAX_PAGES", 2)
    endless = json.dumps(
        {
            "submissions": [{"fileName": "a.csv", "date": "2026-09-01T00:00:00Z"}],
            "nextPageToken": "again",
        }
    )
    runner = FakeRunner([(0, f"{OUTDATED}\n{endless}", "")] * 2)
    with pytest.raises(PlatformError, match="kept paging") as ei:
        get_platform("kaggle").list_submissions(_profile(), runner)
    assert ei.value.cli_warnings == (OUTDATED,)


def test_parse_submissions_redacts_platform_strings():
    rows = [
        {
            "ref": 7,
            "fileName": SECRET,
            "date": "2026-08-31T21:28:00Z",
            "status": SECRET,
            "submittedBy": SECRET,
        }
    ]
    subs, _, _ = parse_submissions(json.dumps(rows))
    sub = subs[0]
    assert SECRET not in sub.file_name and "<redacted>" in sub.file_name
    assert SECRET not in sub.status and "<redacted>" in sub.status
    assert sub.submitted_by is not None
    assert SECRET not in sub.submitted_by and "<redacted>" in sub.submitted_by


def test_an_errored_code_submission_as_cli_2_2_4_lists_it():
    """VCP-048: the shape observed on 2026-10-09 -- COMPLETE, both scores empty strings, and no
    error field in the JSON at all."""
    row = {
        "ref": 90000001,
        "fileName": "submission.csv",
        "date": "2026-01-02T03:04:05.678000",
        "description": "S1 hidden rerun",
        "status": "SubmissionStatus.COMPLETE",
        "publicScore": "",
        "privateScore": "",
    }
    [sub], _, _ = parse_submissions(json.dumps([row]))
    assert (sub.platform_ref, sub.at) == ("90000001", "2026-01-02T03:04:05.678Z")
    assert (sub.public, sub.private, sub.status) == (None, None, "SubmissionStatus.COMPLETE")
    assert sub.errored is True


@pytest.mark.parametrize(
    ("status", "public", "private", "errored"),
    [
        ("SubmissionStatus.COMPLETE", "0.8", "", False),
        ("SubmissionStatus.COMPLETE", "", "", True),
        ("SubmissionStatus.COMPLETE", "", "0.7", False),  # a private score alone is a score
        ("SubmissionStatus.ERROR", "", "", True),
        ("SubmissionStatus.ERROR", "0.8", None, False),  # a score wins: it is a scored entry
        ("SubmissionStatus.PENDING", "", "", False),
        ("complete", "", None, True),  # the older lower-case form
        ("complete", "0.79", None, False),
        ("error", None, None, True),
        ("pending", None, None, False),
        ("", "", "", False),
        (None, "", "", False),  # no status key at all
        ("SubmissionStatus.CANCELLED", "", "", False),  # a status mlverify does not know
    ],
)
def test_errored_is_set_only_for_error_or_complete_without_a_score(
    status, public, private, errored
):
    row = {"ref": 1, "fileName": "submission.csv", "date": "2026-10-09T00:00:00Z"}
    for key, value in (("status", status), ("publicScore", public), ("privateScore", private)):
        if value is not None:
            row[key] = value
    [sub], _, _ = parse_submissions(json.dumps([row]))
    assert sub.errored is errored
    if errored:
        assert sub.public is None and sub.private is None


def test_a_platform_submission_is_not_errored_unless_a_platform_says_so():
    sub = PlatformSubmission("1", "s.csv", STAMP, "S1", None, None, "complete", None)
    assert sub.errored is False


def test_parse_submissions_ref_zero_is_not_the_sha_fallback():
    rows = [{"ref": 0, "fileName": "x.csv", "date": "2026-08-31T21:28:00Z"}]
    subs, _, _ = parse_submissions(json.dumps(rows))
    assert subs[0].platform_ref == "0"


@pytest.mark.parametrize("ref", [" 7", "7 ", "7\n", "a\x00b"])
def test_parse_submissions_refuses_a_ref_that_could_never_be_matched(ref):
    rows = [{"ref": ref, "fileName": "x.csv", "date": "2026-08-31T21:28:00Z"}]
    with pytest.raises(ValidationFailed, match="^platform_response: ") as seen:
        parse_submissions(json.dumps(rows))
    assert seen.value.fields == {"key": "ref"}


def test_parse_submissions_keeps_the_hash_fallback_for_an_empty_ref_and_a_inner_space():
    base = {"fileName": "x.csv", "date": "2026-08-31T21:28:00Z"}
    for ref in ("", None):
        subs, _, _ = parse_submissions(json.dumps([{**base, "ref": ref}]))
        assert len(subs[0].platform_ref) == 16
    subs, _, _ = parse_submissions(json.dumps([{**base, "ref": "a b"}]))
    assert subs[0].platform_ref == "a b"


def test_kaggle_list_pages_to_the_end():
    p = get_platform("kaggle")
    page1 = json.dumps(
        {
            "submissions": [{"fileName": "a.csv", "date": "2026-09-01T00:00:00Z"}],
            "nextPageToken": "t2",
        }
    )
    page2 = json.dumps([{"fileName": "b.csv", "date": "2026-09-02T00:00:00Z"}])
    runner = FakeRunner([(0, page1, ""), (0, page2, "")])
    subs = p.list_submissions(_profile(), runner).submissions
    assert [s.file_name for s in subs] == ["a.csv", "b.csv"]
    assert runner.calls[1][-2:] == ["--page-token", "t2"]
    assert runner.calls[0][:6] == [
        "fake-kaggle",
        "competitions",
        "submissions",
        "--format",
        "json",
        "--page-size",
    ]
    runner = FakeRunner([(2, "", f"boom {SECRET}")])
    with pytest.raises(PlatformError) as ei:
        p.list_submissions(_profile(), runner)
    assert SECRET not in str(ei.value)


def test_parse_errors_redact_the_raw_value():
    with pytest.raises(ValidationFailed, match="unparsable score") as ei:
        parse_score(f"key={SECRET}", "publicScore")
    assert SECRET not in str(ei.value)
    with pytest.raises(ValidationFailed, match="unparsable date") as ei:
        parse_date(f"token: {SECRET}")
    assert SECRET not in str(ei.value)


def test_failure_message_falls_back_to_stdout(tmp_path):
    p = get_platform("kaggle")
    art = tmp_path / "submission.csv"
    art.write_text("id\n", encoding="utf-8")
    runner = FakeRunner([(1, f"denied on stdout key={SECRET}", " \n")])
    with pytest.raises(PlatformError, match="denied on stdout") as ei:
        p.upload(_staged(), art, "S1", _profile(), runner)
    assert SECRET not in str(ei.value)


# --- VCP-047: a failed CLI is read back; known refs are looked past; lists time out -----------

CLI_DOWN = (1, "", f"('Connection aborted.', RemoteDisconnected('closed')) key={SECRET}")
LOOKS = len(kaggle.READBACK_DELAYS)
TWO_IN_THE_WINDOW = _listing((51234, "S1", 0), (51230, "S1 b", 1))
ONLY_THE_KNOWN_ONE = _listing((51234, "S1", 0))


def _upload(runner, *, known=frozenset()):
    return get_platform("kaggle").upload(
        _staged("kernel"), None, "S1", _profile(submission_kind="kernel"), runner, known_refs=known
    )


def test_a_failed_cli_is_read_back_and_an_upload_the_list_shows_is_returned(no_wait):
    runner = FakeRunner([CLI_DOWN, _listing((51234, "S1", 0))])
    res = _upload(runner)
    assert (res.confirmed, res.platform_ref, res.readback) == (True, "51234", "matched")
    assert res.exit_code == 1 and runner.calls[1:] == [LIST]
    assert "Connection aborted" in res.detail and SECRET not in res.detail


@pytest.mark.parametrize(
    ("answers", "known", "word", "outcome"),
    [
        ([_listing()] * LOOKS, frozenset(), "upload_failed", "not_listed"),
        ([TWO_IN_THE_WINDOW], frozenset(), "upload_unconfirmed", "ambiguous"),
        ([(2, "", f"503 key={SECRET}")], frozenset(), "upload_unconfirmed", "failed"),
        ([ONLY_THE_KNOWN_ONE] * LOOKS, frozenset({"51234"}), "upload_unconfirmed", "known_ref"),
    ],
    ids=["not-listed", "ambiguous", "list-failed", "only-a-known-ref"],
)
def test_a_failed_cli_the_list_does_not_settle_fails(no_wait, answers, known, word, outcome):
    runner = FakeRunner([CLI_DOWN, *answers])
    with pytest.raises(PlatformError, match=rf"{word}: kaggle CLI failed \(exit 1\)") as ei:
        _upload(runner, known=known)
    assert ei.value.fields == {"exit_code": 1, "readback": outcome}
    assert ei.value.status == "FAIL" and SECRET not in str(ei.value)


def test_a_failed_cli_whose_read_back_is_interrupted_fails_unconfirmed(no_wait):
    calls = []

    def runner(args):
        calls.append(args)
        if len(calls) == 1:
            return subprocess.CompletedProcess(args, 1, "", "connection reset")
        raise KeyboardInterrupt

    with pytest.raises(PlatformError, match="upload_unconfirmed:") as ei:
        _upload(runner)
    assert ei.value.fields == {"exit_code": 1, "readback": "interrupted"}


def test_a_read_back_looks_past_the_refs_the_ledger_holds(no_wait):
    """spec 2026-10-04 §6.1: a --force re-send while the earlier upload is still listed."""
    earlier = _listing((51230, "S1", 1))
    both = _listing((51230, "S1", 1), (51234, "S1 again", 0))
    res = _upload(FakeRunner([(0, KERNEL_REPLY, ""), earlier, both]), known=frozenset({"51230"}))
    assert res.confirmed and res.exit_code == 0
    assert (res.platform_ref, res.readback) == ("51234", "matched")


# --- spec 2026-10-30 §4: the warnings the CLI printed while the upload was read back ----------


def _warned(answer):
    """A list answer the CLI printed behind its outdated warning."""
    code, out, err = answer
    return code, f"{OUTDATED}\n{out}", err


def test_read_back_warnings_ride_the_upload_result(no_wait):
    runner = FakeRunner([(0, KERNEL_REPLY, ""), _warned(_listing((51234, "S1", 0)))])
    res = _kernel_upload(runner)
    assert res.confirmed and res.cli_warnings == (OUTDATED,)
    clean = _kernel_upload(FakeRunner([(0, KERNEL_REPLY, ""), _listing((51234, "S1", 0))]))
    assert clean.confirmed and clean.cli_warnings == ()
    printed = _kernel_upload(FakeRunner([(0, f"Submission ref: 51234\n{KERNEL_REPLY}", "")]))
    assert printed.confirmed and printed.cli_warnings == ()  # nothing was read back


def test_a_warning_on_every_look_of_a_read_back_is_one_line(no_wait):
    answers = [(0, KERNEL_REPLY, ""), _warned(_listing()), _warned(_listing((51234, "S1", 0)))]
    res = _kernel_upload(FakeRunner(answers))
    assert (res.platform_ref, res.cli_warnings) == ("51234", (OUTDATED,))


def test_a_failed_cli_the_list_shows_returns_the_warnings_it_read(no_wait):
    res = _upload(FakeRunner([CLI_DOWN, _warned(_listing((51234, "S1", 0)))]))
    assert (res.confirmed, res.exit_code, res.cli_warnings) == (True, 1, (OUTDATED,))


def test_a_failed_upload_carries_its_read_back_warnings(no_wait):
    runner = FakeRunner([CLI_DOWN, *[(0, f"{OUTDATED}\nNo submissions found", "")] * LOOKS])
    with pytest.raises(PlatformError, match="upload_failed:") as ei:
        _upload(runner)
    assert ei.value.cli_warnings == (OUTDATED,)
    assert ei.value.fields == {"exit_code": 1, "readback": "not_listed"}


def test_a_read_back_cut_short_keeps_the_warnings_of_the_looks_before_it(no_wait):
    runner = FakeRunner([CLI_DOWN, _warned(_listing()), (2, "", "503 Service Unavailable")])
    with pytest.raises(PlatformError, match="upload_unconfirmed:") as ei:
        _upload(runner)
    assert ei.value.fields["readback"] == "failed" and ei.value.cli_warnings == (OUTDATED,)


def test_a_look_whose_later_page_fails_keeps_the_warnings_of_its_earlier_pages(no_wait):
    """The look reads page one (a warning, a next-page token), page two fails: the upload is
    left unconfirmed, and the warning page one printed is not dropped with the half-read look."""
    page1, _ = _two_pages()
    runner = FakeRunner(
        [(0, KERNEL_REPLY, ""), (0, f"{OUTDATED}\n{page1}", ""), (2, "", "503 Service Unavailable")]
    )
    res = _kernel_upload(runner)
    assert (res.confirmed, res.readback, res.cli_warnings) == (False, "failed", (OUTDATED,))


def test_a_platform_error_carries_no_warnings_unless_given_some():
    assert PlatformError("x").cli_warnings == ()
    err = PlatformError("x", location="y", fields={"a": 1}, cli_warnings=(OUTDATED,))
    assert (err.cli_warnings, err.fields, err.location) == ((OUTDATED,), {"a": 1}, "y")
    assert PlatformTimeout("t").cli_warnings == ()


def test_every_mlverify_error_can_carry_cli_warnings_and_with_cli_warnings_never_overrides():
    """spec 2026-11-01 §4.1: the warning lines ride on any mlverify error; ``with_cli_warnings``
    merges lines (each once) and sets the count only when the failure has not said one itself."""
    assert MLverifyError("x").cli_warnings == ()
    assert ValidationFailed("x", cli_warnings=("a",)).cli_warnings == ("a",)
    e = PlatformError("y", fields={"exit_code": 1}, cli_warnings=("b",))
    assert with_cli_warnings(e, ["c", "b"]) is e and e.cli_warnings == ("b", "c")
    assert e.fields == {"exit_code": 1, "cli_warnings": 2}
    f = MLverifyError("z", fields={"cli_warnings": 7})
    assert with_cli_warnings(f, ["d"]).fields["cli_warnings"] == 7 and f.cli_warnings == ("d",)


@pytest.mark.parametrize(
    "body",
    [
        "not json",
        '[{"date": "2026-09-05T00:00:00Z"}]',  # fileName missing
        '[{"fileName": "a.csv", "date": "2026-09-05T00:00:00Z", "publicScore": "abc"}]',
    ],
)
def test_a_page_that_fails_to_parse_carries_its_warning_lines(body):
    """The page's lines ride on the error, but its count does not: only ``sync`` and ``upload``
    write ``fields["cli_warnings"]``, after every page has had its say."""
    with pytest.raises(ValidationFailed, match="^platform_response:") as ei:
        parse_submissions(f"{OUTDATED}\n{body}")
    assert ei.value.cli_warnings == (OUTDATED,) and "cli_warnings" not in ei.value.fields


def test_a_bad_later_page_carries_the_warnings_of_every_page():
    page1 = json.dumps({"submissions": [], "nextPageToken": "t2"})
    runner = FakeRunner(
        [
            (0, f"{OUTDATED}\n{page1}", ""),
            (0, f"{OUTDATED}\nWarning: maintenance tonight\nnot json", ""),
        ]
    )
    with pytest.raises(ValidationFailed, match="not JSON") as ei:
        get_platform("kaggle").list_submissions(_profile(), runner)
    assert ei.value.cli_warnings == (OUTDATED, "Warning: maintenance tonight")
    assert "cli_warnings" not in ei.value.fields


def test_a_list_that_hangs_is_cut_off_after_the_timeout(monkeypatch):
    """spec 2026-10-04 §6.3: every list call gets LIST_TIMEOUT seconds, and a real child that
    overruns it is killed."""
    assert kaggle.LIST_TIMEOUT == 120.0
    monkeypatch.setattr(kaggle, "LIST_TIMEOUT", 0.5)
    profile = _profile(kaggle_command=[sys.executable, "-c", "import time; time.sleep(5)"])
    with pytest.raises(
        PlatformTimeout, match="no answer to `competitions submissions` within 0.5 s"
    ):
        get_platform("kaggle").list_submissions(profile, None)


# A wrapper (a `uv tool` shim, say) runs the real program as a child that keeps the pipes open.
# The child beats into a file for at most 30 s, so a survivor would end by itself.
BEAT = (
    "import sys, time\n"
    "for _ in range(600):\n"
    "    open(sys.argv[1], 'a').write('.')\n"
    "    time.sleep(0.05)\n"
)
WRAPPER = f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {BEAT!r}, sys.argv[1]])\n"


def test_a_timeout_ends_the_whole_process_tree(tmp_path):
    """spec 2026-10-04 §6.3: a wrapper whose child outlives the limit is cut off at the limit,
    and the child does not keep running. The limit leaves a slow runner time for two
    interpreter start-ups before the first beat."""
    beat = tmp_path / "beat"
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        timed_runner(3.0)([sys.executable, "-c", WRAPPER, str(beat)])
    assert time.monotonic() - started < 10  # waiting for the child would have taken 30 s
    assert beat.exists(), "the child never started within the limit"
    time.sleep(0.3)  # a moment for the kill to land, then see whether the child still beats
    beats = beat.stat().st_size
    time.sleep(0.5)
    assert beat.stat().st_size == beats


def test_a_timed_child_is_in_no_new_group_on_windows_and_in_a_new_session_on_posix(monkeypatch):
    """A child in a new Windows process group ignores Ctrl+C, and the wait for it cannot be
    interrupted, so Ctrl+C would do nothing until the call ended. ``taskkill /T`` finds the tree
    by parent pid and needs no group. On POSIX the child leads a new session: ``killpg`` ends
    it, and the caller's wait is interrupted by Ctrl+C either way."""
    spawned = []
    real = subprocess.Popen

    def spy(*args, **kwargs):
        spawned.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    timed_runner(30)([sys.executable, "-c", "pass"])
    [kwargs] = spawned
    if sys.platform == "win32":
        assert not kwargs.get("creationflags", 0) & subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        assert kwargs["start_new_session"] is True


def test_a_root_the_tree_kill_missed_is_still_ended(monkeypatch):
    """Should ``taskkill`` or ``killpg`` leave the child running, ``proc.kill()`` ends it, so the
    call still returns at the limit rather than when the child is done."""
    if sys.platform == "win32":
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1))
    else:
        monkeypatch.setattr(os, "killpg", lambda pid, sig: None)
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        timed_runner(0.5)([sys.executable, "-c", "import time; time.sleep(20)"])
    assert time.monotonic() - started < 10  # waiting for the child would have taken 20 s


def test_a_call_that_finishes_in_time_returns_what_default_runner_returns():
    """The tree-kill rewrite leaves alone what a call that ends before the limit returns."""
    code = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
    args = [sys.executable, "-c", code]
    timed, plain = timed_runner(30)(args), default_runner(args)
    assert timed.returncode == 3 and timed.stdout.strip() == "out" and timed.stderr.strip() == "err"
    assert (timed.args, timed.returncode, timed.stdout, timed.stderr) == (
        plain.args,
        plain.returncode,
        plain.stdout,
        plain.stderr,
    )


def test_kaggle_runs_the_program_found_on_path(monkeypatch):
    """The real runner gets the resolved path; the command the platform layer records keeps the
    configured name."""
    calls = []
    monkeypatch.setattr(kaggle_mod, "resolve_program", lambda name: "/opt/bin/kaggle")
    monkeypatch.setattr(
        kaggle_mod,
        "default_runner",
        lambda args: calls.append(args) or subprocess.CompletedProcess(args, 0, "", ""),
    )
    command, runner = kaggle_mod._command(_profile(kaggle_command=["kaggle"]), None)
    runner([*command, "competitions", "list"])
    assert command == ["kaggle"]
    assert calls == [["/opt/bin/kaggle", "competitions", "list"]]
