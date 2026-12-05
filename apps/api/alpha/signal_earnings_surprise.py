"""Pair original earnings filings with dated, comparable broker estimates."""

import csv
from dataclasses import dataclass
from datetime import date
from math import isfinite, tanh
from urllib.parse import urlsplit

import numpy as np

from .signal_earnings import EarningsFiling
from .signal_parameter_model import ACTIONS


POLICY = "pre-release-revenue-surprise-v1"
PROFIT_POLICY = "pre-release-revenue-and-owner-profit-v1"
METRIC = "revenue_from_operations"
PROFIT_METRIC = "profit_attributable_to_owners"
BUY, SELL = ACTIONS.index("buy"), ACTIONS.index("sell")
SURPRISE_SCALE = .01
PROFIT_SURPRISE_SCALE = .05
MAX_LOG_WEIGHT = .20
METRICS = {
    METRIC: ("revenue", SURPRISE_SCALE),
    PROFIT_METRIC: ("owner_profit", PROFIT_SURPRISE_SCALE),
}


@dataclass(frozen=True)
class EarningsSurprise:
    symbol: str
    filing: EarningsFiling
    expected: float
    published: date
    publisher: str
    source: str
    locator: str
    metric: str

    @property
    def reported(self):
        attribute, _ = METRICS[self.metric]
        return getattr(self.filing, attribute)

    @property
    def fraction(self):
        return self.reported / self.expected - 1

    def effects(self, cutoff):
        if cutoff <= self.filing.announced:
            raise ValueError("The original result must be public before using the surprise")
        _, scale = METRICS[self.metric]
        change = MAX_LOG_WEIGHT * tanh(self.fraction / scale)
        weights = np.ones(len(ACTIONS))
        weights[BUY], weights[SELL] = np.exp(change), np.exp(-change)
        return weights


def read_surprises(path, filings, *, metric=METRIC):
    attribute, _ = METRICS[metric]
    originals = {}
    for symbol, rows in filings.items():
        for filing in sorted(rows, key=lambda row: row.announced):
            originals.setdefault((symbol, filing.period_end), filing)

    surprises = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        columns = {"symbol", "period_end", "published_on", "metric", "basis", "expected_cr",
                   "publisher", "source_url", "source_locator"}
        reader = csv.DictReader(file)
        if not columns.issubset(reader.fieldnames or []):
            raise ValueError("Missing provenance or reporting basis in earnings preview manifest")
        for row in reader:
            symbol = row["symbol"].strip().upper()
            period = date.fromisoformat(row["period_end"])
            published = date.fromisoformat(row["published_on"])
            expected = float(row["expected_cr"])
            key = symbol, period
            original = originals.get(key)
            url = urlsplit(row["source_url"])
            amount = getattr(original, attribute, None)
            original_url = urlsplit(original.source_url) if original is not None else None
            if (amount is None or (metric == METRIC and amount <= 0) or not original.source_locator
                    or original_url.scheme != "https" or not original_url.hostname
                    or row["metric"] != metric or row["basis"] != "Consolidated"):
                raise ValueError(f"No comparable original consolidated {metric} for {key}")
            if (published >= original.announced or not isfinite(expected) or expected <= 0 or url.scheme != "https"
                    or not url.hostname or not row["publisher"].strip() or not row["source_locator"].strip()):
                raise ValueError(f"Invalid or late earnings expectation for {key}")
            if key in surprises:
                raise ValueError(f"Duplicate preview for {key}")
            surprises[key] = EarningsSurprise(
                symbol, original, expected, published, row["publisher"], row["source_url"], row["source_locator"], metric,
            )
    return list(surprises.values())
