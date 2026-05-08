from __future__ import annotations

import subprocess
from pathlib import Path


def main() -> None:
    project_root = Path(__file__).resolve().parents[2]
    scripts = [
        "2_backtesting/2.2_parameter_sensitivity/2.2.1_rebalance_cycle/run_grid.py",
        "2_backtesting/2.2_parameter_sensitivity/2.2.2_topN/run_grid.py",
        "2_backtesting/2.2_parameter_sensitivity/2.2.3_weight/run_grid.py",
        "2_backtesting/2.2_parameter_sensitivity/2.2.4_commission_cost/run_grid.py",
        "2_backtesting/2.2_parameter_sensitivity/2.2.5_slippage/run_grid.py",
    ]
    for s in scripts:
        print(f"Running {s}")
        subprocess.run(["python", s], cwd=str(project_root), check=True)


if __name__ == "__main__":
    main()
