from datetime import date, timedelta
from importlib import import_module
from pathlib import Path
import sys

import numpy as np

from alpha.signal_parameter_model import ParameterCall
from alpha.signal_earnings import EarningsFiling

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
replay = import_module("scripts.replay_stock_transformer")


def test_market_tokens_exclude_prices_breadth_and_filings_from_after_the_patch_cutoff():
    start = date(2024, 1, 1)
    sessions = [start + timedelta(days=index) for index in range(150)]
    indices = {day: offset for offset, day in enumerate(sessions)}
    series = {day: 100 + index / 5 for day, index in indices.items()}
    histories = {"TEST": {day: {"close": close, "volume": 1000} for day, close in series.items()}}
    anchor = sessions[130]
    call = ParameterCall(anchor, sessions[-1], "mixed", .50, {"stock_return_20": .02})
    left = replay.market_tokens(call, "TEST", histories, {"TEST": series}, series, sessions, indices, {}, {})
    updated = {day: value * (2 if day > anchor else 1) for day, value in series.items()}
    revised = ParameterCall(anchor, sessions[-1], "mixed", -call.stock_return, call.inputs)
    breadth = {day: dict.fromkeys(replay.BREADTH_FIELDS, .80) for day in sessions[131:]}
    filings = {"TEST": [
        EarningsFiling(date(2023, 3, 31), date(2023, 4, 15), 100, 20),
        EarningsFiling(date(2024, 3, 31), sessions[131], 200, 100),
    ]}
    right = replay.market_tokens(revised, "TEST", histories, {"TEST": updated}, updated, sessions, indices, breadth, filings)
    assert left.shape == (replay.PATCHES, len(replay.FEATURES))
    np.testing.assert_equal(left, right)
    assert np.isfinite(left[:, replay.FEATURES.index("patch_stock_return")]).all()


def test_walk_forward_transformer_trains_only_on_returns_already_settled(monkeypatch):
    def call(issue, end):
        return ParameterCall(issue, end, "mixed", .05, {"metric": 1})

    january = call(date(2023, 1, 5), date(2023, 4, 1))
    march = call(date(2023, 3, 1), date(2023, 3, 25))
    april = call(date(2023, 4, 10), date(2023, 5, 12))
    july = call(date(2023, 7, 14), date(2023, 8, 14))
    model_training = []

    class Model:
        parameter_count = 5

        def predict_proba(self, sequence):
            return np.tile([.6, .2, .2], (len(sequence), 1))

    def fit(tokens, labels, dates):
        model_training.append(list(dates))
        return Model()

    monkeypatch.setattr("alpha.signal_transformer.fit_transformer", fit)
    monkeypatch.setattr(replay, "MIN_ROWS", 1)
    monkeypatch.setattr(replay, "MIN_DATES", 1)
    monkeypatch.setattr(replay, "linear_comparator", lambda _, sample, __: np.tile([.6, .2, .2], (len(sample), 1)))
    tokens = {id(row): np.ones((8, 2)) for row in (january, march, april, july)}
    details = {id(row): {} for row in (april, july)}
    report, _ = replay.walk_forward([january, march], [april, july], tokens, details, 2)
    assert model_training[0] == [march.issued_on.toordinal()]
    assert set(model_training[1]) == {row.issued_on.toordinal() for row in (january, march, april)}
    assert report["matched_calls"] == 2


def test_broader_pretraining_excludes_outcomes_that_settle_at_the_holdout(monkeypatch):
    cutoff = date(2023, 1, 1)
    before = ParameterCall(date(2022, 10, 12), date(2022, 12, 30), "mixed", .10, {})
    late = ParameterCall(date(2022, 11, 10), cutoff, "mixed", -.20, {})
    tokens = {id(call): np.ones((8, 2)) for call in (before, late)}
    monkeypatch.setattr(replay, "build_replay", lambda *_: ([before, late], [], {}, {}, tokens))
    monkeypatch.setattr(replay, "MIN_ROWS", 1)
    monkeypatch.setattr(replay, "MIN_DATES", 1)
    checkpoint = object()

    def fit(values, labels, dates):
        assert len(values) == 1
        assert labels.tolist() == [0]
        assert dates.tolist() == [before.issued_on.toordinal()]
        return checkpoint

    monkeypatch.setattr("alpha.signal_transformer.fit_transformer", fit)
    trained, report = replay.pretrain({}, "test", cutoff, "swing", {}, {})
    assert trained is checkpoint
    assert report["last_settled_on"] < cutoff
