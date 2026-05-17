from __future__ import annotations

import pandas as pd
import pytest

from asset_allocation_runtime_common.market_data.runner_signals import add_runner_discovery_signals


RUNNER_COLUMNS = [
    "runner_distance_to_20d_high_pct",
    "runner_distance_to_55d_high_pct",
    "runner_base_age_days",
    "runner_volume_dryup_10d_50d",
    "runner_close_location_value",
    "runner_range_expansion_atr",
    "runner_days_since_breakout",
    "runner_breakout_hold_1d",
    "runner_failed_breakout_1d",
]


def _market_frame(rows: int = 90) -> pd.DataFrame:
    dates = pd.date_range("2024-01-01", periods=rows, freq="B")
    return pd.DataFrame(
        {
            "date": dates,
            "symbol": ["test"] * rows,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1_000.0,
        }
    )


def test_runner_discovery_signals_add_expected_columns_and_warmup_nulls() -> None:
    out = add_runner_discovery_signals(_market_frame())

    assert set(RUNNER_COLUMNS).issubset(out.columns)
    assert out.loc[:19, "runner_distance_to_20d_high_pct"].isna().all()
    assert out.loc[:54, "runner_distance_to_55d_high_pct"].isna().all()
    assert out.loc[:49, "runner_volume_dryup_10d_50d"].isna().all()


def test_runner_breakout_uses_prior_high_and_marks_next_day_hold() -> None:
    df = _market_frame()
    df.loc[60, ["high", "low", "close", "volume"]] = [120.0, 102.0, 105.0, 8_000.0]
    df.loc[61, ["high", "low", "close"]] = [106.0, 103.0, 104.0]

    out = add_runner_discovery_signals(df)

    assert out.loc[60, "runner_distance_to_20d_high_pct"] == pytest.approx((105.0 / 101.0) - 1.0)
    assert out.loc[60, "runner_days_since_breakout"] == 0.0
    assert out.loc[60, "runner_close_location_value"] == pytest.approx((105.0 - 102.0) / (120.0 - 102.0))
    assert out.loc[60, "runner_range_expansion_atr"] == pytest.approx(10.0)
    assert out.loc[60, "runner_base_age_days"] >= 20.0
    assert out.loc[61, "runner_days_since_breakout"] == 1.0
    assert out.loc[61, "runner_breakout_hold_1d"] == 1
    assert out.loc[61, "runner_failed_breakout_1d"] == 0


def test_runner_failed_breakout_marks_next_day_pivot_loss() -> None:
    df = _market_frame()
    df.loc[60, ["high", "low", "close"]] = [120.0, 102.0, 105.0]
    df.loc[61, ["high", "low", "close"]] = [100.0, 95.0, 99.0]

    out = add_runner_discovery_signals(df)

    assert out.loc[61, "runner_breakout_hold_1d"] == 0
    assert out.loc[61, "runner_failed_breakout_1d"] == 1


def test_runner_volume_dryup_uses_prior_completed_volume_not_signal_day() -> None:
    df = _market_frame()
    df.loc[:39, "volume"] = 1_000.0
    df.loc[40:49, "volume"] = 500.0
    df.loc[50, "volume"] = 50_000.0

    out = add_runner_discovery_signals(df)

    assert out.loc[50, "runner_volume_dryup_10d_50d"] == pytest.approx(500.0 / 900.0)


def test_runner_values_are_invariant_to_future_rows() -> None:
    df = _market_frame(100)
    baseline = add_runner_discovery_signals(df)

    mutated = df.copy()
    mutated.loc[71:, ["high", "low", "close", "volume"]] = [500.0, 5.0, 250.0, 10_000_000.0]
    changed = add_runner_discovery_signals(mutated)

    as_of_date = baseline.loc[70, "date"]
    baseline_row = baseline.loc[baseline["date"].eq(as_of_date), RUNNER_COLUMNS].reset_index(drop=True)
    changed_row = changed.loc[changed["date"].eq(as_of_date), RUNNER_COLUMNS].reset_index(drop=True)
    pd.testing.assert_frame_equal(baseline_row, changed_row)
