"""Metric registry. Importing this package registers the built-in metrics in a fixed order."""

from mlverify.measure.metrics.base import (
    METRICS,
    Metric,
    applicable_metrics,
    check_registry_name,
    effective_params,
    get_metric,
    params_key,
    register_metric,
)
from mlverify.measure.metrics.coco_map import CocoMap
from mlverify.measure.metrics.seg import Dice, MIoU
from mlverify.measure.metrics.tabular import Accuracy, LogLoss, MacroAuc, MacroF1, Mae, Rmse

for _metric in (
    CocoMap(),
    Accuracy(),
    MacroF1(),
    LogLoss(),
    MacroAuc(),
    Rmse(),
    Mae(),
    Dice(),
    MIoU(),
):
    register_metric(_metric)

__all__ = [
    "METRICS",
    "Metric",
    "applicable_metrics",
    "check_registry_name",
    "effective_params",
    "get_metric",
    "params_key",
    "register_metric",
]
