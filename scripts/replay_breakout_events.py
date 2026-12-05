"""Evaluate compressed, volume-confirmed retests on their actual issue dates."""

from collections import Counter, defaultdict

from alpha.signal_chart_structure import PREFIX, breakout_candidates, chart_structure_inputs
from alpha.signal_outcomes import ACTION_BY_VIEW, action_accuracy, outcome_label
from scripts.replay_market_accuracy import benchmark_from_history


VIEWS = {action: view for view, action in ACTION_BY_VIEW.items()}
QUALIFIED = "pattern_" + PREFIX + "qualified_retest"


def event_replay(histories, sessions, evaluation_from, window, band_pct):
    rates = {symbol: {day: bar["close"] for day, bar in history.items()} for symbol, history in histories.items()}
    benchmark = benchmark_from_history(rates, sessions)
    rows = []
    exclusions = Counter()
    events = defaultdict(list)
    for symbol, history in histories.items():
        prices = rates[symbol]
        for index in breakout_candidates(history, sessions):
            issued = sessions[index]
            if issued < evaluation_from:
                continue
            measures = chart_structure_inputs(history, sessions, index)
            direction = measures.get(QUALIFIED, 0)
            if not direction:
                continue
            entry, exit_ = index + 1, index + 1 + window
            if exit_ >= len(sessions):
                exclusions["unsettled_events"] += 1
                continue
            batch = events[index]
            before = sessions[index - 20]
            if not all(day in prices for day in (before, sessions[entry], sessions[exit_])):
                exclusions["missing_price_endpoints"] += 1
                continue
            past = prices[issued] / prices[before]
            market = benchmark[issued] / benchmark[before]
            row = {
                "symbol": symbol,
                "issued_on": issued,
                "settled_on": sessions[exit_],
                "action": "buy" if direction > 0 else "sell",
                "market_aligned": direction * (past / market - 1) > 0,
                "trailing_20_session_momentum": outcome_label(past - 1, band_pct / 100),
                "realized_return": prices[sessions[exit_]] / prices[sessions[entry]] - 1,
            }
            batch.append(row)
            rows.append(row)

    def metrics(sample):
        return {
            "signal_dates": len({row["issued_on"] for row in sample}),
            "breakout_retest": action_accuracy(
                [(VIEWS[row["action"]], row["realized_return"]) for row in sample], band_pct,
            ),
            "momentum_on_same_calls": action_accuracy(
                [(VIEWS[row["trailing_20_session_momentum"]], row["realized_return"]) for row in sample], band_pct,
            ),
            "always_buy_on_same_calls": action_accuracy(
                [("bullish", row["realized_return"]) for row in sample], band_pct,
            ),
        }

    # Keep the earliest eligible issue date and skip dates sharing its holding period.
    separated = []
    previous_exit = -1
    windows = 0
    for index, batch in sorted(events.items()):
        if index + 1 <= previous_exit:
            continue
        separated.extend(batch)
        previous_exit = index + 1 + window
        windows += 1
    aligned = [row for row in rows if row["market_aligned"]]
    return {
        "all_settled_events": metrics(rows),
        "market_aligned_events": metrics(aligned),
        "non_overlapping_events": metrics(separated),
        "non_overlapping_windows": windows,
        "non_overlapping_windows_scored": len({row["issued_on"] for row in separated}),
        "exclusions": dict(exclusions),
    }, sorted(rows, key=lambda row: (row["issued_on"], row["symbol"]))
