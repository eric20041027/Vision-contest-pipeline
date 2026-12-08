"""Error hierarchy. Every error carries the VERDICT status the CLI should report."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mlverify.core.log import FieldValue


class MLverifyError(Exception):
    """Base class. ``status`` is the VERDICT status; ``location`` points at the offending data.

    ``fields`` are extra VERDICT fields the failure itself wants machine-readable: the CLI
    renders them beside ``reason=``, so a caller can grep for what went wrong instead of
    parsing the message (spec 9's guardrail abort is the case this exists for).

    ``cli_warnings`` are the warning lines a platform CLI printed in the answers the command read
    before it failed (a Kaggle upload's read-back, spec 2026-10-30 §4.1; a submissions list that
    broke on a later page or could not be parsed, spec 2026-11-01 §4.1): redacted, for the
    VERDICT's count -- ``fields`` stay what the failure itself says. Any mlverify error can carry
    them, so a command never changes an error's class (and with it the ``reason=`` word) just to
    report them.
    """

    status: str = "ABORT"

    def __init__(
        self,
        message: str,
        *,
        location: str | None = None,
        fields: dict[str, FieldValue] | None = None,
        cli_warnings: tuple[str, ...] = (),
    ) -> None:
        super().__init__(message)
        self.location = location
        self.fields: dict[str, FieldValue] = dict(fields or {})
        self.cli_warnings: tuple[str, ...] = cli_warnings

    def __str__(self) -> str:
        base = super().__str__()
        return f"{base} (at {self.location})" if self.location else base


class ValidationFailed(MLverifyError):
    """Input data violates the schema or task rules. Actionable by the user."""

    status = "FAIL"


class IntegrityError(MLverifyError):
    """A recorded hash no longer matches the file on disk."""

    status = "FAIL"


class RegistryError(MLverifyError):
    """Unknown or duplicate registry entry (task, importer, strategy, ...)."""


class PlanMismatchError(MLverifyError):
    """A split plan does not belong to this dataset version, or names an unknown subset."""


class SealedSubsetError(MLverifyError):
    """Attempt to read a sealed subset without an explicit, recorded unseal.

    A rule refusal the user can act on (give a reason), so it is a FAIL, not an ABORT.
    """

    status = "FAIL"


class InvariantError(MLverifyError):
    """A generator produced output that violates its own invariants (a bug, not bad input)."""


class GuardrailError(MLverifyError):
    """The anchor reading could not be reproduced: the measurement environment is suspect."""


class PlatformError(MLverifyError):
    """An external tool's CLI (kaggle, rclone) ran and failed. The message is already redacted.
    A failed submissions list carries the warning lines (``cli_warnings``) of the pages it had
    already read before the one that failed."""

    status = "FAIL"


class PlatformTimeout(PlatformError):
    """An external tool's CLI gave no answer within its time limit and was stopped. The command
    that waited names it under its own word -- ``sync_failed:`` for a submissions list."""


class AccessDeniedError(MLverifyError):
    """A role-scoped accessor refused a read the caller was not authorised for. Actionable:
    open the access with the subset in its allowed set, or stop reading it."""

    status = "FAIL"
