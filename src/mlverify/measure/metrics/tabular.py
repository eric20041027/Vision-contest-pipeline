"""Classification, multi-label and regression metrics on top of scikit-learn."""

from __future__ import annotations

import math

import numpy as np
from sklearn.metrics import accuracy_score, f1_score, log_loss, roc_auc_score

from mlverify.core.errors import ValidationFailed
from mlverify.data.schema import DatasetCard
from mlverify.measure.metrics.base import gold_only, require_nonempty, require_predictions
from mlverify.measure.schema import MetricResult

EPS = 1e-15


def _names(card: DatasetCard) -> list[str]:
    return [c.name for c in card.categories]


def _cls_arrays(samples, predictions, card) -> tuple[np.ndarray, np.ndarray, list[str]]:
    names = _names(card)
    index_of = {c.id: i for i, c in enumerate(card.categories)}
    samples = require_nonempty(samples)
    samples = gold_only(samples)
    preds = require_predictions(samples, predictions)
    y_true = np.array([index_of[s.labels.cls] for s in samples], dtype=int)  # type: ignore[union-attr]
    scores = np.array([[p.scores[n] for n in names] for p in preds], dtype=float)  # type: ignore[index]
    return y_true, scores, names


class Accuracy:
    """Fraction of samples whose top-scoring class matches gold. Higher is better."""

    name, version, tasks, defaults = "accuracy", "1", frozenset({"cls"}), {}
    higher_is_better = True

    def compute(self, samples, predictions, card, params) -> MetricResult:
        y_true, scores, _ = _cls_arrays(samples, predictions, card)
        return MetricResult(
            value=float(accuracy_score(y_true, scores.argmax(axis=1))), n=len(y_true)
        )


class MacroF1:
    """Macro-averaged F1 across the classes this subset actually contains. Higher is better.

    A class with no gold instance in the subset is undefined here, not zero: it is reported as
    ``None`` and left out of the mean, the same convention ``macro_auc``, ``dice``, ``miou``
    and ``coco_map`` already follow. Folding it in as 0.0 would make a perfect prediction score
    2/3 on a 3-class card whenever the subset simply happens not to contain one of the classes
    -- and every bootstrap resample is such a subset, so the noise that reaches sigma_p and the
    judge's ``t`` would be the class lottery rather than the model. A class that IS in gold and
    was never predicted keeps its 0.0: it was there to be found and was missed.
    """

    name, version, tasks, defaults = "macro_f1", "1", frozenset({"cls"}), {}
    higher_is_better = True

    def compute(self, samples, predictions, card, params) -> MetricResult:
        y_true, scores, names = _cls_arrays(samples, predictions, card)
        labels = list(range(len(names)))
        per = f1_score(y_true, scores.argmax(axis=1), labels=labels, average=None, zero_division=0)
        in_gold = set(np.unique(y_true).tolist())
        per_class: dict[str, float | None] = {
            n: (float(v) if i in in_gold else None)
            for i, (n, v) in enumerate(zip(names, per, strict=True))
        }
        defined = [v for v in per_class.values() if v is not None]
        # `defined` is never empty: _cls_arrays refuses an empty subset (require_nonempty) and
        # one with no gold labels (gold_only), and any remaining subset has a class in it.
        return MetricResult(value=float(np.mean(defined)), per_class=per_class, n=len(y_true))


class LogLoss:
    """Multi-class cross-entropy of the predicted score distribution against gold. Lower is
    better."""

    name, version, tasks, defaults = "log_loss", "1", frozenset({"cls"}), {}
    higher_is_better = False

    def compute(self, samples, predictions, card, params) -> MetricResult:
        y_true, scores, names = _cls_arrays(samples, predictions, card)
        # Numerical guard, not input validation: without this clip, a score of exactly 0.0 for
        # the true class makes log_loss return inf. Scores outside [0, 1] are the
        # converter/ingest layer's problem, not this metric's.
        probs = np.clip(scores, EPS, 1.0)
        probs = probs / probs.sum(axis=1, keepdims=True)
        return MetricResult(
            value=float(log_loss(y_true, probs, labels=list(range(len(names))))), n=len(y_true)
        )


class MacroAuc:
    """Macro-averaged ROC AUC across multilabel classes; a class with no positive or no negative
    gold sample is skipped (undefined) rather than folded in as if it were 0 or 1. Higher is
    better."""

    name, version, tasks, defaults = "macro_auc", "1", frozenset({"multilabel"}), {}
    higher_is_better = True

    def compute(self, samples, predictions, card, params) -> MetricResult:
        names = _names(card)
        samples = require_nonempty(samples)
        preds = require_predictions(gold_only(samples), predictions)
        y_true = np.array([[s.labels.targets[n] for n in names] for s in samples], dtype=float)  # type: ignore[index]
        scores = np.array([[p.scores[n] for n in names] for p in preds], dtype=float)  # type: ignore[index]
        per_class: dict[str, float | None] = {}
        for j, n in enumerate(names):
            col = y_true[:, j]
            per_class[n] = (
                float(roc_auc_score(col, scores[:, j])) if 0 < col.sum() < len(col) else None
            )
        defined = [v for v in per_class.values() if v is not None]
        if not defined:
            raise ValidationFailed(
                "macro_auc undefined: every class is all-positive or all-negative"
            )
        return MetricResult(value=float(np.mean(defined)), per_class=per_class, n=len(samples))


def _regression_errors(samples, predictions, card) -> np.ndarray:
    names = _names(card)
    samples = require_nonempty(samples)
    preds = require_predictions(gold_only(samples), predictions)
    errors = []
    for s, p in zip(samples, preds, strict=True):
        for n in names:
            if p.targets is None or n not in p.targets:
                raise ValidationFailed(
                    f"sample {s.sample_id!r}: missing target {n!r} in prediction",
                    location=s.sample_id,
                )
            # _validate_regression (mlverify.data.tasks) rejects an unknown target name but does NOT
            # require every declared target to be present in gold, so a sample may legitimately
            # carry only some of the card's targets. This side needs the same guard as the
            # prediction side above, or a missing key here raises a bare KeyError.
            gold_targets = s.labels.targets  # type: ignore[union-attr]
            if gold_targets is None or n not in gold_targets:
                raise ValidationFailed(
                    f"sample {s.sample_id!r}: missing target {n!r} in gold labels",
                    location=s.sample_id,
                )
            errors.append(p.targets[n] - gold_targets[n])
    return np.array(errors, dtype=float)


class Rmse:
    """Root-mean-squared error of regression targets against gold. Lower is better."""

    name, version, tasks, defaults = "rmse", "1", frozenset({"regression"}), {}
    higher_is_better = False

    def compute(self, samples, predictions, card, params) -> MetricResult:
        e = _regression_errors(samples, predictions, card)
        return MetricResult(value=float(math.sqrt(np.mean(e**2))), n=len(samples))


class Mae:
    """Mean absolute error of regression targets against gold. Lower is better."""

    name, version, tasks, defaults = "mae", "1", frozenset({"regression"}), {}
    higher_is_better = False

    def compute(self, samples, predictions, card, params) -> MetricResult:
        e = _regression_errors(samples, predictions, card)
        return MetricResult(value=float(np.mean(np.abs(e))), n=len(samples))
