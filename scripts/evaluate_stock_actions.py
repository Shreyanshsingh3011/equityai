"""Score the private three-way rule on archived chronological predictions."""
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'apps/api')]

from alpha.signal_outcomes import HOLD_BAND_PCT, outcome_label, percentage
from alpha.signal_parameter_model import ACTIONS
from alpha.signal_probabilities import BLEND_MODEL
from alpha.signal_suggestions import EXPERTS, suggest
from scripts.build_combined_inputs import PANELS
from scripts.replay_combined_buys import TEST, base


def evaluate(rows, hz):
    counts, eligible, seen = Counter(), 0, set()
    for row in rows:
        if row['issued_on'] < base.FINAL_FROM.isoformat():
            continue
        key = row['issued_on'], row['symbol']
        if key in seen:
            raise ValueError('Duplicate stock-date')
        seen.add(key)
        eligible += 1
        actual = outcome_label(float(row['realized_return']), HOLD_BAND_PCT[hz]/100)
        counts['observed', actual] += 1
        if not row[BLEND_MODEL+'_buy']:
            continue
        models = {k: {a: float(row[k+'_'+a]) for a in ACTIONS} for k in (*EXPERTS, BLEND_MODEL, 'settled_frequency')}
        action = suggest(hz, models, balanced=False)
        balanced = suggest(hz, models, balanced=True)
        prior = max(ACTIONS, key=models[BLEND_MODEL].get)
        for method, chosen in [('blend', prior), ('prediction', action['prediction']),
                               ('suggestion', action['suggestion']),
                               ('balanced_prediction', balanced['prediction']),
                               ('balanced_suggestion', balanced['suggestion'])]:
            if chosen is None:
                continue
            counts[method, chosen] += 1
            counts[method, chosen, actual] += 1
            counts[method, 'prior_hits'] += int(prior == actual)
    for method in ('blend', 'prediction', 'suggestion', 'balanced_prediction', 'balanced_suggestion'):
        matrix = [counts[method, a, b] for a in ACTIONS for b in ACTIONS]
        n = sum(matrix)
        correct = sum(counts[method, a, a] for a in ACTIONS)
        yield [method, eligible, n, correct, percentage(correct, n), percentage(n, eligible),
               counts[method, 'prior_hits'], *(counts['observed', a] for a in ACTIONS), *matrix]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = []
    for hz in base.HORIZONS:
        folders = {k: PANELS[k][1] for k in TEST}
        folders['validation27'] = 'joint/validation27'
        for k, folder in folders.items():
            with (args.data/folder/(hz+'-calls.csv')).open() as f:
                result.extend([hz, k, *r] for r in evaluate(csv.DictReader(f), hz))
    with args.output.open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(['horizon', 'panel', 'method', 'eligible', 'issued', 'correct', 'accuracy_pct',
                         'coverage_pct', 'prior_hits_on_issued', *('actual_'+a for a in ACTIONS),
                         *(a+'_actual_'+b for a in ACTIONS for b in ACTIONS)])
        writer.writerows(result)


if __name__ == '__main__':
    main()
