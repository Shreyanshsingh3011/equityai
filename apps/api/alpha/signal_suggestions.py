"""Private three-way predictions with a separate agreement rule for suggestions."""
from math import isfinite

from .signal_outcomes import HOLD_BAND_PCT
from .signal_parameter_model import ACTIONS
from .signal_probabilities import BLEND_MODEL

POLICY = "three-action-consensus-v1"
EXPERTS = ("return_distribution", "two_stage")
MIN_GAP = .05


def _values(values):
    if set(values) != set(ACTIONS) or any(
        isinstance(p, bool) or not isfinite(p) or not 0 <= p <= 1 for p in values.values()
    ) or abs(sum(values.values()) - 1) > 1e-8:
        raise ValueError("Expected normalized Buy, Sell and Hold probabilities")
    return values


def _winner(values):
    first, second, _ = sorted(ACTIONS, key=values.get, reverse=True)
    gap = values[first] - values[second]
    return (first if gap > 1e-12 else None), gap


def suggest(horizon, forecasts, *, balanced=None):
    """Keep a range prediction distinct from abstaining on weak or conflicting evidence."""
    if balanced is None:
        balanced = horizon == "swing"
    if horizon not in HOLD_BAND_PCT or not set((*EXPERTS, BLEND_MODEL)).issubset(forecasts):
        raise ValueError("Incomplete forecast or unknown horizon")
    prior = _values(forecasts[BLEND_MODEL])
    first, second = (_values(forecasts[k]) for k in EXPERTS)
    scores = {k: .5*prior[k] + .25*first[k] + .25*second[k] for k in ACTIONS}
    if balanced and "settled_frequency" not in forecasts:
        raise ValueError("Missing settled class frequencies")
    frequency = _values(forecasts["settled_frequency"]) if balanced else None

    def adjust(values):
        if not balanced:
            return values
        ratios = {a: values[a] / max(.10, frequency[a]) for a in ACTIONS}
        total = sum(ratios.values())
        return {a: ratios[a]/total for a in ACTIONS}

    decision_scores = adjust(scores)
    prediction, gap = _winner(decision_scores)
    votes = {k: _winner(adjust(forecasts[k]))[0] for k in EXPERTS}
    if prediction is None:
        reason = "tied_scores"
    elif gap + 1e-12 < MIN_GAP:
        reason = "small_margin"
    elif any(vote != prediction for vote in votes.values()):
        reason = "models_disagree"
    else:
        reason = "agreement"
    return {
        "prediction": prediction, "suggestion": prediction if reason == "agreement" else None,
        "reason": reason, "model_votes": votes, "scores": scores, "margin": gap,
        "decision_scores": decision_scores, "balanced": balanced,
        "hold_band_pct": HOLD_BAND_PCT[horizon],
    }
