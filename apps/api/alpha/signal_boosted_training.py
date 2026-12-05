"""Optional nonlinear research models for the existing staggered windows."""

from dataclasses import dataclass

import numpy as np

from .signal_dense_training import BUY, HOLD, SELL, date_weights, design
from .signal_outcomes import outcome_label
from .signal_parameter_model import ACTIONS


POLICY = "block-weighted-boosted-signals-v1"
MIN_BLOCKS = 8
MIN_CLASS_ROWS = 20


def training_fields(batches, band):
    sizes = np.array([len(batch.symbols) for batch in batches])
    weights = np.repeat(date_weights(batches) / sizes, sizes)
    labels = np.array([
        ACTIONS.index(outcome_label(value, band)) for batch in batches for value in batch.returns
    ])
    return design(batches), labels, weights


def equal_outcome_mass(labels, weights):
    totals = np.bincount(labels, weights=weights)
    return weights / totals[labels]


def fit_classifier(features, labels, weights):
    from sklearn.ensemble import HistGradientBoostingClassifier

    model = HistGradientBoostingClassifier(
        learning_rate=.06, max_iter=40, max_leaf_nodes=7, max_bins=63,
        min_samples_leaf=max(24, len(labels) // 50), l2_regularization=3,
        early_stopping=False, random_state=0,
    )
    return model.fit(features, labels, sample_weight=weights * len(weights) / weights.sum())


@dataclass(frozen=True)
class TrainingFit:
    classifier: object
    direction: object | None

    def predict(self, batch):
        features = design([batch])
        full = self.classifier.predict_proba(features)
        conditional = self.direction.predict_proba(features)[:, 1] if self.direction is not None else None
        return full, conditional


def fit_boosted(batches, band, *, train_direction=False):
    if len({batch.block for batch in batches}) < MIN_BLOCKS:
        return None
    features, labels, weights = training_fields(batches, band)
    if np.bincount(labels, minlength=len(ACTIONS)).min() < MIN_CLASS_ROWS:
        return None
    multiclass = fit_classifier(features, labels, weights)
    if not train_direction:
        return TrainingFit(multiclass, None)
    moved = labels != HOLD
    direction = (labels[moved] == BUY).astype(int)
    equal_mass = equal_outcome_mass(direction, weights[moved])
    return TrainingFit(multiclass, fit_classifier(features[moved], direction, equal_mass))


def with_direction(reference, up):
    """Use conditional direction with the reference's original Hold probability."""
    result = reference.copy()
    move = 1 - reference[HOLD]
    result[BUY] = move * up
    result[SELL] = move * (1 - up)
    return result
