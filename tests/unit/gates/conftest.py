"""Fixtures shared by the `mlverify next` tests."""

from __future__ import annotations

import pytest

from mlverify.measure.metrics import METRICS, register_metric
from mlverify.measure.schema import MetricResult

PARAM_METRIC = "cls_param"


class _ParamMetric:
    """A cls metric with one param (no built-in cls metric has any), registered only for the
    duration of one test -- what a contest's ``--plugin`` metric looks like."""

    name = PARAM_METRIC
    version = "1"
    tasks = frozenset({"cls"})
    defaults = {"k": "1"}
    higher_is_better = True

    def compute(self, samples, predictions, card, params):
        return MetricResult(value=1.0, per_class=None, n=len(samples))


@pytest.fixture
def param_metric():
    """The name of a registered cls metric whose one param ``k`` defaults to ``1``."""
    register_metric(_ParamMetric())
    try:
        yield PARAM_METRIC
    finally:
        METRICS.pop(PARAM_METRIC, None)
