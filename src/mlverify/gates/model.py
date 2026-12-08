"""The vocabulary of `mlverify next`: the steps of a contest, the gate each belongs to, and the two
small records the rules pass around."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from mlverify.backup.ledger import BackupLedger
from mlverify.submit.ledger import SubmissionLedger
from mlverify.submit.schema import PlatformProfile

Step = Literal["audit", "split", "baseline", "claim", "judge", "stage", "upload", "final", "backup"]

STEP_GATE: dict[Step, int] = {
    "audit": 1,
    "split": 1,
    "baseline": 2,
    "claim": 3,
    "judge": 4,
    "stage": 4,
    "upload": 5,
    "final": 6,
    "backup": 7,
}

GATE_NAMES: dict[int, str] = {
    1: "data",
    2: "baseline",
    3: "claim",
    4: "admission",
    5: "upload",
    6: "final",
    7: "backup",
}


@dataclass(frozen=True)
class Item:
    """One thing left to do: what it is about, the command to run, and why."""

    step: Step
    subject: str
    command: str
    why: str
    then: str | None = None

    @property
    def gate(self) -> int:
        return STEP_GATE[self.step]


@dataclass(frozen=True)
class Held:
    """A claim `next` has no command for, and why: every step it could suggest costs something
    that is a person's to give up (another claim, or a PASS)."""

    subject: str
    why: str


@dataclass(frozen=True)
class TestSide:
    """The test dataset of a contest: its platform profile and the two ledgers beside it."""

    __test__ = False  # not a pytest class, whatever its name says

    name: str
    profile: PlatformProfile
    ledger: SubmissionLedger | None  # None exactly when adopt_needed
    adopt_needed: bool
    backup: BackupLedger
    # params key of the profile metric's effective params: the one a sealed reading must carry
    sealed_params_key: str
