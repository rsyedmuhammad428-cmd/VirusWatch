"""Prospective (week-by-week, no look-ahead) trend and anomaly methods.

At decision week t a method sees only points[:t+1] (or fewer, under a reporting delay). Four
anomaly methods are compared:

  vw            VirusWatch's production engine, unchanged (app.analysis.engine.analyze_series,
                methodology 1.0.0): robust z vs seasonal (if >= 3 prior years) or trailing
                8-week median baseline; flag = status 'elevated' or 'possible_anomaly'
                (z >= 2 AND rise >= 2 percentage points); a blank current week abstains.
  moving_avg    previous 8 weeks (>= 6 values): flag if x_t > mean + 2 SD (EARS-style).
  historical    all prior weeks (>= 8 values): flag if x_t > mean + 2 SD.
  seasonal      same week +/- 2 weeks in prior years (>= 5 values): flag if
                x_t > mean + 2 SD (Stroup-style historical limits).

The three comparators are textbook forms: no minimum practical rise, no robust scale. Every
method skips a blank value (None) itself; *how* blanks are produced or filled (kept, zero-filled,
interpolated) is decided by the data layer before a method runs, so missing-data handling is a
separate, controlled factor.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

import numpy as np

from app.analysis import stats
from app.analysis.engine import analyze_series
from app.analysis.models import AnalysisConfig, Point, SeriesKey
from research.vwexp.data import interpolated, zero_filled

METHODS = ("vw", "moving_avg", "historical", "seasonal")
K_SD = 2.0
MA_WINDOW, MA_MIN = 8, 6
HIST_MIN = 8
# "Same week +/- 2 weeks" in each prior year. A year back is 365 days = 52 weeks + 1 day, so
# a +/-14-day window around that date catches only 4 weekly periods; +/-17 days always catches
# the intended 5 (offsets -15, -8, -1, +6, +13 days).
SEASONAL_HALF_DAYS, SEASONAL_MIN = 17, 5
TREND_WINDOW, TREND_ALPHA = 8, 0.10


@dataclass(frozen=True)
class WeekResult:
    flag: bool | None  # None = abstained (insufficient data / blank current week)
    trend_slope: float | None = None
    trend_direction: str | None = None  # increasing / decreasing / no_clear_trend / None
    status: str | None = None


def _v(p: Point) -> float | None:
    return float(p.value) if p.value is not None else None


def _threshold_flag(current: float | None, base: Sequence[float], min_n: int) -> bool | None:
    if current is None or len(base) < min_n:
        return None
    arr = np.asarray(base, dtype=float)
    return bool(current > arr.mean() + K_SD * arr.std(ddof=1))


def vw_week(key: SeriesKey, visible: Sequence[Point], cfg: AnalysisConfig, as_of) -> WeekResult:
    results = {r.analysis_type: r for r in analyze_series(key, list(visible), cfg, as_of)}
    anomaly = results["anomaly_detection"]
    trend = results["trend"]
    flag: bool | None
    if anomaly.status in ("insufficient_data", "stale_data"):
        flag = None
    else:
        flag = anomaly.status in ("elevated", "possible_anomaly")
    direction = None
    slope = None
    if trend.status == "normal":
        slope = trend.effect_size
        direction = str(trend.confidence_or_uncertainty.get("direction"))
    return WeekResult(flag=flag, trend_slope=slope, trend_direction=direction, status=anomaly.status)


def comparator_week(method: str, visible: Sequence[Point]) -> WeekResult:
    current = visible[-1]
    x = _v(current)
    history = visible[:-1]
    if method == "moving_avg":
        base = [v for v in (_v(p) for p in history[-MA_WINDOW:]) if v is not None]
        return WeekResult(_threshold_flag(x, base, MA_MIN))
    if method == "historical":
        base = [v for v in (_v(p) for p in history) if v is not None]
        return WeekResult(_threshold_flag(x, base, HIST_MIN))
    if method == "seasonal":
        base = []
        for years_back in range(1, 6):
            centre = current.period_start - timedelta(days=round(365.25 * years_back))
            lo, hi = centre - timedelta(days=SEASONAL_HALF_DAYS), centre + timedelta(days=SEASONAL_HALF_DAYS)
            base += [v for p in history if lo <= p.period_start <= hi and (v := _v(p)) is not None]
        return WeekResult(_threshold_flag(x, base, SEASONAL_MIN))
    raise ValueError(method)


def conventional_trend(visible: Sequence[Point]) -> tuple[float | None, str | None]:
    """Theil-Sen slope + Mann-Kendall over the last 8 weeks with NO minimum-data rule (as a
    naive pipeline would run it on zero-filled or interpolated data)."""
    win = [p for p in visible[-TREND_WINDOW:] if p.value is not None]
    if len(win) < 3:  # Mann-Kendall's own minimum (app.analysis.stats); no further rule
        return None, None
    xs = [float((p.period_start - win[0].period_start).days // 7) for p in win]
    ys = [float(p.value) for p in win]
    slope = stats.theil_sen_slope(xs, ys)
    _, _, p_value = stats.mann_kendall(ys)
    direction = "no_clear_trend"
    if p_value < TREND_ALPHA:
        direction = "increasing" if slope > 0 else "decreasing" if slope < 0 else "no_clear_trend"
    return slope, direction


def run_prospective(
    method: str,
    key: SeriesKey,
    points: Sequence[Point],
    cfg: AnalysisConfig,
    *,
    start: int,
    delay: int = 0,
    fill: str | None = None,
) -> list[WeekResult | None]:
    """Result per decision week t (index into points). Under `delay` d, the week-t decision sees
    only points[:t-d+1] and runs with as_of = end of week t. Weeks before `start` are None.

    `fill` applies a CONVENTIONAL missing-value policy to the visible data at each decision week
    ("zero": blanks become 0; "interp": linear interpolation inside the visible window, a blank
    current week carries the last observed value forward). Filling per decision week means no
    future value is ever used (no look-ahead)."""
    out: list[WeekResult | None] = []
    for t in range(len(points)):
        last = t - delay
        if t < start or last < 0:
            out.append(None)
            continue
        visible = points[: last + 1]
        if fill == "zero":
            visible = zero_filled(visible)
        elif fill == "interp":
            visible = interpolated(visible)
        elif fill is not None:
            raise ValueError(fill)
        if method == "vw":
            out.append(vw_week(key, visible, cfg, points[t].period_end))
        else:
            res = comparator_week(method, visible)
            slope, direction = conventional_trend(visible)
            out.append(WeekResult(res.flag, slope, direction))
    return out
