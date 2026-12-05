"""Compare the same price model with and without point-in-time exchange breadth."""

import csv
from collections import Counter, defaultdict
from datetime import date
from math import isfinite
from statistics import fmean

import numpy as np

from .signal_outcomes import percentage
from .signal_parameter_model import ACTIONS, MIN_INPUT_COVERAGE, design, training_design, transform
from .signal_probabilities import observed_outcome, summarize
from .signal_two_stage import REGULARIZATION, fit_two_stage, sigmoid


POLICY = "exchange-breadth-ablation-v1"
PREFIX = "breadth_"
SHARE_FIELDS = (
    "breadth_advancing_share", "breadth_positive_20_share", "breadth_advancing_share_mean20",
)
DISPERSION_FIELDS = ("breadth_dispersion", "breadth_dispersion_mean20")
FIELDS = (*SHARE_FIELDS, *DISPERSION_FIELDS)
BREADTH_PENALTY = 0.20


def read_breadth(path):
    observations = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not {"date", *FIELDS}.issubset(reader.fieldnames or []):
            raise ValueError("Breadth data needs a session date and the named breadth and dispersion columns")
        for row in reader:
            session = date.fromisoformat(row["date"])
            if session in observations:
                raise ValueError(f"Duplicate market breadth date {session}")
            values = {key: float(row[key]) for key in FIELDS if row[key]}
            for key, value in values.items():
                if not isfinite(value) or value < 0 or (key in SHARE_FIELDS and value > 1):
                    raise ValueError(f"Invalid {key} on {session}")
            observations[session] = values
    return observations


def breadth_inputs(observations, known_day, stock):
    breadth = observations.get(known_day, {})
    # Use the session that was known at the cutoff. Do not bridge holes or
    # replace missing dispersion with a calm-market zero.
    if any(key not in breadth for key in FIELDS):
        return {}
    values = breadth.copy()
    if "stock_relative_return_20" in stock:
        values["breadth_participation_x_momentum"] = (
            (breadth["breadth_positive_20_share"] - 0.5) * stock["stock_relative_return_20"]
        )
    if "stock_beta_63" in stock:
        values["breadth_dispersion_x_beta"] = breadth["breadth_dispersion_mean20"] * (stock["stock_beta_63"] - 1)
    return values


def class_probabilities(move_direction):
    move, up = move_direction.T
    return np.column_stack((move * up, move * (1 - up), 1 - move))


def walk_forward_breadth(calls, archive, hold_band_pct, *, observe=None):
    band = hold_band_pct / 100
    groups = defaultdict(list)
    for call in calls:
        if FIELDS[0] in call.context:
            groups[call.issued_on.replace(day=1)].append(call)
    available = sorted(
        (call for call in [*archive, *calls] if FIELDS[0] in call.context),
        key=lambda call: call.settled_on,
    )
    index = 0
    forecasts = []
    active = set()
    correct_by_date = defaultdict(Counter)
    for month, sample in sorted(groups.items()):
        while index < len(available) and available[index].settled_on < month:
            index += 1
        training = available[:index]
        data = training_design(training, [call.inputs | call.context for call in training], band)
        if data is None:
            continue
        keys, medians, scales, matrix, _, _, labels = data
        breadth = np.array([key.startswith(PREFIX) for key in keys])
        if not breadth.any():
            continue
        core = np.r_[True, ~breadth]
        active.update(keys[breadth].tolist())
        raw = design([call.inputs | call.context for call in sample], keys)
        supported = np.isfinite(raw[:, ~breadth]).mean(axis=1) >= MIN_INPUT_COVERAGE
        features = transform(raw, medians, scales)
        dates = Counter(call.issued_on for call in training)
        weights = np.array([1 / dates[call.issued_on] for call in training])
        moved, rose = labels != ACTIONS.index("hold"), labels == ACTIONS.index("buy")
        penalties = np.r_[0, np.where(breadth, BREADTH_PENALTY, REGULARIZATION)]
        with_breadth = fit_two_stage(matrix, moved, rose, sample_weights=weights, regularization=penalties)
        price_only = fit_two_stage(matrix[:, core], moved, rose, sample_weights=weights)
        augmented = class_probabilities(sigmoid(features @ with_breadth))
        control = class_probabilities(sigmoid(features[:, core] @ price_only))
        for call, ready, left, right in zip(sample, supported, augmented, control):
            if not ready:
                continue
            models = {"with_breadth": left, "price_only": right}
            forecasts.append((call, models))
            actual = observed_outcome(call, band)
            results = correct_by_date[call.issued_on]
            results["calls"] += 1
            results["with_breadth"] += int(left.argmax() == actual)
            results["price_only"] += int(right.argmax() == actual)
            if observe is not None:
                observe(call, models)
    date_changes = [
        (day, row["with_breadth"] - row["price_only"], row["calls"])
        for day, row in sorted(correct_by_date.items())
    ]
    trimmed = list(date_changes)
    if trimmed:
        trimmed.remove(max(trimmed, key=lambda row: row[1] / row[2]))
    return {
        "policy": POLICY,
        "eligible_calls": len(calls),
        "calls_with_breadth": sum(len(group) for group in groups.values()),
        "matched_calls": len(forecasts),
        "coverage_pct": percentage(len(forecasts), len(calls)),
        "active_breadth_inputs": sorted(active),
        "models": {name: summarize(forecasts, name, len(calls), hold_band_pct) for name in ("with_breadth", "price_only")},
        "date_comparison": {
            "improved": sum(delta > 0 for _, delta, _ in date_changes),
            "tied": sum(delta == 0 for _, delta, _ in date_changes),
            "worse": sum(delta < 0 for _, delta, _ in date_changes),
            "equal_weight_uplift_pp": fmean(delta / n * 100 for _, delta, n in date_changes) if date_changes else None,
            "equal_weight_uplift_pp_excluding_best_date": fmean(delta / n * 100 for _, delta, n in trimmed) if trimmed else None,
        },
    }
