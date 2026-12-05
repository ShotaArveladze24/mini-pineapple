"""WHO Child Growth Standards (0–24 months): z-scores, percentiles and reference curves."""

from __future__ import annotations

import json
import math
from datetime import date
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).parent / "data" / "who_lms.json"
METRICS = {"weight": "Weight (kg)", "length": "Length / height (cm)", "head": "Head circumference (cm)"}  # translated in the template
CURVES = [3, 15, 50, 85, 97]  # percentiles drawn on the charts
DAYS_PER_MONTH = 30.4375
MAX_MONTHS = 24


@lru_cache
def _data() -> dict:
    return json.loads(DATA_FILE.read_text())


def age_months(birth: date, on: date) -> float:
    return (on - birth).days / DAYS_PER_MONTH


def lms(metric: str, sex: str, months: float) -> tuple[float, float, float] | None:
    """L, M, S linearly interpolated between monthly values."""
    if sex not in ("male", "female") or not 0 <= months <= MAX_MONTHS:
        return None
    table = _data()[metric][sex]
    i = min(int(months), MAX_MONTHS - 1)
    frac = months - i
    a, b = table[i], table[i + 1]
    return tuple(a[k] + (b[k] - a[k]) * frac for k in (1, 2, 3))


def z_score(value: float, metric: str, sex: str, months: float) -> float | None:
    p = lms(metric, sex, months)
    if p is None or value is None or value <= 0:
        return None
    L, M, S = p
    if abs(L) < 1e-9:
        return math.log(value / M) / S
    return ((value / M) ** L - 1) / (L * S)


def percentile_from_z(z: float) -> float:
    return 50 * (1 + math.erf(z / math.sqrt(2)))


def value_at(metric: str, sex: str, months: float, z: float) -> float | None:
    p = lms(metric, sex, months)
    if p is None:
        return None
    L, M, S = p
    if abs(L) < 1e-9:
        return M * math.exp(S * z)
    return M * (1 + L * S * z) ** (1 / L)


def z_for_percentile(pct: float) -> float:
    """Inverse normal CDF (bisection is plenty for 5 values)."""
    lo, hi = -6.0, 6.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if percentile_from_z(mid) < pct:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def percentile(value: float | None, metric: str, sex: str, birth: date | None, on: date) -> float | None:
    if value is None or not birth or sex not in ("male", "female"):
        return None
    z = z_score(value, metric, sex, age_months(birth, on))
    return None if z is None else percentile_from_z(z)


def label(pct: float | None) -> str:
    if pct is None:
        return ""
    if pct < 0.1:
        return "P<0.1"
    if pct > 99.9:
        return "P>99.9"
    return f"P{pct:.0f}" if pct >= 1 else f"P{pct:.1f}"


def flag(pct: float | None) -> str:
    """Values outside P3–P97 are worth discussing with the pediatrician."""
    if pct is None:
        return ""
    return "low" if pct < 3 else "high" if pct > 97 else ""


def curves(metric: str, sex: str, until_months: float = 12) -> dict:
    """Reference curves sampled every half month, for Chart.js."""
    end = min(max(until_months + 2, 6), MAX_MONTHS)
    xs = [i / 2 for i in range(int(end * 2) + 1)]
    return {
        f"P{p}": [{"x": x, "y": round(value_at(metric, sex, x, z_for_percentile(p)), 2)} for x in xs]
        for p in CURVES
    }
