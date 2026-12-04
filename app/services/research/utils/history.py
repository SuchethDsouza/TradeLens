"""Helpers for slicing real daily bars into chart ranges. Never synthesises data."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

RANGE_DAYS = {"1m": 30, "3m": 91, "6m": 182, "1y": 365, "3y": 1095, "5y": 1826}
RANGE_LABELS = {"1m": "1 month", "3m": "3 months", "6m": "6 months", "1y": "1 year", "3y": "3 years", "5y": "5 years"}
COVERAGE_SLACK_DAYS = 10  # allow for weekends/holidays at the start of a window


def _cutoff(last: date, days: int) -> date:
    return last - timedelta(days=days)


def available_ranges(bars: List[Dict[str, Any]]) -> Dict[str, bool]:
    if not bars:
        return {k: False for k in RANGE_DAYS}
    first, last = date.fromisoformat(bars[0]["time"]), date.fromisoformat(bars[-1]["time"])
    return {k: (first <= _cutoff(last, d) + timedelta(days=COVERAGE_SLACK_DAYS)) for k, d in RANGE_DAYS.items()}


def slice_range(bars: List[Dict[str, Any]], rng: str) -> List[Dict[str, Any]]:
    if not bars:
        return []
    last = date.fromisoformat(bars[-1]["time"])
    cutoff = _cutoff(last, RANGE_DAYS[rng]).isoformat()
    return [b for b in bars if b["time"] >= cutoff]


def performance(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Price change over each range for which the history has enough coverage."""
    avail = available_ranges(bars)
    out: List[Dict[str, Any]] = []
    for rng in RANGE_DAYS:
        entry: Dict[str, Any] = {"range": rng, "label": RANGE_LABELS[rng], "change_pct": None, "note": None}
        if not avail[rng]:
            entry["note"] = "Not enough price history"
        else:
            window = slice_range(bars, rng)
            first, last = window[0]["close"], window[-1]["close"]
            if first:
                entry["change_pct"] = (last - first) / first * 100
        out.append(entry)
    return out


def first_date(bars: List[Dict[str, Any]]) -> Optional[str]:
    return bars[0]["time"] if bars else None
