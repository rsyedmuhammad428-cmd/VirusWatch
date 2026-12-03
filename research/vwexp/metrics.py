"""Metric definitions (quoted verbatim in the manuscript's Methods section).

Missingness / delay (relative to a REFERENCE run of the same method on the unperturbed data):
  eval weeks       decision weeks t >= burn-in at which the reference produced a result
  false alert      condition flags week t, reference does not
  missed alert     reference flags week t, condition does not (including abstention)
  abstention       condition returns no decision (insufficient data / blank current week)
  rates            per 100 eval weeks
  trend agreement  share of weeks with a reference trend direction where the condition gives
                   the same direction (no decision counts as disagreement; reported separately)
  slope error      mean |slope_condition - slope_reference| over weeks where both exist

Semi-synthetic detection (labels = injected weeks; they are known by construction):
  event detected   at least one flag on an injected week of that event
  recall           detected events / injected events                     (event level)
  precision        flags on injected weeks / all flags                   (alarm level)
                   CONSERVATIVE: every flag outside an injected window counts as false, although
                   some coincide with genuine seasonal increases in the real background data
  F1               harmonic mean of the two above
  false alarms     flags outside injected weeks per 100 non-injected eval weeks
  detection delay  weeks from event start to first flag on that event (detected events only)
"""

from __future__ import annotations

from collections.abc import Sequence

from research.vwexp.methods import WeekResult


def compare_to_reference(
    cond: Sequence[WeekResult | None],
    ref: Sequence[WeekResult | None],
    observed: Sequence[bool] | None = None,
) -> dict[str, float]:
    """`observed[t]` says whether week t's own value exists in the perturbed data (before any
    conventional fill). Missed alerts on observed weeks are reported separately, because no
    method can genuinely detect a rise in a week whose value nobody reported."""
    weeks = [t for t, r in enumerate(ref) if r is not None and cond[t] is not None]
    n = len(weeks)
    fa = missed = abstain = 0
    ref_obs = missed_obs = 0
    trend_n = trend_agree = trend_abstain = 0
    slope_err: list[float] = []
    for t in weeks:
        c, r = cond[t], ref[t]
        ref_pos = r.flag is True
        if c.flag is None:
            abstain += 1
        if c.flag is True and not ref_pos:
            fa += 1
        if ref_pos and c.flag is not True:
            missed += 1
        if observed is not None and ref_pos and observed[t]:
            ref_obs += 1
            if c.flag is not True:
                missed_obs += 1
        if r.trend_direction is not None:
            trend_n += 1
            if c.trend_direction is None:
                trend_abstain += 1
            elif c.trend_direction == r.trend_direction:
                trend_agree += 1
            if c.trend_slope is not None and r.trend_slope is not None:
                slope_err.append(abs(c.trend_slope - r.trend_slope))
    ref_alerts = sum(1 for t in weeks if ref[t].flag is True)
    per100 = (100.0 / n) if n else float("nan")
    return {
        "eval_weeks": n,
        "reference_alerts": ref_alerts,
        "false_alerts_per100": fa * per100,
        "missed_alerts_per100": missed * per100,
        "missed_share_of_reference_alerts": (missed / ref_alerts) if ref_alerts else float("nan"),
        "abstentions_per100": abstain * per100,
        "trend_weeks": trend_n,
        "missed_share_on_observed_weeks": (missed_obs / ref_obs) if ref_obs else float("nan"),
        "trend_direction_agreement": (trend_agree / trend_n) if trend_n else float("nan"),
        "trend_agreement_when_decided": (trend_agree / (trend_n - trend_abstain))
        if trend_n - trend_abstain else float("nan"),
        "trend_abstention_rate": (trend_abstain / trend_n) if trend_n else float("nan"),
        "trend_slope_mae": (sum(slope_err) / len(slope_err)) if slope_err else float("nan"),
    }


def detection_scores(
    results: Sequence[WeekResult | None], events: Sequence[Sequence[int]]
) -> dict[str, float]:
    labelled = {t for ev in events for t in ev}
    eval_weeks = [t for t, r in enumerate(results) if r is not None]
    flags = {t for t in eval_weeks if results[t].flag is True}
    tp_flags = len(flags & labelled)
    fp_flags = len(flags - labelled)
    detected, delays = 0, []
    for ev in events:
        hits = [t for t in ev if t in flags]
        if hits:
            detected += 1
            delays.append(min(hits) - ev[0])
    non_labelled = len([t for t in eval_weeks if t not in labelled])
    return {
        "events": len(events),
        "detected": detected,
        "tp_flags": tp_flags,
        "fp_flags": fp_flags,
        "non_labelled_weeks": non_labelled,
        "delay_sum": float(sum(delays)),
    }


def finalise_detection(acc: dict[str, float]) -> dict[str, float]:
    """Pool counts over replicates, then compute ratios (micro-averaging)."""
    flags = acc["tp_flags"] + acc["fp_flags"]
    precision = acc["tp_flags"] / flags if flags else float("nan")
    recall = acc["detected"] / acc["events"] if acc["events"] else float("nan")
    f1 = (
        2 * precision * recall / (precision + recall)
        if flags and acc["events"] and (precision + recall) > 0
        else float("nan")
    )
    return {
        "precision_conservative": precision,
        "recall_event": recall,
        "f1": f1,
        "false_alarms_per100": 100.0 * acc["fp_flags"] / acc["non_labelled_weeks"]
        if acc["non_labelled_weeks"] else float("nan"),
        "mean_detection_delay_weeks": acc["delay_sum"] / acc["detected"]
        if acc["detected"] else float("nan"),
        "events": acc["events"],
        "detected": acc["detected"],
    }
