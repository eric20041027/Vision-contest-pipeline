"""Metric contract and registry.

A metric must work on any subset of samples (bootstrap needs it).
"""

from __future__ import annotations

import re
from typing import Protocol

from mlverify.core.errors import RegistryError, ValidationFailed
from mlverify.data.schema import DatasetCard, Sample
from mlverify.measure.schema import MetricResult, Prediction

# A registry name reaches the VERDICT line as part of a field NAME (`eval status` writes
# `sigma[<metric>/<method>]=`), and `Verdict.line()` escapes values but not names -- a space or
# an `=` in one produces a line no reader can parse. The same shape as `core.paths.validate_name`
# asks of a plan or run id, for the same reason: the string has to survive being written down.
REGISTRY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def check_registry_name(kind: str, name: str) -> None:
    if not REGISTRY_NAME.fullmatch(name):
        raise RegistryError(
            f"{kind} name {name!r} is not usable: names must match {REGISTRY_NAME.pattern} "
            "(they appear as VERDICT field names, which are never escaped)"
        )


class Metric(Protocol):
    name: str
    version: str
    tasks: frozenset[str]
    defaults: dict[str, str]
    # False for metrics where a lower value is better (log_loss, rmse, mae). The judge (Task 11)
    # reads this to decide whether a positive delta means "improved".
    higher_is_better: bool = True

    def compute(
        self,
        samples: list[Sample],
        predictions: dict[str, Prediction],
        card: DatasetCard,
        params: dict[str, str],
    ) -> MetricResult: ...


METRICS: dict[str, Metric] = {}


def register_metric(metric: Metric) -> None:
    check_registry_name("metric", metric.name)
    if metric.name in METRICS:
        raise RegistryError(f"metric {metric.name!r} already registered")
    if not hasattr(metric, "higher_is_better"):
        raise RegistryError(
            f"metric {metric.name!r} does not declare higher_is_better; "
            "a plugin metric must set it explicitly"
        )
    METRICS[metric.name] = metric


def get_metric(name: str) -> Metric:
    try:
        return METRICS[name]
    except KeyError:
        raise RegistryError(f"unknown metric {name!r}; known: {sorted(METRICS)}") from None


def applicable_metrics(task: str) -> list[str]:
    return [name for name, m in METRICS.items() if task in m.tasks]


# The characters a reading id is built with (`params_key` joins `k=v` with `,`, `reading_id` joins
# its fields with `|`, the ledger is one row per line).
_PARAM_FORBIDDEN = (",", "=", "|", chr(10), chr(13))


def effective_params(metric: Metric, params: dict[str, str]) -> dict[str, str]:
    """Metric defaults overridden by the given params; unknown keys are the user's mistake, and so
    is a key or value holding a character the reading id is built with."""
    unknown = sorted(set(params) - set(metric.defaults))
    if unknown:
        raise ValidationFailed(
            f"metric {metric.name!r} has no params {unknown}; known: {sorted(metric.defaults)}"
        )
    merged = {**metric.defaults, **params}
    for key, value in merged.items():
        if any(ch in text for text in (key, value) for ch in _PARAM_FORBIDDEN):
            raise ValidationFailed(
                f"invalid: param {key!r} of metric {metric.name!r} contains one of , = | or a "
                "line break; a reading's id is built from params as `k=v,k=v` joined with `|`, "
                "so two different parameter sets could get the same id"
            )
    return merged


def params_key(params: dict[str, str]) -> str:
    return ",".join(f"{k}={params[k]}" for k in sorted(params))


def gold_only(samples: list[Sample]) -> list[Sample]:
    missing = [s.sample_id for s in samples if s.labels is None]
    if missing:
        raise ValidationFailed(
            f"{len(missing)} samples have no gold labels (e.g. {missing[:3]}); "
            "evaluate on gold-only subsets",
            location=missing[0],
        )
    return samples


def require_predictions(
    samples: list[Sample], predictions: dict[str, Prediction]
) -> list[Prediction]:
    missing = [s.sample_id for s in samples if s.sample_id not in predictions]
    if missing:
        raise ValidationFailed(
            f"missing prediction for {len(missing)} samples (e.g. {missing[:3]})",
            location=missing[0],
        )
    return [predictions[s.sample_id] for s in samples]


def require_nonempty(samples: list[Sample]) -> list[Sample]:
    """An empty subset must fail loudly. Left unchecked, rmse/mae silently return nan (a numpy
    ``RuntimeWarning`` that pydantic then serialises as JSON ``null``, breaking every later
    ``readings.jsonl`` load) while the other four metrics crash with a raw numpy/sklearn
    exception (``AxisError`` / ``IndexError``) instead of a located, actionable error. A split
    whose rounded ratios take an eval subset down to zero samples (``SubsetSpec.ratio`` allows
    0.0) is exactly how this happens in practice.
    """
    if not samples:
        raise ValidationFailed("subset has no samples to score; check the plan's split ratios")
    return samples
