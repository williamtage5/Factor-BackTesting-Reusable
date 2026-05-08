from __future__ import annotations

from pathlib import Path
from typing import Iterable

import pandas as pd


def _read_daily_csvs(folder: Path) -> pd.DataFrame:
    files = sorted([p for p in folder.glob("*.csv") if p.stem.isdigit() and len(p.stem) == 8])
    if not files:
        raise FileNotFoundError(f"No daily csv files found in: {folder}")
    parts = [pd.read_csv(p) for p in files]
    return pd.concat(parts, ignore_index=True)


def _pick_factor_column(factor_df: pd.DataFrame, configured: str) -> str:
    if configured in factor_df.columns:
        return configured
    aliases = [
        "IC-weighted synthesis factor",
        "factor_score",
        "factor",
    ]
    for alias in aliases:
        if alias in factor_df.columns:
            return alias
    raise KeyError(
        f"Factor column '{configured}' not found. Available columns: {list(factor_df.columns)}"
    )


def load_panel_and_benchmark(project_root: Path, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    data_cfg = cfg["data"]

    factor_dir = (project_root / data_cfg["factor_dir"]).resolve()
    ohlc_dir = (project_root / data_cfg["ohlc_dir"]).resolve()
    cond_dir = (project_root / data_cfg["trade_condition_dir"]).resolve()
    benchmark_path = (project_root / data_cfg["benchmark_path"]).resolve()

    factor = _read_daily_csvs(factor_dir)
    ohlc = _read_daily_csvs(ohlc_dir)
    cond = _read_daily_csvs(cond_dir)
    benchmark = pd.read_csv(benchmark_path)

    for df in [factor, ohlc, cond]:
        df["trade_date"] = df["trade_date"].astype(str)
        df["stock_code"] = df["stock_code"].astype(str)
    benchmark["trade_date"] = benchmark["trade_date"].astype(str)

    factor_col = _pick_factor_column(factor, data_cfg["factor_column"])
    factor = factor.rename(columns={factor_col: "factor_score"})

    panel = ohlc.merge(
        factor[["trade_date", "stock_code", "factor_score"]],
        on=["trade_date", "stock_code"],
        how="left",
    )
    panel = panel.merge(
        cond[["trade_date", "stock_code", "can_buy", "can_sell"]],
        on=["trade_date", "stock_code"],
        how="left",
    )

    panel["date"] = pd.to_datetime(panel["trade_date"], format="%Y%m%d", errors="coerce")
    panel = panel.dropna(subset=["date"]).copy()

    start_date = pd.Timestamp(data_cfg["start_date"]).normalize()
    end_date = pd.Timestamp(data_cfg["end_date"]).normalize()
    panel = panel[(panel["date"] >= start_date) & (panel["date"] <= end_date)].copy()

    for col in ["open", "high", "low", "close", "volume", "amount", "factor_score"]:
        panel[col] = pd.to_numeric(panel[col], errors="coerce")

    for col in ["open", "high", "low", "close"]:
        panel.loc[panel[col] <= 0, col] = pd.NA

    panel = panel.sort_values(["stock_code", "date"]).reset_index(drop=True)
    for col in ["open", "high", "low", "close"]:
        panel[col] = panel.groupby("stock_code", group_keys=False)[col].ffill()

    panel["can_buy"] = pd.to_numeric(panel["can_buy"], errors="coerce").fillna(0).astype(int)
    panel["can_sell"] = pd.to_numeric(panel["can_sell"], errors="coerce").fillna(0).astype(int)

    panel = panel.dropna(subset=["open", "high", "low", "close", "factor_score"]).copy()
    panel = panel.rename(columns={"stock_code": "code"})
    panel = panel[
        [
            "date",
            "code",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "amount",
            "can_buy",
            "can_sell",
            "factor_score",
        ]
    ]
    panel = panel.sort_values(["date", "code"]).reset_index(drop=True)

    benchmark["date"] = pd.to_datetime(benchmark["trade_date"], format="%Y%m%d", errors="coerce")
    benchmark = benchmark.dropna(subset=["date"]).copy()
    benchmark = benchmark[(benchmark["date"] >= start_date) & (benchmark["date"] <= end_date)].copy()
    benchmark["close"] = pd.to_numeric(benchmark["close"], errors="coerce")
    benchmark = benchmark.dropna(subset=["close"]).copy()
    benchmark = benchmark[["date", "index_code", "close"]].rename(columns={"close": "benchmark_close"})
    benchmark = benchmark.sort_values("date").reset_index(drop=True)

    return panel, benchmark
