"""Frozen snapshot -> engine series, and isolated experimental perturbations.

Nothing here touches the database or the snapshot file: every perturbation returns a NEW list of
points (an experimental copy). Missingness states are preserved exactly:

  * a stored missing value stays value=None, data_status='missing' (never 0);
  * an experimentally masked value becomes value=None, data_status='missing_experimental', so
    simulated gaps can always be told apart from gaps in the source;
  * a true zero stays 0 and is never masked differently from any other value.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np

from app.analysis.models import Point, SeriesKey

EXPERIMENTAL_MISSING = "missing_experimental"


@dataclass(frozen=True)
class Series:
    """One frozen series: identity + chronological points (one per weekly period)."""

    name: str
    source: str
    key: SeriesKey
    points: tuple[Point, ...]

    @property
    def n(self) -> int:
        return len(self.points)

    @property
    def n_missing(self) -> int:
        return sum(1 for p in self.points if p.value is None)


@dataclass(frozen=True)
class SeriesSpec:
    name: str
    source: str
    country_code: str
    indicator: str
    stream: str | None


def snapshot_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_series(snapshot_dir: Path, specs: list[SeriesSpec]) -> dict[str, Series]:
    """Read the frozen CSV and return the requested series (total, i.e. pathogen IS NULL)."""
    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    data_file = snapshot_dir / manifest["file"]
    if snapshot_digest(data_file) != manifest["sha256"]:
        raise ValueError(f"{data_file} does not match its manifest checksum; refusing to run.")
    rows = list(csv.DictReader(data_file.open(encoding="utf-8")))
    out: dict[str, Series] = {}
    for spec in specs:
        selected = [
            r for r in rows
            if r["source"] == spec.source and r["country_code"] == spec.country_code
            and r["indicator"] == spec.indicator and r["pathogen"] == ""
            and (r["stream"] or None) == spec.stream
        ]
        if not selected:
            raise ValueError(f"series {spec.name} not found in snapshot")
        selected.sort(key=lambda r: r["period_start"])
        points = tuple(
            Point(
                observation_id=r["observation_id"],
                period_start=date.fromisoformat(r["period_start"]),
                period_end=date.fromisoformat(r["period_end"]),
                value=Decimal(r["value"]) if r["value"] != "" else None,
                data_status=r["data_status"],
                flags=tuple(f for f in r["quality_flags"].split(";") if f),
            )
            for r in selected
        )
        key = SeriesKey(
            geography_id=f"{spec.country_code}-national",
            country_code=spec.country_code,
            disease="influenza",
            pathogen=None,
            # The engine only screens indicators that have a rule; experiments analyse every
            # positivity series under the influenza_positivity rule (same unit and scale).
            indicator="influenza_positivity",
            surveillance_stream=spec.stream,
            unit="percent",
        )
        out[spec.name] = Series(spec.name, spec.source, key, points)
    return out


def mask_mcar(points: tuple[Point, ...], rate: float, rng: np.random.Generator) -> tuple[Point, ...]:
    """Missing completely at random: mask round(rate * n_observed) observed values."""
    observed = [i for i, p in enumerate(points) if p.value is not None]
    k = int(round(rate * len(observed)))
    chosen = set(rng.choice(observed, size=k, replace=False).tolist()) if k else set()
    return tuple(_masked(p) if i in chosen else p for i, p in enumerate(points))


def mask_blocks(
    points: tuple[Point, ...], rate: float, block: int, rng: np.random.Generator
) -> tuple[Point, ...]:
    """Contiguous gaps (e.g. a site or stream not reporting for several weeks): mask blocks of
    `block` consecutive observed weeks until about rate * n_observed values are masked."""
    observed = [i for i, p in enumerate(points) if p.value is not None]
    target = int(round(rate * len(observed)))
    chosen: set[int] = set()
    attempts = 0
    while len(chosen) < target and attempts < 10_000:
        attempts += 1
        start = int(rng.integers(0, max(1, len(points) - block + 1)))
        chosen.update(i for i in range(start, min(start + block, len(points))) if points[i].value is not None)
    # trim overshoot deterministically from the end of the chosen set
    for i in sorted(chosen, reverse=True)[: max(0, len(chosen) - target)]:
        chosen.discard(i)
    return tuple(_masked(p) if i in chosen else p for i, p in enumerate(points))


def _masked(p: Point) -> Point:
    return replace(p, value=None, data_status=EXPERIMENTAL_MISSING)


def zero_filled(points: tuple[Point, ...]) -> tuple[Point, ...]:
    """CONVENTIONAL (naive) handling: every missing value treated as a reported 0."""
    return tuple(
        replace(p, value=Decimal(0), data_status="reported") if p.value is None else p
        for p in points
    )


def interpolated(points: tuple[Point, ...]) -> tuple[Point, ...]:
    """CONVENTIONAL handling: linear interpolation between neighbours; leading/trailing gaps
    carry the nearest observed value. Imputed values are marked as reported (as a naive
    pipeline would), so downstream code cannot tell them apart.

    Interpolation uses every point it is given, so experiments must pass ONLY the data visible
    at the decision week (methods.run_prospective(fill="interp") does this); applying it to a
    whole series would fill gaps with future values (look-ahead bias)."""
    idx = [i for i, p in enumerate(points) if p.value is not None]
    if not idx:
        return points
    xs = np.array(idx, dtype=float)
    ys = np.array([float(points[i].value) for i in idx])
    filled = np.interp(np.arange(len(points), dtype=float), xs, ys)
    return tuple(
        replace(p, value=Decimal(str(round(float(filled[i]), 6))), data_status="reported")
        if p.value is None else p
        for i, p in enumerate(points)
    )


def inject(
    points: tuple[Point, ...], starts: list[int], length: int, delta: float
) -> tuple[tuple[Point, ...], set[int]]:
    """Add `delta` (percentage points) to `length` consecutive weeks from each start, capped at
    100. Weeks with no value stay missing (an outbreak cannot be seen in a week nobody reported).
    Returns the new points and the labelled (injected) week indices."""
    labelled: set[int] = set()
    out = list(points)
    for s in starts:
        for i in range(s, min(s + length, len(points))):
            labelled.add(i)
            p = out[i]
            if p.value is not None:
                out[i] = replace(p, value=Decimal(str(min(100.0, float(p.value) + delta))))
    return tuple(out), labelled
