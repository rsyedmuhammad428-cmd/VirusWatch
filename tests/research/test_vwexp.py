"""Integrity tests for the Chunk 3 experiment library. All series here are TEST FIXTURES."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import numpy as np
import pytest

from app.analysis.models import AnalysisConfig, Point, SeriesKey
from research.vwexp import data as D
from research.vwexp.methods import WeekResult, comparator_week, run_prospective
from research.vwexp.metrics import compare_to_reference, detection_scores, finalise_detection

KEY = SeriesKey("g", "XX", "influenza", None, "influenza_positivity", "sentinel", "percent")


def series(values: list[float | None], start: date = date(2024, 1, 1)) -> tuple[Point, ...]:
    return tuple(
        Point(f"o{i}", start + timedelta(weeks=i), start + timedelta(weeks=i, days=6),
              None if v is None else Decimal(str(v)), "missing" if v is None else "reported")
        for i, v in enumerate(values)
    )


class TestPerturbationsPreserveMissingnessStates:
    def test_mcar_masks_the_requested_share_and_never_writes_zero(self):
        pts = series([float(i % 7) for i in range(100)])  # includes true zeros
        out = D.mask_mcar(pts, 0.2, np.random.default_rng(1))
        masked = [p for p in out if p.data_status == D.EXPERIMENTAL_MISSING]
        assert len(masked) == 20
        assert all(p.value is None for p in masked)
        # unmasked true zeros remain true zeros
        assert all(o.value == p.value for o, p in zip(pts, out) if p.data_status != D.EXPERIMENTAL_MISSING)

    def test_source_gaps_are_never_relabelled(self):
        pts = series([1.0, None, 3.0, None, 5.0] * 10)
        out = D.mask_mcar(pts, 0.3, np.random.default_rng(2))
        assert all(o.data_status == "missing" for o, p in zip(pts, out) if o.value is None)
        assert all(p.data_status == "missing" for o, p in zip(pts, out) if o.value is None)

    def test_same_seed_same_mask(self):
        pts = series([1.0] * 50)
        a = D.mask_blocks(pts, 0.2, 4, np.random.default_rng(7))
        b = D.mask_blocks(pts, 0.2, 4, np.random.default_rng(7))
        assert a == b
        assert sum(p.value is None for p in a) == 10

    def test_conventional_fills_are_labelled_as_such_by_construction(self):
        pts = series([2.0, None, 4.0])
        assert [float(p.value) for p in D.zero_filled(pts)] == [2.0, 0.0, 4.0]
        assert [float(p.value) for p in D.interpolated(pts)] == [2.0, 3.0, 4.0]

    def test_injection_skips_blank_weeks_and_caps_at_100(self):
        pts = series([50.0, None, 98.0])
        out, labelled = D.inject(pts, [0], 3, 5.0)
        assert [None if p.value is None else float(p.value) for p in out] == [55.0, None, 100.0]
        assert labelled == {0, 1, 2}

    def test_originals_are_not_modified(self):
        pts = series([1.0, 2.0, 3.0])
        D.mask_mcar(pts, 0.5, np.random.default_rng(0))
        D.inject(pts, [0], 2, 9.0)
        assert [float(p.value) for p in pts] == [1.0, 2.0, 3.0]


class TestNoLookAhead:
    def test_comparators_use_only_the_past(self):
        flat = series([5.0] * 9 + [5.0])
        spike = series([5.0] * 9 + [50.0])
        assert comparator_week("moving_avg", flat).flag is False
        assert comparator_week("moving_avg", spike).flag is True

    def test_delay_hides_exactly_d_weeks(self):
        vals = [5.0, 6.0] * 20 + [40.0]
        pts = series(vals)
        cfg = AnalysisConfig()
        now = run_prospective("vw", KEY, pts, cfg, start=10, delay=0)
        late = run_prospective("vw", KEY, pts, cfg, start=10, delay=2)
        assert now[-1].flag is True        # the spike is the current week
        assert late[-1].flag is not True   # two weeks later it has not arrived yet
        assert late[-1].status != "insufficient_data"

    def test_blank_current_week_abstains_in_vw(self):
        pts = series([5.0, 6.0] * 10 + [None])
        assert run_prospective("vw", KEY, pts, AnalysisConfig(), start=5)[-1].flag is None


class TestMetrics:
    def test_compare_to_reference_counts(self):
        ref = [None, WeekResult(True, 1.0, "increasing"), WeekResult(False, 0.0, "no_clear_trend"),
               WeekResult(False, None, None)]
        cond = [None, WeekResult(None, None, None), WeekResult(True, 0.5, "no_clear_trend"),
                WeekResult(False, None, None)]
        m = compare_to_reference(cond, ref)
        assert m["eval_weeks"] == 3
        assert m["false_alerts_per100"] == pytest.approx(100 / 3)
        assert m["missed_alerts_per100"] == pytest.approx(100 / 3)
        assert m["abstentions_per100"] == pytest.approx(100 / 3)
        assert m["trend_direction_agreement"] == 0.5
        assert m["trend_slope_mae"] == 0.5

    def test_detection_scores_and_pooling(self):
        res = [WeekResult(f) for f in (False, True, True, False, True, False)]
        events = [[1, 2], [5]]
        s = detection_scores(res, events)
        assert (s["detected"], s["tp_flags"], s["fp_flags"], s["non_labelled_weeks"]) == (1, 2, 1, 3)
        f = finalise_detection(s)
        assert f["recall_event"] == 0.5 and f["precision_conservative"] == pytest.approx(2 / 3)
        assert f["mean_detection_delay_weeks"] == 0.0
        assert f["false_alarms_per100"] == pytest.approx(100 / 3)


class TestNoLookAheadInConventionalFills:
    def test_interpolation_never_uses_future_values(self):
        # Week 10 is blank; week 11 is huge. A prospective fill at week 10 must not see week 11.
        vals = [5.0, 6.0] * 5 + [None, 90.0]
        pts = series(vals)
        res = run_prospective("moving_avg", KEY, pts, AnalysisConfig(), start=8, fill="interp")
        # carried forward 6.0 (last observed), not interpolated towards 90
        assert res[10].flag is False

    def test_missed_on_observed_weeks_is_separated(self):
        ref = [WeekResult(True), WeekResult(True)]
        cond = [WeekResult(None), WeekResult(False)]
        m = compare_to_reference(cond, ref, observed=[False, True])
        assert m["missed_share_of_reference_alerts"] == 1.0
        assert m["missed_share_on_observed_weeks"] == 1.0  # only week 1 counts here
        m2 = compare_to_reference(cond, ref, observed=[False, False])
        assert m2["missed_share_on_observed_weeks"] != m2["missed_share_on_observed_weeks"]  # NaN
