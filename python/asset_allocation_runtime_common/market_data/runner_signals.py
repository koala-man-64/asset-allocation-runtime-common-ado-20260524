from __future__ import annotations

import numpy as np
import pandas as pd


RUNNER_DISCOVERY_SIGNAL_VERSION = 1


def _safe_div(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    denom = denominator.where(denominator != 0)
    return numerator.where(denom.notna()).divide(denom)


def _clip_unit(series: pd.Series) -> pd.Series:
    return series.clip(lower=0.0, upper=1.0)


def add_runner_discovery_signals(df: pd.DataFrame) -> pd.DataFrame:
    """Add daily runner-discovery research fields from OHLCV bars.

    The fields are point-in-time ranking inputs for watchlists. Prior-high,
    dry-up, and base-age calculations use completed bars before the signal date.
    Same-day range, close-location, and survivor/failure flags are valid only
    after the signal date has closed.
    """

    out = df.copy()
    required = {"date", "high", "low", "close", "volume", "symbol"}
    missing = required.difference(out.columns)
    if missing:
        raise ValueError(f"Missing required columns for runner discovery signals: {sorted(missing)}")

    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["symbol"] = out["symbol"].astype("string").str.strip().str.upper()
    for column in ("high", "low", "close", "volume"):
        out[column] = pd.to_numeric(out[column], errors="coerce")

    out = out.dropna(subset=["date", "symbol"]).sort_values(["symbol", "date"]).reset_index(drop=True)
    if out.empty:
        return out

    frames: list[pd.DataFrame] = []
    for _symbol, group in out.groupby("symbol", sort=False, dropna=False):
        frames.append(_add_single_symbol_runner_discovery_signals(group.reset_index(drop=True)))

    result = pd.concat(frames, ignore_index=True)
    return result.replace([np.inf, -np.inf], np.nan)


def _add_single_symbol_runner_discovery_signals(group: pd.DataFrame) -> pd.DataFrame:
    out = group.copy()
    high = out["high"]
    low = out["low"]
    close = out["close"]
    volume = out["volume"]

    prior_high_20d = high.shift(1).rolling(window=20, min_periods=20).max()
    prior_high_55d = high.shift(1).rolling(window=55, min_periods=55).max()
    out["runner_distance_to_20d_high_pct"] = _safe_div(close, prior_high_20d) - 1.0
    out["runner_distance_to_55d_high_pct"] = _safe_div(close, prior_high_55d) - 1.0

    prior_volume_mean_10d = volume.shift(1).rolling(window=10, min_periods=10).mean()
    prior_volume_mean_50d = volume.shift(1).rolling(window=50, min_periods=50).mean()
    out["runner_volume_dryup_10d_50d"] = _safe_div(prior_volume_mean_10d, prior_volume_mean_50d)

    out["runner_close_location_value"] = _clip_unit(_safe_div(close - low, high - low))

    previous_close = close.shift(1)
    true_range = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    prior_atr_14d = true_range.shift(1).rolling(window=14, min_periods=14).mean()
    out["runner_range_expansion_atr"] = _safe_div(true_range, prior_atr_14d)

    breakout_flag = (close > prior_high_20d).fillna(False)
    out["runner_days_since_breakout"] = _days_since_breakout(breakout_flag=breakout_flag, ready=prior_high_20d.notna())

    previous_breakout = breakout_flag.shift(1, fill_value=False).astype(bool)
    previous_breakout_pivot = prior_high_20d.shift(1)
    out["runner_breakout_hold_1d"] = (
        previous_breakout & previous_breakout_pivot.notna() & (close >= previous_breakout_pivot)
    ).astype(int)
    out["runner_failed_breakout_1d"] = (
        previous_breakout & previous_breakout_pivot.notna() & (close < previous_breakout_pivot)
    ).astype(int)

    prior_completed_distance = _safe_div(close.shift(1), prior_high_20d.shift(1)) - 1.0
    out["runner_base_age_days"] = _base_age_days(prior_completed_distance)
    return out


def _days_since_breakout(*, breakout_flag: pd.Series, ready: pd.Series) -> pd.Series:
    values: list[float] = []
    days_since: int | None = None
    for is_ready, is_breakout in zip(ready.fillna(False), breakout_flag.fillna(False), strict=True):
        if not bool(is_ready):
            values.append(np.nan)
            days_since = None
        elif bool(is_breakout):
            days_since = 0
            values.append(0.0)
        elif days_since is None:
            values.append(np.nan)
        else:
            days_since += 1
            values.append(float(days_since))
    return pd.Series(values, index=breakout_flag.index, dtype="float64")


def _base_age_days(prior_completed_distance: pd.Series) -> pd.Series:
    values: list[float] = []
    age = 0
    for distance in prior_completed_distance:
        if pd.isna(distance):
            values.append(np.nan)
            age = 0
        elif -0.12 <= float(distance) <= 0.0:
            age += 1
            values.append(float(age))
        else:
            age = 0
            values.append(0.0)
    return pd.Series(values, index=prior_completed_distance.index, dtype="float64")
