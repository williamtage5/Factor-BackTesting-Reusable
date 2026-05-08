from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import yaml

from engine.data_adapter import load_panel_and_benchmark
from engine.feeds import AShareCommission, FactorData
from engine.metrics import build_benchmark_nav, calc_perf_metrics, summarize_execution
from engine.strategy import run_backtrader


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _dump_yaml(path: Path, obj: dict) -> None:
    with path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(obj, f, allow_unicode=True, sort_keys=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="General Backtrader engine runner")
    parser.add_argument(
        "--config",
        default="2_backtesting/2.1_general_engine/configs/default.yaml",
        help="YAML config path relative to project root",
    )
    args = parser.parse_args()

    root = _project_root()
    cfg_path = (root / args.config).resolve()
    cfg = _load_yaml(cfg_path)

    panel, benchmark = load_panel_and_benchmark(root, cfg)
    if panel.empty:
        raise RuntimeError("Panel is empty after alignment/filtering.")
    if benchmark.empty:
        raise RuntimeError("Benchmark data is empty after alignment/filtering.")

    result = run_backtrader(panel, cfg, data_feed_cls=FactorData, commission_cls=AShareCommission)

    bench_nav = build_benchmark_nav(benchmark)

    nav = result.nav_df.merge(bench_nav, on="date", how="left")
    nav["benchmark_nav"] = nav["benchmark_nav"].ffill().bfill()
    nav["excess_nav"] = nav["strategy_nav"] / nav["benchmark_nav"]

    strategy_metrics = calc_perf_metrics(nav["strategy_nav"])
    benchmark_metrics = calc_perf_metrics(nav["benchmark_nav"])
    execution_metrics = summarize_execution(result.execution_log)

    run_ts = datetime.now().strftime("run_%Y%m%d_%H%M%S")
    out_root = (root / cfg["output"]["out_root"]).resolve()
    out_dir = out_root / run_ts
    out_dir.mkdir(parents=True, exist_ok=True)

    _dump_yaml(out_dir / "params_snapshot.yaml", cfg)

    nav.to_csv(out_dir / "nav_timeseries.csv", index=False, encoding="utf-8-sig")
    result.execution_log.to_csv(out_dir / "execution_log.csv", index=False, encoding="utf-8-sig")

    pd.DataFrame([strategy_metrics]).to_csv(out_dir / "metrics_strategy.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame([benchmark_metrics]).to_csv(out_dir / "metrics_benchmark.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame([execution_metrics]).to_csv(out_dir / "metrics_execution.csv", index=False, encoding="utf-8-sig")

    summary = {
        "final_strategy_nav": float(nav["strategy_nav"].iloc[-1]),
        "final_benchmark_nav": float(nav["benchmark_nav"].iloc[-1]),
        "final_excess_nav": float(nav["excess_nav"].iloc[-1]),
        "strategy_ann_return": float(strategy_metrics["ann_return"]),
        "strategy_ann_vol": float(strategy_metrics["ann_vol"]),
        "strategy_max_drawdown": float(strategy_metrics["max_drawdown"]),
        "strategy_calmar": float(strategy_metrics["calmar"]),
        "benchmark_ann_return": float(benchmark_metrics["ann_return"]),
        "benchmark_ann_vol": float(benchmark_metrics["ann_vol"]),
        "benchmark_max_drawdown": float(benchmark_metrics["max_drawdown"]),
        "benchmark_calmar": float(benchmark_metrics["calmar"]),
    }
    pd.DataFrame([summary]).to_csv(out_dir / "summary.csv", index=False, encoding="utf-8-sig")

    if bool(cfg["output"].get("save_orders", True)):
        result.orders_log.to_csv(out_dir / "orders.csv", index=False, encoding="utf-8-sig")
    if bool(cfg["output"].get("save_positions_daily", True)):
        result.positions_daily.to_csv(out_dir / "positions_daily.csv", index=False, encoding="utf-8-sig")

    if bool(cfg["output"].get("save_plot", True)):
        plt.figure(figsize=(11, 5))
        plt.plot(nav["date"], nav["strategy_nav"], label="strategy_nav")
        plt.plot(nav["date"], nav["benchmark_nav"], label="benchmark_nav")
        plt.plot(nav["date"], nav["excess_nav"], label="excess_nav")
        plt.title("Strategy / Benchmark / Excess NAV")
        plt.xlabel("Date")
        plt.ylabel("NAV")
        plt.legend()
        plt.tight_layout()
        plt.savefig(out_dir / "nav_curve.png", dpi=160)
        plt.close()

    print("Completed backtest run")
    print(f"output_dir={out_dir}")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
