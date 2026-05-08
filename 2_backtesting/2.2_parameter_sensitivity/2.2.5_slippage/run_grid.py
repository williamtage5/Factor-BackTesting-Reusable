from __future__ import annotations

import itertools
import subprocess
from datetime import datetime
import time
from pathlib import Path
from typing import Any

import pandas as pd
import yaml


def _load_yaml(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _dump_yaml(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(obj, allow_unicode=True, sort_keys=False), encoding="utf-8", newline="\n")


def _set_deep(cfg: dict, dotted_key: str, value: Any) -> None:
    keys = dotted_key.split(".")
    cur = cfg
    for k in keys[:-1]:
        if k not in cur or not isinstance(cur[k], dict):
            cur[k] = {}
        cur = cur[k]
    cur[keys[-1]] = value


def _expand_grid(grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    keys = list(grid.keys())
    values = [grid[k] for k in keys]
    out = []
    for tup in itertools.product(*values):
        out.append(dict(zip(keys, tup)))
    return out


def _latest_run_dir(out_root: Path, before: set[str]) -> Path:
    now = {p.name for p in out_root.glob("run_*") if p.is_dir()}
    created = sorted(list(now - before))
    if not created:
        raise RuntimeError("No new run_ directory found under out_root.")
    return out_root / created[-1]


def _compute_turnover(out_dir: Path) -> dict[str, float]:
    orders_path = out_dir / "orders.csv"
    nav_path = out_dir / "nav_timeseries.csv"
    if (not orders_path.exists()) or (not nav_path.exists()):
        return {
            "turnover_daily_mean": 0.0,
            "turnover_daily_max": 0.0,
            "turnover_total": 0.0,
            "turnover_annualized": 0.0,
        }

    orders = pd.read_csv(orders_path)
    nav = pd.read_csv(nav_path)
    if orders.empty or nav.empty:
        return {
            "turnover_daily_mean": 0.0,
            "turnover_daily_max": 0.0,
            "turnover_total": 0.0,
            "turnover_annualized": 0.0,
        }

    orders["date"] = pd.to_datetime(orders["date"])
    nav["date"] = pd.to_datetime(nav["date"])

    orders["trade_amount"] = (orders["executed_size"].abs() * orders["executed_price"].abs()).fillna(0.0)
    daily_trade = orders.groupby("date", as_index=False)["trade_amount"].sum()

    merged = nav[["date", "portfolio_value"]].merge(daily_trade, on="date", how="left")
    merged["trade_amount"] = merged["trade_amount"].fillna(0.0)
    merged = merged[merged["portfolio_value"] > 0].copy()
    if merged.empty:
        return {
            "turnover_daily_mean": 0.0,
            "turnover_daily_max": 0.0,
            "turnover_total": 0.0,
            "turnover_annualized": 0.0,
        }

    merged["turnover_daily"] = 0.5 * merged["trade_amount"] / merged["portfolio_value"]

    daily_mean = float(merged["turnover_daily"].mean())
    daily_max = float(merged["turnover_daily"].max())
    total = float(merged["turnover_daily"].sum())
    annualized = float(daily_mean * 252.0)

    merged[["date", "turnover_daily"]].to_csv(out_dir / "turnover_daily.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(
        [
            {
                "turnover_daily_mean": daily_mean,
                "turnover_daily_max": daily_max,
                "turnover_total": total,
                "turnover_annualized": annualized,
            }
        ]
    ).to_csv(out_dir / "metrics_turnover.csv", index=False, encoding="utf-8-sig")

    return {
        "turnover_daily_mean": daily_mean,
        "turnover_daily_max": daily_max,
        "turnover_total": total,
        "turnover_annualized": annualized,
    }


def _sanitize(v: Any) -> str:
    s = str(v)
    s = s.replace(" ", "")
    s = s.replace("/", "-")
    s = s.replace("\\", "-")
    s = s.replace(".", "p")
    return s


def run_grid_experiment() -> list[Path]:
    exp_dir = Path(__file__).resolve().parent
    project_root = exp_dir.parents[2]
    cfg = _load_yaml(exp_dir / "grid.yaml")

    base_cfg_path = (project_root / cfg["base_config"]).resolve()
    base_cfg = _load_yaml(base_cfg_path)
    grid = cfg["grid"]

    combos = _expand_grid(grid)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_tag = f"{cfg['experiment_name']}_{stamp}"

    local_out = exp_dir / "output" / run_tag
    local_out.mkdir(parents=True, exist_ok=True)

    out_root = (project_root / base_cfg["output"]["out_root"]).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    out_dirs: list[Path] = []

    for i, combo in enumerate(combos, start=1):
        bt_cfg = _load_yaml(base_cfg_path)
        for k, v in combo.items():
            _set_deep(bt_cfg, k, v)

        combo_name = "__".join([f"{k.split('.')[-1]}-{_sanitize(v)}" for k, v in combo.items()])
        cfg_path = local_out / "configs" / f"{i:03d}_{combo_name}.yaml"
        _dump_yaml(cfg_path, bt_cfg)

        before = {p.name for p in out_root.glob("run_*") if p.is_dir()}
        cmd = [
            "python",
            "2_backtesting/2.1_general_engine/run_backtest.py",
            "--config",
            str(cfg_path.relative_to(project_root)).replace("\\", "/"),
        ]
        proc = subprocess.Popen(cmd, cwd=str(project_root))
        heartbeat_sec = 60
        last_ping = time.time()
        while proc.poll() is None:
            now = time.time()
            if now - last_ping >= heartbeat_sec:
                ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                print(f"[{ts}] running combo {i}/{len(combos)} ...")
                last_ping = now
            time.sleep(2)
        if proc.returncode != 0:
            raise subprocess.CalledProcessError(proc.returncode, cmd)

        out_dir = _latest_run_dir(out_root, before)
        turnover = _compute_turnover(out_dir)

        out_dirs.append(out_dir)
        print(f"[{i}/{len(combos)}] {combo_name} -> {out_dir}")
        print(f"turnover={turnover}")

    return out_dirs


def main() -> None:
    out_dirs = run_grid_experiment()
    print("Completed runs:")
    for p in out_dirs:
        print(p)


if __name__ == "__main__":
    main()
