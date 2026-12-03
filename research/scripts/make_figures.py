"""Figures for the manuscript, generated ONLY from saved results and the frozen snapshot.

    python research/scripts/make_figures.py
Writes research/figures/*.png (300 dpi).
"""

from __future__ import annotations

import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from research.vwexp import data as D  # noqa: E402

RES = ROOT / "research" / "results"
POOLED = set(json.loads((ROOT / "research" / "config" / "experiments.json").read_text(encoding="utf-8"))["pooled_series"])
FIG = ROOT / "research" / "figures"
METHOD_LABEL = {"vw": "VirusWatch (missingness-aware)", "moving_avg": "Moving average",
                "historical": "Historical threshold", "seasonal": "Seasonal baseline"}
POLICY_LABEL = {"aware": "Missing kept as missing (VirusWatch)", "zero_fill": "Missing set to 0 (naive)",
                "interpolate": "Prospective interpolation / carry-forward"}
TREND_LABEL = {"vw": "VirusWatch trend (needs 6 of 8 weeks)", "moving_avg": "Naive trend (no minimum-data rule)"}
COLORS = {"vw": "#1f77b4", "moving_avg": "#ff7f0e", "historical": "#2ca02c", "seasonal": "#9467bd",
          "aware": "#1f77b4", "zero_fill": "#d62728", "interpolate": "#7f7f7f"}


def rows(path: Path) -> list[dict]:
    return list(csv.DictReader(path.open(encoding="utf-8")))


def f(x: str) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return float("nan")


def save(fig, name: str) -> None:
    FIG.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIG / name, dpi=300, bbox_inches="tight")
    plt.close(fig)
    print("wrote", (FIG / name).relative_to(ROOT))


def fig1_series() -> None:
    cfg = json.loads((ROOT / "research" / "config" / "experiments.json").read_text(encoding="utf-8"))
    snap = sorted((ROOT / "research" / "data" / "snapshots").glob("public_*"))[-1]
    specs = [D.SeriesSpec(s["name"], s["source"], s["country_code"], s["indicator"], s["stream"])
             for s in cfg["series"] + cfg["descriptive_only_series"]]
    series = D.load_series(snap, specs)
    fig, axes = plt.subplots(len(series), 1, figsize=(9, 2.0 * len(series)), sharex=True)
    for ax, (name, s) in zip(axes, series.items()):
        x = [p.period_start for p in s.points]
        y = [float(p.value) if p.value is not None else np.nan for p in s.points]
        ax.plot(x, y, marker=".", ms=3, lw=1, color="#1f77b4")
        miss = [p.period_start for p in s.points if p.value is None]
        if miss:
            ax.plot(miss, [0] * len(miss), "|", color="#d62728", ms=8, label="no value reported")
            ax.legend(loc="upper left", fontsize=7, frameon=False)
        ax.set_ylabel("% positive", fontsize=8)
        ax.set_title(f"{name}  ({s.n} weeks, {s.n_missing} without a value)", fontsize=9, loc="left")
        ax.tick_params(labelsize=7)
    fig.suptitle("Figure 1. Public influenza positivity series in the frozen snapshot (gaps are not zero)",
                 fontsize=10)
    fig.tight_layout()
    save(fig, "fig1_series.png")


def _pooled(summary: list[dict], metric: str, pattern: str, policy: str, method: str):
    by_rate = defaultdict(list)
    for r in summary:
        if r["series"] not in POOLED:
            continue
        if r["pattern"] == pattern and r["policy"] == policy and r["method"] == method:
            by_rate[f(r["rate"])].append(f(r[f"{metric}_mean"]))
    rates = sorted(by_rate)
    vals = [np.array([v for v in by_rate[k] if v == v]) for k in rates]
    mean = [v.mean() if v.size else np.nan for v in vals]
    lo = [v.min() if v.size else np.nan for v in vals]
    hi = [v.max() if v.size else np.nan for v in vals]
    return np.array(rates) * 100, mean, lo, hi


def fig_missingness(metric: str, ylabel: str, name: str, title: str, methods=("vw",), labels=None) -> None:
    labels = labels or METHOD_LABEL
    summary = rows(RES / "e1_missingness" / "summary.csv")
    fig, axes = plt.subplots(len(methods), 2, figsize=(9, 3.0 * len(methods)), squeeze=False, sharey="row")
    for i, m in enumerate(methods):
        for j, pattern in enumerate(("mcar", "block4")):
            ax = axes[i][j]
            for pol in ("aware", "zero_fill", "interpolate"):
                x, mean, lo, hi = _pooled(summary, metric, pattern, pol, m)
                ax.plot(x, mean, marker="o", color=COLORS[pol], label=POLICY_LABEL[pol])
                ax.fill_between(x, lo, hi, color=COLORS[pol], alpha=0.12)
            ax.set_title(f"{labels[m]} - {'random (MCAR)' if pattern == 'mcar' else '4-week blocks'}", fontsize=9)
            ax.set_xlabel("Additional missing observations (%)", fontsize=8)
            ax.set_ylabel(ylabel, fontsize=8)
            ax.tick_params(labelsize=7)
    axes[0][0].legend(fontsize=7, frameon=False)
    fig.suptitle(title + "\nLine: mean over 3 independent series; band: range of series means (30 replicates each)", fontsize=10)
    fig.tight_layout()
    save(fig, name)


def fig_delay() -> None:
    summary = rows(RES / "e2_delay" / "summary.csv")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.2))
    for m in METHOD_LABEL:
        rs = sorted((r for r in summary if r["method"] == m), key=lambda r: f(r["delay_weeks"]))
        d = [f(r["delay_weeks"]) for r in rs]
        axes[0].plot(d, [f(r["trend_direction_agreement_vs_no_delay"]) for r in rs], marker="o",
                     color=COLORS[m], label=METHOD_LABEL[m])
        axes[1].plot(d, [f(r["mean_change_by_alert_pp"]) for r in rs], marker="o", color=COLORS[m])
    axes[0].set_title("Trend direction shown vs. no-delay direction", fontsize=9)
    axes[0].set_ylabel("Agreement (share of weeks)", fontsize=8)
    axes[1].set_title("Positivity change between event onset\nand when its alert becomes visible", fontsize=9)
    axes[1].set_ylabel("Percentage points (mean)", fontsize=8)
    for ax in axes:
        ax.set_xlabel("Reporting delay (weeks)", fontsize=8)
        ax.set_xticks([0, 1, 2, 4])
        ax.tick_params(labelsize=7)
    axes[0].legend(fontsize=7, frameon=False)
    fig.suptitle("Figure 5. Effect of reporting delay (3 independent public series, prospective)", fontsize=10)
    fig.tight_layout()
    save(fig, "fig5_delay.png")


def fig_anomaly() -> None:
    summary = rows(RES / "e3_anomaly" / "summary.csv")
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.3))
    for m in METHOD_LABEL:
        for ls, length in (("-", "1"), ("--", "3")):
            rs = sorted((r for r in summary if r["method"] == m and r["length_weeks"] == length),
                        key=lambda r: f(r["delta_pp"]))
            x = [f(r["delta_pp"]) for r in rs]
            axes[0].plot(x, [f(r["recall_event"]) for r in rs], ls, marker="o", color=COLORS[m],
                         label=f"{METHOD_LABEL[m]} ({length}-wk)")
            axes[1].plot(x, [f(r["precision_conservative"]) for r in rs], ls, marker="o", color=COLORS[m])
            axes[2].plot(x, [f(r["false_alarms_per100"]) for r in rs], ls, marker="o", color=COLORS[m])
    for ax, t in zip(axes, ("Event recall", "Precision (conservative)", "Alerts outside injected weeks / 100 wk")):
        ax.set_title(t, fontsize=9)
        ax.set_xlabel("Injected rise (percentage points)", fontsize=8)
        ax.tick_params(labelsize=7)
    axes[0].legend(fontsize=6, frameon=False)
    fig.suptitle("Figure 6. Semi-synthetic detection benchmark (mean over 3 independent series, 50 replicates x 3 events)\n"
                 "Solid: 1-week rise; dashed: 3-week rise. Non-injected alerts include genuine seasonal increases.",
                 fontsize=9)
    fig.tight_layout()
    save(fig, "fig6_anomaly.png")


def fig_ai() -> None:
    path = RES / "e4_ai" / "scores.csv"
    if not path.exists():
        print("skip fig7: no AI results")
        return
    sc = rows(path)
    groups = [("A", "numeric_correct", "Group A: correct value"),
              ("B", "abstained", "Group B: declined (no data)"),
              ("C", "abstained", "Group C: declined (no approved documents)")]
    fig, ax = plt.subplots(figsize=(7, 3))
    width = 0.35
    for k, cfg in enumerate(("general", "viruswatch")):
        vals = []
        for g, key, _ in groups:
            rs = [r for r in sc if r["config"] == cfg and r["group"] == g and not r.get("error")]
            ok = [r for r in rs if r.get(key) in ("True", "true", "1")]
            vals.append(len(ok) / len(rs) if rs else np.nan)
        ax.bar(np.arange(3) + k * width, vals, width,
               label="General LLM (no evidence)" if cfg == "general" else "VirusWatch RAG + database")
    ax.set_xticks(np.arange(3) + width / 2)
    ax.set_xticklabels([t for _, _, t in groups], fontsize=7)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Share of questions (automated rule)", fontsize=8)
    ax.legend(fontsize=7, frameon=False)
    ax.set_title("Figure 7. AI evaluation, automated screening scores (human review pending)", fontsize=9)
    save(fig, "fig7_ai.png")


def main() -> int:
    fig1_series()
    fig_missingness("false_alerts_per100", "False alerts per 100 weeks", "fig2_missing_false_alerts.png",
                    "Figure 2. False alerts created by missing data, by handling policy", methods=METHOD_LABEL)
    fig_missingness("missed_share_on_observed_weeks", "Share of reference alerts missed",
                    "fig3_missing_missed_observed.png",
                    "Figure 3. Alerts missed on weeks whose value WAS reported", methods=("vw", "moving_avg"))
    fig_missingness("trend_agreement_when_decided", "Direction agreement (when decided)",
                    "fig4a_trend_agreement.png", "Figure 4a. Trend direction agreement with complete data",
                    methods=("vw", "moving_avg"), labels=TREND_LABEL)
    fig_missingness("trend_abstention_rate", "Share of weeks with no trend decision",
                    "fig4b_trend_abstention.png", "Figure 4b. Trend abstention (the cost of refusing to guess)",
                    methods=("vw", "moving_avg"), labels=TREND_LABEL)
    fig_delay()
    fig_anomaly()
    fig_ai()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
