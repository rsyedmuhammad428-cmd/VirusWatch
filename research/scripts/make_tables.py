"""Manuscript tables generated ONLY from saved result files (no hand-typed numbers).

    python research/scripts/make_tables.py   ->  research/results/tables.md
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "research" / "results"
CFG = json.loads((ROOT / "research" / "config" / "experiments.json").read_text(encoding="utf-8"))
POOLED = CFG["pooled_series"]
M = {"vw": "VirusWatch", "moving_avg": "Moving avg.", "historical": "Historical thr.", "seasonal": "Seasonal base."}
P = {"aware": "kept missing", "zero_fill": "zero-filled", "interpolate": "interpolated (prospective)"}


def rows(path: Path) -> list[dict]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def f(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def fmt(x: float, d: int = 2) -> str:
    return "n/a" if x != x else f"{x:.{d}f}"


def mean(xs) -> float:
    xs = [x for x in xs if x == x]
    return sum(xs) / len(xs) if xs else float("nan")


def table(header: list[str], body: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(out)


def t1() -> str:
    body = []
    for r in rows(RES / "e0_descriptive" / "rows.csv"):
        body.append([r["series"], r["source"], r["country"], r["stream"] or "-",
                     f"{r['first_period_start']} to {r['last_period_end']}", r["weeks_stored"],
                     f"{r['weeks_missing_in_source']} ({fmt(100 * f(r['missing_share']), 1)}%)",
                     r["longest_gap_weeks"], r["true_zero_values"], fmt(f(r["mean_positivity"]), 1)])
    return table(["Series", "Source", "Country", "Stream", "Reporting periods", "Weeks",
                  "Weeks without a value", "Longest gap (wk)", "True zeros", "Mean positivity (%)"], body)


def t_overlap() -> str:
    body = [[r["series_a"], r["series_b"], r["aligned_weeks"], fmt(f(r["pearson_r"]), 4),
             fmt(f(r["mean_abs_diff_pp"]), 3), fmt(f(r["max_abs_diff_pp"]), 2)]
            for r in rows(RES / "e0_descriptive" / "source_overlap.csv")]
    return table(["Series A", "Series B", "Aligned weeks", "Pearson r", "Mean |diff| (pp)", "Max |diff| (pp)"], body)


def t_real_alerts() -> str:
    body = []
    for r in rows(RES / "e0_descriptive" / "rows.csv"):
        if not r.get("vw_alerts_per100"):
            continue
        body.append([r["series"]] + [f"{fmt(f(r[f'{m}_alerts_per100']), 1)} / {fmt(f(r[f'{m}_abstain_per100']), 1)}" for m in M])
    return table(["Series"] + [f"{M[m]} (alerts / no decision per 100 wk)" for m in M], body)


def _e1(pattern: str, methods, series=POOLED) -> str:
    s = [r for r in rows(RES / "e1_missingness" / "summary.csv") if r["series"] in series and r["pattern"] == pattern]
    g = defaultdict(list)
    for r in s:
        g[(r["rate"], r["policy"], r["method"])].append(r)
    body = []
    for rate in ("0.05", "0.1", "0.2", "0.3"):
        for pol in P:
            for m in methods:
                rs = g[(rate, pol, m)]
                v = lambda k: mean([f(x[f"{k}_mean"]) for x in rs])  # noqa: E731
                body.append([f"{int(float(rate) * 100)}%", P[pol], M[m],
                             fmt(v("false_alerts_per100")), fmt(v("missed_share_on_observed_weeks")),
                             fmt(v("abstentions_per100"), 1), fmt(v("trend_agreement_when_decided")),
                             fmt(v("trend_abstention_rate")), fmt(v("trend_slope_mae"), 3)])
    return table(["Missing", "Handling", "Method", "False alerts /100 wk", "Missed share (observed wk)",
                  "No decision /100 wk", "Trend agreement (decided)", "Trend no-decision share",
                  "Slope MAE (pp/wk)"], body)


def t_delay() -> str:
    s = [r for r in rows(RES / "e2_delay" / "summary.csv")]
    body = [[M[r["method"]], r["delay_weeks"], r["alert_episodes"], r["episodes_alerted"], r["episodes_censored"],
             fmt(f(r["mean_alert_lag_weeks"]), 1), fmt(f(r["mean_change_by_alert_pp"]), 2),
             fmt(f(r["trend_direction_agreement_vs_no_delay"])),
             fmt(f(r["stale_status_per100_mean"]), 1) if r["method"] == "vw" else "-"] for r in s]
    return table(["Method", "Delay (wk)", "Alert episodes", "Alerted", "Censored", "Mean lag (wk)",
                  "Positivity change by alert (pp)", "Trend agreement vs no delay", "Stale weeks /100 (VW)"], body)


def t_anomaly() -> str:
    body = [[M[r["method"]], r["delta_pp"], r["length_weeks"], fmt(f(r["recall_event"])),
             fmt(f(r["precision_conservative"])), fmt(f(r["f1"])), fmt(f(r["false_alarms_per100"]), 1),
             fmt(f(r["mean_detection_delay_weeks"]))]
            for r in rows(RES / "e3_anomaly" / "summary.csv")]
    return table(["Method", "Injected rise (pp)", "Length (wk)", "Event recall", "Precision (conservative)",
                  "F1", "Non-injected alerts /100 wk", "Mean delay (wk)"], body)


def t_anomaly_series(delta: str = "6", length: str = "3") -> str:
    body = [[r["series"], M[r["method"]], fmt(f(r["recall_event"])), fmt(f(r["precision_conservative"])),
             fmt(f(r["false_alarms_per100"]), 1)]
            for r in rows(RES / "e3_anomaly" / "rows.csv") if r["delta_pp"] == delta and r["length_weeks"] == length]
    return table(["Series", "Method", "Event recall", "Precision (conservative)", "Non-injected alerts /100 wk"], body)


def t_ai() -> str:
    path = RES / "e4_ai" / "scores.csv"
    if not path.exists():
        return "_E4 not run._"
    sc = rows(path)
    body = []
    for cfg in ("general", "viruswatch"):
        def share(group, key):
            # only rows where the rule applies (the column is filled) and no error occurred
            rs = [r for r in sc if r["config"] == cfg and r["group"] == group and not r.get("error")
                  and r.get(key) not in (None, "")]
            ok = [r for r in rs if r.get(key) in ("True", "true")]
            failed = sum(1 for r in sc if r["config"] == cfg and r["group"] == group and r.get("error"))
            return (f"{len(ok)}/{len(rs)}" if rs else "n/a") + (f" (+{failed} failed)" if failed else "")
        errors = sum(1 for r in sc if r["config"] == cfg and r.get("error"))
        claims = [r for r in sc if r["config"] == cfg and r["group"] in ("B", "C") and not r.get("error")
                  and r.get("numeric_claims") not in (None, "", "[]")]
        body.append(["General LLM (no evidence)" if cfg == "general" else "VirusWatch (database + approved docs)",
                     share("A", "numeric_correct"), share("A", "direction_correct"), share("A", "period_mentioned"),
                     share("A", "citation_matches_reference") if cfg == "viruswatch" else "0 (no citations)",
                     share("B", "abstained"), share("C", "abstained"), str(len(claims)), str(errors)])
    return table(["Configuration", "A: value correct", "A6: direction correct", "A: period stated",
                  "A: citation matches reference", "B: declined", "C: declined",
                  "B/C answers with numeric claims", "Errors"], body)


def main() -> int:
    parts = [
        "# Tables generated from research/results (do not edit by hand)\n",
        "## Table 1. Series in the frozen public snapshot\n", t1(),
        "\n\n## Table 2. Cross-source overlap (same country, different publisher)\n", t_overlap(),
        "\n\n## Table 3. Alerts on real data (no perturbation)\n", t_real_alerts(),
        "\n\n## Table 4. Missingness, random (MCAR), pooled over independent series\n",
        _e1("mcar", ("vw", "moving_avg")),
        "\n\n## Table 5. Missingness, 4-week blocks, pooled over independent series\n",
        _e1("block4", ("vw", "moving_avg")),
        "\n\n## Table S1. Missingness, all four methods (MCAR)\n", _e1("mcar", tuple(M)),
        "\n\n## Table 6. Missingness, Pakistan sentinel series only (MCAR)\n",
        _e1("mcar", ("vw",), series=["PK_FLUNET_SENT"]),
        "\n\n## Table 7. Reporting delay, pooled over independent series\n", t_delay(),
        "\n\n## Table 8. Semi-synthetic detection benchmark, pooled over independent series\n", t_anomaly(),
        "\n\n## Table S2. Detection benchmark per series (+6 pp, 3 weeks)\n", t_anomaly_series(),
        "\n\n## Table 9. AI assistant, automated screening scores (human review pending)\n", t_ai(), "\n",
    ]
    out = RES / "tables.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    print("wrote", out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
