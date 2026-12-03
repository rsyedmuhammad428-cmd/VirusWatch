"""Run the Chunk 3 experiments on a frozen public snapshot. Read-only: no database access.

    python research/scripts/run_experiments.py all [--snapshot DIR] [--workers N]
    python research/scripts/run_experiments.py describe|missingness|delay|anomaly

Outputs: research/results/<experiment>/{rows.csv, summary.csv, run.json}
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.analysis.models import METHODOLOGY_VERSION, AnalysisConfig  # noqa: E402
from research.vwexp import data as D  # noqa: E402
from research.vwexp.methods import METHODS, run_prospective  # noqa: E402
from research.vwexp.metrics import (  # noqa: E402
    compare_to_reference,
    detection_scores,
    finalise_detection,
)

CONFIG_PATH = ROOT / "research" / "config" / "experiments.json"
RESULTS = ROOT / "research" / "results"
CFG = AnalysisConfig()  # VirusWatch production defaults, unchanged


# ----------------------------------------------------------------------------------- helpers
def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def config_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:12]


def latest_snapshot() -> Path:
    snaps = sorted((ROOT / "research" / "data" / "snapshots").glob("public_*"))
    if not snaps:
        raise SystemExit("No snapshot: run research/scripts/snapshot.py first.")
    return snaps[-1]


def specs(cfg: dict, key: str = "series") -> list[D.SeriesSpec]:
    return [D.SeriesSpec(s["name"], s["source"], s["country_code"], s["indicator"], s["stream"])
            for s in cfg[key]]


def seed_for(base: int, *parts: object) -> int:
    h = hashlib.sha256(json.dumps([base, *map(str, parts)]).encode()).hexdigest()
    return int(h[:16], 16)


def git_state() -> dict:
    def run(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return {"commit": run("rev-parse", "HEAD"), "uncommitted_changes": bool(run("status", "--porcelain"))}


def write_outputs(name: str, rows: list[dict], summary: list[dict], meta: dict) -> Path:
    out = RESULTS / name
    out.mkdir(parents=True, exist_ok=True)
    for fname, table in (("rows.csv", rows), ("summary.csv", summary)):
        if table:
            with (out / fname).open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(table[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(table)
    (out / "run.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    return out


def run_meta(experiment: str, cfg: dict, snapshot: Path, series: dict, started: float) -> dict:
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    return {
        "experiment": experiment,
        "executed_at_utc": datetime.now(UTC).isoformat(),
        "runtime_seconds": round(time.time() - started, 1),
        "snapshot": {"id": manifest["snapshot_id"], "sha256": manifest["sha256"],
                     "created_at": manifest["created_at_db_time"],
                     "excluded": manifest["excluded"]},
        "series": {
            n: {"source": s.source, "country": s.key.country_code, "stream": s.key.surveillance_stream,
                "first_period_start": s.points[0].period_start, "last_period_end": s.points[-1].period_end,
                "weeks": s.n, "missing_in_source": s.n_missing, "geographic_level": "national"}
            for n, s in series.items()
        },
        "config": cfg,
        "config_hash": config_hash(cfg),
        "engine": {"module": "app.analysis.engine", "methodology_version": METHODOLOGY_VERSION,
                   "parameters": CFG.parameters()},
        "comparators": "research/vwexp/methods.py (moving_avg, historical, seasonal; k=2 SD)",
        "software": {"python": platform.python_version(), "numpy": np.__version__},
        "git": git_state(),
    }


def mean(xs: list[float]) -> float:
    xs = [x for x in xs if x == x]  # drop NaN
    return float(np.mean(xs)) if xs else float("nan")


def ci95(xs: list[float]) -> tuple[float, float]:
    xs = [x for x in xs if x == x]
    if len(xs) < 2:
        return float("nan"), float("nan")
    lo, hi = np.percentile(xs, [2.5, 97.5])
    return float(lo), float(hi)


def r4(x: float) -> float:
    return round(x, 4) if x == x else x


# --------------------------------------------------------------------------- E0 descriptive
def describe(cfg: dict, snapshot: Path) -> Path:
    started = time.time()
    series = D.load_series(snapshot, specs(cfg) + specs(cfg, "descriptive_only_series"))
    burn = cfg["burn_in_weeks"]
    rows, summary = [], []
    for name, s in series.items():
        values = [float(p.value) for p in s.points if p.value is not None]
        gaps, run = [], 0
        for p in s.points:
            if p.value is None:
                run += 1
            elif run:
                gaps.append(run)
                run = 0
        if run:
            gaps.append(run)
        row = {
            "series": name, "source": s.source, "country": s.key.country_code,
            "stream": s.key.surveillance_stream, "first_period_start": s.points[0].period_start,
            "last_period_end": s.points[-1].period_end, "weeks_stored": s.n,
            "weeks_with_value": len(values), "weeks_missing_in_source": s.n_missing,
            "missing_share": r4(s.n_missing / s.n), "true_zero_values": sum(1 for v in values if v == 0.0),
            "gap_runs": len(gaps), "longest_gap_weeks": max(gaps) if gaps else 0,
            "mean_positivity": r4(float(np.mean(values))) if values else None,
            "max_positivity": r4(max(values)) if values else None,
        }
        flagged: dict[str, set[int]] = {}
        if name in {sp.name for sp in specs(cfg)}:
            for m in METHODS:
                res = run_prospective(m, s.key, s.points, CFG, start=burn)
                ev = [t for t, r in enumerate(res) if r is not None]
                flagged[m] = {t for t in ev if res[t].flag is True}
                row[f"{m}_alerts_per100"] = r4(100 * len(flagged[m]) / len(ev)) if ev else None
                row[f"{m}_abstain_per100"] = r4(100 * sum(1 for t in ev if res[t].flag is None) / len(ev)) if ev else None
            for i, a in enumerate(METHODS):
                for b in METHODS[i + 1:]:
                    union = flagged[a] | flagged[b]
                    summary.append({"series": name, "method_a": a, "method_b": b,
                                    "jaccard_flagged_weeks": r4(len(flagged[a] & flagged[b]) / len(union)) if union else None,
                                    "a_only": len(flagged[a] - flagged[b]), "b_only": len(flagged[b] - flagged[a]),
                                    "both": len(flagged[a] & flagged[b])})
        rows.append(row)
    overlap = source_overlap(series)
    out = write_outputs("e0_descriptive", rows, summary, run_meta("e0_descriptive", cfg, snapshot, series, started))
    with (out / "source_overlap.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(overlap[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(overlap)
    return out


def source_overlap(series: dict) -> list[dict]:
    """Agreement between every pair of series from DIFFERENT sources in the same country, aligned
    on reporting-week end (ISO Mon-Sun vs MMWR Sun-Sat weeks differ by one day)."""
    from datetime import timedelta
    out = []
    names = list(series)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            sa, sb = series[a], series[b]
            if sa.source == sb.source or sa.key.country_code != sb.key.country_code:
                continue
            A = {p.period_end: float(p.value) for p in sa.points if p.value is not None}
            B = {p.period_end: float(p.value) for p in sb.points if p.value is not None}
            pairs = []
            for d, v in A.items():
                for shift in (0, -1, 1):
                    if d + timedelta(days=shift) in B:
                        pairs.append((v, B[d + timedelta(days=shift)]))
                        break
            if len(pairs) < 3:
                continue
            x, y = np.array(pairs).T
            out.append({"series_a": a, "series_b": b, "aligned_weeks": len(pairs),
                        "pearson_r": r4(float(np.corrcoef(x, y)[0, 1])),
                        "mean_abs_diff_pp": r4(float(np.mean(np.abs(x - y)))),
                        "max_abs_diff_pp": r4(float(np.max(np.abs(x - y))))})
    return out


# --------------------------------------------------------------------------- E1 missingness
def _missingness_job(args: tuple) -> list[dict]:
    snapshot, cfg, name = args
    series = D.load_series(Path(snapshot), [sp for sp in specs(cfg) if sp.name == name])[name]
    burn = cfg["burn_in_weeks"]
    refs = {m: run_prospective(m, series.key, series.points, CFG, start=burn) for m in METHODS}
    out = []
    mcfg = cfg["missingness"]
    for pattern, block in mcfg["patterns"].items():
        for rate in mcfg["rates"]:
            for rep in range(mcfg["replicates"]):
                rng = np.random.default_rng(seed_for(cfg["seed"], "E1", name, pattern, rate, rep))
                masked = (D.mask_mcar(series.points, rate, rng) if block is None
                          else D.mask_blocks(series.points, rate, block, rng))
                observed = [p.value is not None for p in masked]
                for policy in mcfg["policies"]:
                    fill = {"aware": None, "zero_fill": "zero", "interpolate": "interp"}[policy]
                    for m in METHODS:
                        res = run_prospective(m, series.key, masked, CFG, start=burn, fill=fill)
                        metrics = compare_to_reference(res, refs[m], observed)
                        out.append({"series": name, "pattern": pattern, "rate": rate, "replicate": rep,
                                    "policy": policy, "method": m,
                                    **{k: r4(v) if isinstance(v, float) else v for k, v in metrics.items()}})
    return out


def missingness(cfg: dict, snapshot: Path, workers: int) -> Path:
    started = time.time()
    series = D.load_series(snapshot, specs(cfg))
    jobs = [(str(snapshot), cfg, n) for n in series]
    rows: list[dict] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for part in pool.map(_missingness_job, jobs):
            rows.extend(part)
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["series"], r["pattern"], r["rate"], r["policy"], r["method"])].append(r)
    summary = []
    metric_keys = ["false_alerts_per100", "missed_alerts_per100", "missed_share_of_reference_alerts",
                   "missed_share_on_observed_weeks", "abstentions_per100", "trend_direction_agreement",
                   "trend_agreement_when_decided", "trend_abstention_rate", "trend_slope_mae"]
    for (s, pat, rate, pol, m), rs in sorted(groups.items()):
        row = {"series": s, "pattern": pat, "rate": rate, "policy": pol, "method": m,
               "replicates": len(rs), "reference_alerts": rs[0]["reference_alerts"]}
        for k in metric_keys:
            vals = [x[k] for x in rs]
            lo, hi = ci95(vals)
            row[f"{k}_mean"], row[f"{k}_p2.5"], row[f"{k}_p97.5"] = r4(mean(vals)), r4(lo), r4(hi)
        summary.append(row)
    return write_outputs("e1_missingness", rows, summary, run_meta("e1_missingness", cfg, snapshot, series, started))


# --------------------------------------------------------------------------- E2 delay
def delay(cfg: dict, snapshot: Path) -> Path:
    started = time.time()
    series = D.load_series(snapshot, specs(cfg))
    burn = cfg["burn_in_weeks"]
    rows, summary = [], []
    for name, s in series.items():
        values = [float(p.value) if p.value is not None else None for p in s.points]
        for m in METHODS:
            ref = run_prospective(m, s.key, s.points, CFG, start=burn)
            ref_flags = [t for t, r in enumerate(ref) if r is not None and r.flag is True]
            onsets = [t for t in ref_flags if t - 1 not in ref_flags]  # first week of each episode
            for d in cfg["delay"]["weeks"]:
                res = run_prospective(m, s.key, s.points, CFG, start=burn, delay=d)
                metrics = compare_to_reference(res, ref)
                flags = {t for t, r in enumerate(res) if r is not None and r.flag is True}
                lags, rises, missed, censored = [], [], 0, 0
                for w in onsets:
                    if w + d >= len(s.points):
                        # Right-censored: week w's data would arrive after the study window
                        # ends, so the episode cannot be judged (not a miss).
                        censored += 1
                        continue
                    # Week w's data reach the delayed system at decision week w + d, so the
                    # episode's alert is the first delayed flag at t >= w + d (within 4 weeks).
                    seen = [t for t in sorted(flags) if t >= w + d][:1]
                    if seen and seen[0] - w <= d + 4:
                        lag = seen[0] - w
                        lags.append(lag)
                        if values[w] is not None and seen[0] < len(values) and values[seen[0]] is not None:
                            rises.append(values[seen[0]] - values[w])
                    else:
                        missed += 1
                statuses = [r.status for r in res if r is not None and r.status]
                row = {
                    "series": name, "method": m, "delay_weeks": d,
                    "alert_episodes": len(onsets),
                    "episodes_alerted": len(lags), "episodes_missed": missed,
                    "episodes_censored": censored,
                    "mean_alert_lag_weeks": r4(mean(lags)) if lags else None,
                    "mean_change_by_alert_pp": r4(mean(rises)) if rises else None,
                    "trend_direction_agreement_vs_no_delay": metrics["trend_direction_agreement"],
                    "stale_status_per100": r4(100 * statuses.count("stale_data") / len(statuses)) if statuses else None,
                    "false_alerts_per100": metrics["false_alerts_per100"],
                    "missed_alerts_per100": metrics["missed_alerts_per100"],
                }
                rows.append({k: r4(v) if isinstance(v, float) else v for k, v in row.items()})
    pooled = set(cfg["pooled_series"])
    for m in METHODS:
        for d in cfg["delay"]["weeks"]:
            rs = [r for r in rows if r["method"] == m and r["delay_weeks"] == d and r["series"] in pooled]
            summary.append({
                "method": m, "delay_weeks": d,
                "alert_episodes": sum(r["alert_episodes"] for r in rs),
                "episodes_alerted": sum(r["episodes_alerted"] for r in rs),
                "episodes_missed": sum(r["episodes_missed"] for r in rs),
                "episodes_censored": sum(r["episodes_censored"] for r in rs),
                "stale_status_per100_mean": r4(mean([r["stale_status_per100"] for r in rs if r["stale_status_per100"] is not None])),
                "mean_alert_lag_weeks": r4(mean([r["mean_alert_lag_weeks"] for r in rs if r["mean_alert_lag_weeks"] is not None])),
                "mean_change_by_alert_pp": r4(mean([r["mean_change_by_alert_pp"] for r in rs if r["mean_change_by_alert_pp"] is not None])),
                "trend_direction_agreement_vs_no_delay": r4(mean([r["trend_direction_agreement_vs_no_delay"] for r in rs])),
            })
    return write_outputs("e2_delay", rows, summary, run_meta("e2_delay", cfg, snapshot, series, started))


# --------------------------------------------------------------------- E3 anomaly detection
def _place_events(rng: np.random.Generator, n: int, burn: int, length: int, k: int, spacing: int) -> list[int]:
    for _ in range(10_000):
        starts = sorted(rng.integers(burn, n - length, size=k).tolist())
        if all(b - a >= spacing for a, b in zip(starts, starts[1:])):
            return starts
    raise RuntimeError("could not place events; series too short")


def _anomaly_job(args: tuple) -> list[dict]:
    snapshot, cfg, name = args
    s = D.load_series(Path(snapshot), [sp for sp in specs(cfg) if sp.name == name])[name]
    icfg, burn = cfg["injection"], cfg["burn_in_weeks"]
    acc: dict[tuple, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for delta in icfg["deltas_pp"]:
        for length in icfg["lengths_weeks"]:
            for rep in range(icfg["replicates"]):
                rng = np.random.default_rng(seed_for(cfg["seed"], "E3", name, delta, length, rep))
                starts = _place_events(rng, s.n, burn, length, icfg["events_per_replicate"],
                                       icfg["min_spacing_weeks"])
                pts, _ = D.inject(s.points, starts, length, float(delta))
                events = [list(range(st, st + length)) for st in starts]
                for m in METHODS:
                    res = run_prospective(m, s.key, pts, CFG, start=burn)
                    for k, v in detection_scores(res, events).items():
                        acc[(delta, length, m)][k] += v
    out = []
    for (delta, length, m), counts in sorted(acc.items()):
        out.append({"series": name, "delta_pp": delta, "length_weeks": length, "method": m,
                    **{k: r4(v) if isinstance(v, float) else v for k, v in finalise_detection(counts).items()}})
    return out


def anomaly(cfg: dict, snapshot: Path, workers: int) -> Path:
    started = time.time()
    series = D.load_series(snapshot, specs(cfg))
    rows: list[dict] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for part in pool.map(_anomaly_job, [(str(snapshot), cfg, n) for n in series]):
            rows.extend(part)
    summary = []
    for m in METHODS:
        for delta in cfg["injection"]["deltas_pp"]:
            for length in cfg["injection"]["lengths_weeks"]:
                rs = [r for r in rows if r["method"] == m and r["delta_pp"] == delta
                      and r["length_weeks"] == length and r["series"] in set(cfg["pooled_series"])]
                summary.append({
                    "method": m, "delta_pp": delta, "length_weeks": length, "series": len(rs),
                    **{k: r4(mean([r[k] for r in rs])) for k in
                       ("precision_conservative", "recall_event", "f1", "false_alarms_per100",
                        "mean_detection_delay_weeks")},
                })
    return write_outputs("e3_anomaly", rows, summary, run_meta("e3_anomaly", cfg, snapshot, series, started))


# ------------------------------------------------------------------------------------- main
def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("experiment", choices=["describe", "missingness", "delay", "anomaly", "all"])
    p.add_argument("--snapshot", type=Path)
    p.add_argument("--workers", type=int, default=5)
    a = p.parse_args()
    cfg = load_config()
    snapshot = a.snapshot or latest_snapshot()
    todo = ["describe", "missingness", "delay", "anomaly"] if a.experiment == "all" else [a.experiment]
    for exp in todo:
        t = time.time()
        path = {"describe": lambda: describe(cfg, snapshot),
                "missingness": lambda: missingness(cfg, snapshot, a.workers),
                "delay": lambda: delay(cfg, snapshot),
                "anomaly": lambda: anomaly(cfg, snapshot, a.workers)}[exp]()
        print(f"{exp}: {path.relative_to(ROOT)} ({time.time() - t:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
