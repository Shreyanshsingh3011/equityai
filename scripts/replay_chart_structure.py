"""Compare chart measurements with the incumbent on fixed, matched price windows."""

from collections import Counter
from dataclasses import replace
from statistics import fmean

from alpha.signal_chart_structure import chart_structure_inputs
from alpha.signal_outcomes import outcome_label, percentage
from alpha.signal_probabilities import summarize, walk_forward_probabilities


POLICY = "chart-structure-ablation-v1"
INCUMBENTS = {"swing": "two_stage", "long_term": "return_distribution"}
VARIANTS = ("incumbent", "chart_structure", "equal_weight")


def score(rows, name, eligible, band):
    summary = summarize(rows, name, eligible, band)
    accuracy = summary["accuracy"]
    matrix = accuracy["confusion_matrix_predicted_by_observed"]
    recall = {
        action: percentage(counts[action], sum(values[action] for values in matrix.values()))
        for action, counts in matrix.items()
    }
    summary["class_recall_pct"] = recall
    summary["balanced_accuracy_pct"] = fmean(recall.values()) if None not in recall.values() else None
    summary["matched_coverage_pct"] = percentage(len(rows), eligible)
    return summary


def replay_chart_structure(train, test, details, charts, horizon, window, band, evaluation_from):
    incumbent = INCUMBENTS[horizon]
    core, augmented = {}, {}

    def chart_call(call):
        return replace(call, inputs=call.inputs | charts.get(id(call), {}))

    def capture_chart(call, forecasts):
        augmented[originals[id(call)]] = forecasts[incumbent]

    walk_forward_probabilities(
        test, train, band, window,
        observe=lambda call, forecasts: core.update({id(call): forecasts[incumbent]}),
    )
    chart_test = [chart_call(call) for call in test]
    originals = {id(candidate): id(call) for call, candidate in zip(test, chart_test)}
    walk_forward_probabilities(
        chart_test, [chart_call(call) for call in train], band, window, observe=capture_chart,
    )
    matches = [
        (call, {
            "incumbent": core[id(call)],
            "chart_structure": augmented[id(call)],
            "equal_weight": (core[id(call)] + augmented[id(call)]) / 2,
        })
        for call in test if id(call) in core and id(call) in augmented
    ]
    # Development outcomes must already have settled when the evaluation starts.
    development = [(call, choices) for call, choices in matches if call.settled_on < evaluation_from]
    final = [(call, choices) for call, choices in matches if call.issued_on >= evaluation_from]
    development_count = sum(call.settled_on < evaluation_from for call in test)
    final_count = sum(call.issued_on >= evaluation_from for call in test)
    development_scores = {name: score(development, name, development_count, band) for name in VARIANTS}
    chosen = "incumbent"
    if (development_scores[chosen]["balanced_accuracy_pct"] is not None and
            len({call.issued_on for call, _ in development}) >= 5):
        chosen = max(
            VARIANTS,
            key=lambda name: (
                development_scores[name]["balanced_accuracy_pct"],
                -development_scores[name]["brier_score"],
            ),
        )

    for call, choices in final:
        row = details[id(call)]
        row["actual"] = outcome_label(call.stock_return, band / 100)
        for name, probabilities in choices.items():
            row.update({f"{name}_{action}": float(value)
                        for action, value in zip(("buy", "sell", "hold"), probabilities)})
    return {
        "policy": POLICY,
        "incumbent_model": incumbent,
        "evaluation_from": evaluation_from,
        "selected_on_development": chosen,
        "development": development_scores,
        "holdout": {name: score(final, name, final_count, band) for name in VARIANTS},
        "holdout_chart_input_rows": sum(bool(charts.get(id(call))) for call, _ in final),
        "holdout_chart_feature_rows": dict(Counter(key for call, _ in final for key in charts.get(id(call), {}))),
        "holdout_eligible_rows": final_count,
        "holdout_matched_rows": len(final),
    }


def chart_input_observer(histories, session_counts, output):
    sessions = sorted(session_counts)
    indices = {day: index for index, day in enumerate(sessions)}

    def collect(call, symbol):
        values = chart_structure_inputs(histories[symbol], sessions, indices[call.issued_on])
        if values:
            output[id(call)] = values

    return collect
