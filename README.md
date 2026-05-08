# Factor BackTesting Modified

本项目是一个基于 **Backtrader** 的 A股因子回测工程，核心目标是：

1. 使用给定股票池与因子序列进行可复现实验；
2. 把交易可行性（停牌、涨跌停、ST/退市风险）纳入回测执行；
3. 通过统一参数文件驱动回测，实现“同一引擎、反复调用”；
4. 支持参数敏感性分析，且每个参数组合独立产出结果。

---

## 1. 项目结构

```text
Factor BackTesting Modified/
├─ data/
│  └─ 2015-2023dataset/synthesized_factors/      # 因子日频文件（trade_date, stock_code, factor）
├─ 0_common/
│  └─ request_from_sqlsever/                      # SQLServer/Wind 请求公共模块
├─ 1_data_request/
│  ├─ 1.1_OHLC/                                   # A股日线请求脚本 + SQL + 输出
│  ├─ 1.2_SH.300/                                 # 沪深300请求脚本 + SQL + 输出
│  └─ 1.3_trade_condition/                        # 可交易条件构建脚本 + SQL + 输出
└─ 2_backtesting/
   ├─ 2.1_general_engine/                         # 通用回测引擎（Backtrader）
   │  ├─ configs/                                 # 参数文件（default/full_run/smoke）
   │  ├─ engine/
   │  │  ├─ data_adapter.py                       # 数据对齐与标准化
   │  │  ├─ feeds.py                              # Backtrader DataFeed与费率模型
   │  │  ├─ strategy.py                           # 策略、调仓、风控、执行
   │  │  └─ metrics.py                            # 指标计算
   │  ├─ PARAMETERS.md                            # 参数说明文档
   │  └─ run_backtest.py                          # 单次回测入口
   ├─ 2.2_parameter_sensitivity/                  # 参数敏感性分析
   │  ├─ 2.2.1_rebalance_cycle/
   │  ├─ 2.2.2_topN/
   │  ├─ 2.2.3_weight/
   │  ├─ 2.2.4_commission_cost/
   │  └─ 2.2.5_slippage/
   └─ out/                                        # 所有运行结果（run_YYYYMMDD_HHMMSS）
```

---

## 2. 数据层说明（1_data_request）

### 2.1 `1.1_OHLC`
输出每个交易日的股票日线与交易状态相关字段，主要用于：

- 回测成交与估值（open/high/low/close/volume/amount）；
- 价格风控辅助（涨跌停价、停牌信息）；
- 和因子壳（trade_date + stock_code）严格对齐。

### 2.2 `1.2_SH.300`
输出沪深300日线收盘价（`000300.SH`），用于基准净值与超额净值计算。

### 2.3 `1.3_trade_condition`
输出交易约束（核心字段）：

- `is_suspended`, `is_st_risk`, `is_limit_up`, `is_limit_down`
- `can_buy`, `can_sell`

回测执行会真实使用 `can_buy/can_sell`，避免“理论可交易但现实不可成交”的乐观偏差。

---

## 3. 通用回测引擎（2.1_general_engine）

### 3.1 设计目标

- **通用**：对同一数据结构可反复调用；
- **参数化**：全部关键行为由 YAML 参数控制；
- **可追溯**：每次运行自动保存参数快照；
- **可扩展**：可直接被敏感性分析脚本批量调用。

### 3.2 回测流程

1. `data_adapter.py` 对齐因子、OHLC、交易条件、基准；
2. `strategy.py` 在 Backtrader 中执行：
   - T信号、T+1执行（`signal_lag=1`）；
   - 先卖后买；
   - 受 `can_buy/can_sell` 约束；
   - long-only（默认不允许反手）；
   - 风控（止损/止盈/移动止损/最大回撤停机）。
3. `metrics.py` 计算策略/基准/执行质量；
4. 输出到 `2_backtesting/out/run_时间戳`。

### 3.3 参数文件驱动

入口脚本：

```powershell
python 2_backtesting/2.1_general_engine/run_backtest.py --config 2_backtesting/2.1_general_engine/configs/default.yaml
```

参数分组见：
- [PARAMETERS.md](2_backtesting/2.1_general_engine/PARAMETERS.md)

核心可调项包括：

- 信号参数：`fast_period/slow_period/momentum_period/threshold`
- 调仓与持仓：`rebalance_freq/max_positions/order_pct`
- 权重方式：`weight_mode = equal/inv_vol/risk_parity`
- 成本参数：`commission/slippage/stamp_duty`
- 风控参数：`stop_loss/take_profit/trailing_stop/max_drawdown_stop`
- 交易规则：`allow_reverse/min_hold_days/cooldown_days/use_can_buy_sell`

---

## 4. 输出规范（2_backtesting/out）

每次运行创建：

```text
2_backtesting/out/run_YYYYMMDD_HHMMSS/
```

典型输出：

- `params_snapshot.yaml`：本次完整参数快照
- `nav_timeseries.csv`：策略/基准/超额净值
- `summary.csv`：关键汇总指标
- `metrics_strategy.csv` / `metrics_benchmark.csv` / `metrics_execution.csv`
- `execution_log.csv`：执行日志
- `orders.csv`：订单日志
- `positions_daily.csv`：每日持仓
- `turnover_daily.csv` / `metrics_turnover.csv`：换手率
- `nav_curve.png`：净值曲线图

---

## 5. 参数敏感性分析（2.2_parameter_sensitivity）

五个子目录分别对应一个独立敏感性入口：

1. `2.2.1_rebalance_cycle`
2. `2.2.2_topN`
3. `2.2.3_weight`
4. `2.2.4_commission_cost`
5. `2.2.5_slippage`

### 5.1 运行方式

每个目录独立运行（读取本目录 `grid.yaml`）：

```powershell
python 2_backtesting/2.2_parameter_sensitivity/2.2.1_rebalance_cycle/run_grid.py
python 2_backtesting/2.2_parameter_sensitivity/2.2.2_topN/run_grid.py
python 2_backtesting/2.2_parameter_sensitivity/2.2.3_weight/run_grid.py
python 2_backtesting/2.2_parameter_sensitivity/2.2.4_commission_cost/run_grid.py
python 2_backtesting/2.2_parameter_sensitivity/2.2.5_slippage/run_grid.py
```

或一键顺序执行：

```powershell
python 2_backtesting/2.2_parameter_sensitivity/run_all.py
```

### 5.2 输出约定

- 每个参数组合独立调用通用引擎；
- 每个参数组合独立生成一个 `run_*` 结果目录到 `2_backtesting/out`；
- 不做聚合 report（按你的要求）。

---

## 6. 最近关键修改

1. 引入 `2.1_general_engine` 通用参数化引擎（Backtrader）。
2. 引入 `2.2_parameter_sensitivity` 五类独立入口。
3. 引入换手率输出（`turnover_daily` 与 `metrics_turnover`）。
4. 修复 long-only 异常：
   - 防止同日重复卖单导致“过度卖出 -> 负仓”；
   - 增加 pending 订单去重与非负目标仓位保护；
   - 修复后已验证不再出现 `max_drawdown < -100%` 的异常净值穿零问题。

---

## 7. 依赖与环境

建议环境：

- Python 3.10+
- `pandas`
- `pyyaml`
- `matplotlib`
- `backtrader`
- （数据请求）`pyodbc`

---

## 8. 使用建议

1. 正式实验前先用 `smoke.yaml` 跑短区间检查流程；
2. 确认 `1_data_request` 三类数据与因子壳对齐后再跑全量；
3. 对比实验仅改一个维度，其余参数固定，避免解释混淆。
