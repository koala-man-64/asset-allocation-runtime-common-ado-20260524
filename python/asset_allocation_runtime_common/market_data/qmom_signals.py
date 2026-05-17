from __future__ import annotations

import numpy as np
import pandas as pd


QMOM_RESEARCH_SCORE_VERSION = 1


def _safe_div(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    denom = denominator.where(denominator != 0)
    return numerator.where(denom.notna()).divide(denom)


def _clip_unit(series: pd.Series) -> pd.Series:
    return series.clip(lower=0.0, upper=1.0)


def add_qmom_research_signals(df: pd.DataFrame) -> pd.DataFrame:
    """Add Qullamaggie-style research ranking fields from daily OHLCV bars.

    These columns are research/watchlist inputs only. Breakout thresholds use
    prior completed bars, while same-day volume and close are only valid after
    the signal date has closed and before any next-session execution decision.
    """

    out = df.copy()
    required = {"date", "high", "low", "close", "volume", "symbol"}
    missing = required.difference(out.columns)
    if missing:
        raise ValueError(f"Missing required columns for QMom research signals: {sorted(missing)}")

    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    out["symbol"] = out["symbol"].astype("string").str.strip().str.upper()
    for column in ("high", "low", "close", "volume"):
        out[column] = pd.to_numeric(out[column], errors="coerce")

    out = out.dropna(subset=["date", "symbol"]).sort_values(["symbol", "date"]).reset_index(drop=True)
    if out.empty:
        return out

    frames: list[pd.DataFrame] = []
    for _symbol, group in out.groupby("symbol", sort=False, dropna=False):
        frames.append(_add_single_symbol_qmom_research_signals(group.reset_index(drop=True)))

    result = pd.concat(frames, ignore_index=True)
    return result.replace([np.inf, -np.inf], np.nan)


def _add_single_symbol_qmom_research_signals(group: pd.DataFrame) -> pd.DataFrame:
    out = group.copy()
    high = out["high"]
    low = out["low"]
    close = out["close"]
    volume = out["volume"]

    adr_daily = _safe_div(high - low, close)
    out["qmom_adr_pct_20d"] = adr_daily.rolling(window=20, min_periods=20).mean()

    prior_volume_mean_50d = volume.shift(1).rolling(window=50, min_periods=50).mean()
    out["qmom_volume_ratio_1d_50d"] = _safe_div(volume, prior_volume_mean_50d)

    prior_range_5d = (
        high.shift(1).rolling(window=5, min_periods=5).max()
        - low.shift(1).rolling(window=5, min_periods=5).min()
    )
    prior_range_20d = (
        high.shift(1).rolling(window=20, min_periods=20).max()
        - low.shift(1).rolling(window=20, min_periods=20).min()
    )
    out["qmom_range_contraction_5d_20d"] = _safe_div(prior_range_5d, prior_range_20d)

    prior_high_20d = high.shift(1).rolling(window=20, min_periods=20).max()
    out["qmom_breakout_close_above_20d_high"] = (close > prior_high_20d).fillna(False).astype(int)
    out["qmom_breakout_distance_20d_pct"] = _safe_div(close, prior_high_20d) - 1.0

    sma_50d = (
        pd.to_numeric(out["sma_50d"], errors="coerce")
        if "sma_50d" in out.columns
        else close.rolling(window=50, min_periods=50).mean()
    )
    sma_200d = (
        pd.to_numeric(out["sma_200d"], errors="coerce")
        if "sma_200d" in out.columns
        else close.rolling(window=200, min_periods=200).mean()
    )
    out["qmom_trend_filter"] = ((close > sma_50d) & (sma_50d > sma_200d)).fillna(False).astype(int)

    breakout_component = out["qmom_breakout_close_above_20d_high"].astype("float64")
    trend_component = out["qmom_trend_filter"].astype("float64")
    volume_component = _clip_unit(out["qmom_volume_ratio_1d_50d"] / 3.0)
    tightness_component = 1.0 - _clip_unit(out["qmom_range_contraction_5d_20d"])
    adr_component = _clip_unit(out["qmom_adr_pct_20d"] / 0.10)

    ready = (
        prior_high_20d.notna()
        & prior_volume_mean_50d.notna()
        & out["qmom_range_contraction_5d_20d"].notna()
        & out["qmom_adr_pct_20d"].notna()
        & sma_50d.notna()
        & sma_200d.notna()
    )
    score = 100.0 * (
        (0.25 * breakout_component)
        + (0.25 * trend_component)
        + (0.20 * volume_component)
        + (0.20 * tightness_component)
        + (0.10 * adr_component)
    )
    out["qmom_daily_research_score"] = score.where(ready)
    return out
