# Parameters Reference (2.1_general_engine)

## data
- `factor_dir`: 因子日文件目录（按日 CSV）。
- `ohlc_dir`: OHLC 日文件目录（按日 CSV）。
- `trade_condition_dir`: 交易状态日文件目录（按日 CSV，至少含 `can_buy/can_sell`）。
- `benchmark_path`: 基准 CSV 路径（沪深300）。
- `factor_column`: 因子列名。
- `start_date`, `end_date`: 回测日期范围（`YYYY-MM-DD`）。

## signal
- `fast_period`: 快线窗口，用于因子平滑。
- `slow_period`: 慢线窗口，用于因子平滑。
- `momentum_period`: 动量窗口（因子差分）。
- `entry_threshold`: 入场阈值。
- `exit_threshold`: 离场阈值。
- `factor_direction`: `top` 选高分，`bottom` 选低分。

## position
- `weight_mode`: 权重模式，支持：
  - `equal`: 等权；
  - `inv_vol`: 波动率倒数加权；
  - `risk_parity`: 风险平价近似（当前按波动率倒数归一化实现，单因子长多组合常用近似）。
- `vol_lookback`: 波动率回看窗口（交易日），用于 `inv_vol/risk_parity`。
- `order_pct`: 单标的目标仓位上限（如 `0.2` 表示 20%）。
- `max_positions`: 最大持仓数。
- `max_weight_per_stock`: 单票权重上限。
- `batch_mode`: 是否分批下单。
- `batch_parts`: 分批份数（`batch_mode=true` 时生效）。

## cost
- `commission`: 双边手续费率（Backtrader commission）。
- `slippage`: 价格滑点比例。
- `stamp_duty`: 卖出印花税率（A股常见设定）。

## risk
- `stop_loss`: 固定止损比例（相对持仓成本）。
- `take_profit`: 固定止盈比例（相对持仓成本）。
- `trailing_stop`: 移动止损回撤比例（相对持仓后最高价）。
- `max_drawdown_stop`: 组合最大回撤停机阈值。

## trading_rules
- `allow_reverse`: 是否允许反手。
- `min_hold_days`: 最小持有天数。
- `cooldown_days`: 卖出后的冷却期天数。
- `rebalance_freq`: 调仓频率，支持 `W/M/Q`。
- `signal_lag`: 信号滞后执行天数（当前实现要求 `1`，即 T 信号在 T+1 执行）。
- `use_can_buy_sell`: 是否启用 `can_buy/can_sell` 约束。

## engine
- `initial_cash`: 初始资金。
- `benchmark_code`: 基准代码（仅记录与核验用途）。
- `exec_price`: 执行价格口径（当前基于 Backtrader bar 交易，默认 close 口径）。

## output
- `out_root`: 输出根目录，运行结果会落在 `out_root/run_YYYYMMDD_HHMMSS`。
- `save_orders`: 是否输出订单日志。
- `save_positions_daily`: 是否输出每日持仓快照。
- `save_plot`: 是否输出净值图。

## 说明
- 全部策略与风控逻辑都在 Backtrader `Strategy` 内执行。
- 每次运行都会把实际参数写入 `params_snapshot.yaml`，用于复现实验。
