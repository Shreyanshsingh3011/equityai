from datetime import date, timedelta

import numpy as np
import pytest

from alpha import signal_market_breadth as breadth
from alpha.signal_parameter_model import ParameterCall
from alpha.signal_two_stage import fit_binary


def test_breadth_lookup_uses_the_exact_available_session():
    first = date(2024, 6, 1)
    later = first + timedelta(days=3)
    rows = {first: dict.fromkeys(breadth.FIELDS, .55), later: dict.fromkeys(breadth.FIELDS, .80)}
    assert breadth.breadth_inputs(rows, first + timedelta(days=1), {}) == {}
    values = breadth.breadth_inputs(rows, first, {"stock_relative_return_20": .10})
    assert values["breadth_advancing_share"] == .55
    assert values["breadth_participation_x_momentum"] == pytest.approx(.005)
    assert "breadth_dispersion_x_beta" not in values


def test_sample_weighted_probabilities_do_not_overweight_a_date_with_more_stocks():
    matrix = np.ones((5, 1))
    labels = np.array([0, 0, 0, 0, 1])
    daily_weight = np.array([.25, .25, .25, .25, 1.0])
    assert fit_binary(matrix, labels, sample_weights=daily_weight)[0] == pytest.approx(0)
    assert fit_binary(matrix, labels)[0] == pytest.approx(np.log(.25))


def test_breadth_walk_forward_excludes_training_outcomes_settled_in_the_test_month(monkeypatch):
    def call(issued, settled):
        return ParameterCall(issued, settled, "mixed", 0, {"market": 1}, dict.fromkeys(breadth.FIELDS, .5))

    prior = call(date(2025, 1, 12), date(2025, 4, 1))
    april = call(date(2025, 4, 4), date(2025, 5, 16))
    may = call(date(2025, 5, 17), date(2025, 6, 20))
    training_calls = []

    def no_fit(rows, inputs, band):
        training_calls.append(rows)
        return None

    monkeypatch.setattr(breadth, "training_design", no_fit)
    result = breadth.walk_forward_breadth([april, may], [prior], 2)
    assert training_calls == [[], [prior]]
    assert result["calls_with_breadth"] == 2
    assert result["matched_calls"] == 0
