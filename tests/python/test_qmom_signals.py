from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from asset_allocation_runtime_common.market_data.qmom_signals import add_qmom_research_signals


QMOM_COLUMNS = [
    "qmom_adr_pct_20d",
    "qmom_volume_ratio_1d_50d",
    "qmom_range_contraction_5d_20d",
    "qmom_breakout_close_above_20d_high",
    "qmom_breakout_distance_20d_pct",
    "qmom_trend_filter",
    "qmom_daily_research_score",
]


def _market_frame(rows: int = 220) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=rows, freq="B")
    close = pd.Series(np.linspace(100.0, 150.0, rows), dtype="float64")
    return pd.DataFrame(
        {
            "date": dates,
            "symbol": ["test"] * rows,
            "high": close + 1.0,
            "low": close - 1.0,
            "close": close,
            "volume": pd.Series(np.arange(rows, dtype="float64") + 1_000.0),
        }
    )


def test_qmom_research_signals_add_expected_columns_and_warmup_nulls() -> None:
    out = add_qmom_research_signals(_market_frame())

    assert set(QMOM_COLUMNS).issubset(out.columns)
    first_score_index = out["qmom_daily_research_score"].first_valid_index()
    assert first_score_index == 199
    assert out.loc[:198, "qmom_daily_research_score"].isna().all()
    assert np.isfinite(out.loc[199:, "qmom_daily_research_score"].dropna()).all()


def test_qmom_volume_ratio_uses_prior_completed_fifty_day_volume() -> None:
    df = _market_frame(80)
    df["volume"] = 1_000.0
    df.loc[50, "volume"] = 5_000.0

    out = add_qmom_research_signals(df)

    assert pd.isna(out.loc[49, "qmom_volume_ratio_1d_50d"])
    assert out.loc[50, "qmom_volume_ratio_1d_50d"] == pytest.approx(5.0)


def test_qmom_breakout_uses_prior_twenty_day_high_not_current_high() -> None:
    df = _market_frame()
    df[["high", "low", "close"]] = [101.0, 99.0, 100.0]
    df.loc[210, ["high", "low", "close"]] = [250.0, 103.0, 105.0]

    out = add_qmom_research_signals(df)

    assert out.loc[210, "qmom_breakout_close_above_20d_high"] == 1
    assert out.loc[210, "qmom_breakout_distance_20d_pct"] == pytest.approx((105.0 / 101.0) - 1.0)


def test_qmom_range_contraction_uses_prior_base_not_signal_day_range() -> None:
    df = _market_frame(80)
    df[["high", "low", "close"]] = [101.0, 99.0, 100.0]
    df.loc[60, ["high", "low", "close"]] = [250.0, 50.0, 150.0]

    out = add_qmom_research_signals(df)

    assert out.loc[60, "qmom_range_contraction_5d_20d"] == pytest.approx(1.0)


def test_qmom_values_are_invariant_to_future_rows() -> None:
    df = _market_frame(230)
    baseline = add_qmom_research_signals(df)

    mutated = df.copy()
    mutated.loc[206:, ["high", "low", "close", "volume"]] = [500.0, 5.0, 250.0, 10_000_000.0]
    changed = add_qmom_research_signals(mutated)

    as_of_date = baseline.loc[205, "date"]
    baseline_row = baseline.loc[baseline["date"].eq(as_of_date), QMOM_COLUMNS].reset_index(drop=True)
    changed_row = changed.loc[changed["date"].eq(as_of_date), QMOM_COLUMNS].reset_index(drop=True)
    pd.testing.assert_frame_equal(baseline_row, changed_row)
