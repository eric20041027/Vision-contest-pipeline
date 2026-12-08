"""A platform without an API: people upload, ``mlverify submit record`` writes it down."""

from __future__ import annotations

from pathlib import Path

from mlverify.core.errors import ValidationFailed
from mlverify.submit.platforms.base import PlatformList, Runner, UploadResult
from mlverify.submit.schema import PlatformProfile, Staged


class ManualPlatform:
    name = "manual"

    def upload(
        self,
        staged: Staged,
        artifact: Path | None,
        message: str,
        profile: PlatformProfile,
        runner: Runner | None,
        *,
        known_refs: frozenset[str] = frozenset(),
    ) -> UploadResult:
        raise ValidationFailed(
            "manual_platform: this profile has no upload API; upload by hand, then "
            "`mlverify submit record --id ... --at ...`"
        )

    def list_submissions(self, profile: PlatformProfile, runner: Runner | None) -> PlatformList:
        raise ValidationFailed(
            "manual_platform: nothing to read back from; use `mlverify submit score`"
        )
