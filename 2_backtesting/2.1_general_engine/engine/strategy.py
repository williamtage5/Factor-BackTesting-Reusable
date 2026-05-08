from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

import backtrader as bt
import pandas as pd


@dataclass
class BacktestResult:
    nav_df: pd.DataFrame
    execution_log: pd.DataFrame
    orders_log: pd.DataFrame
    positions_daily: pd.DataFrame


class GeneralFactorStrategy(bt.Strategy):
    params = dict(
        rebalance_dates=None,
        signal_map=None,
        signal_strength_map=None,
        vol_map=None,
        order_pct=0.2,
        max_positions=20,
        max_weight_per_stock=0.2,
        weight_mode="equal",
        vol_lookback=20,
        batch_mode=False,
        batch_parts=1,
        commission=0.001,
        slippage=0.0005,
        use_can_buy_sell=True,
        min_hold_days=0,
        cooldown_days=0,
        allow_reverse=False,
        stop_loss=0.1,
        take_profit=0.2,
        trailing_stop=0.08,
        max_drawdown_stop=0.25,
    )

    def __init__(self):
        self._rebalance_dates = set(self.p.rebalance_dates or [])
        self._signal_map = self.p.signal_map or {}
        self._signal_strength_map = self.p.signal_strength_map or {}
        self._vol_map = self.p.vol_map or {}

        self._processed_date: str | None = None
        self._open_orders: list = []
        self._pending_codes: set[str] = set()

        self.exec_logs: List[dict] = []
        self.nav_logs: List[dict] = []
        self.order_logs: List[dict] = []
        self.position_logs: List[dict] = []

        self.entry_price: Dict[str, float] = {}
        self.highest_price: Dict[str, float] = {}
        self.hold_days: Dict[str, int] = {}
        self.cooldown_until: Dict[str, str] = {}

        self.peak_value = self.broker.getvalue()
        self.kill_switch_on = False

    def notify_order(self, order):
        if order.status in [order.Completed, order.Canceled, order.Margin, order.Rejected]:
            if order in self._open_orders:
                self._open_orders.remove(order)
            self._pending_codes.discard(order.data._name)

            code = order.data._name
            cur_date = bt.num2date(order.data.datetime[0]).date().isoformat()
            status_name = {
                order.Completed: "Completed",
                order.Canceled: "Canceled",
                order.Margin: "Margin",
                order.Rejected: "Rejected",
            }.get(order.status, str(order.status))

            self.order_logs.append(
                {
                    "date": cur_date,
                    "code": code,
                    "status": status_name,
                    "isbuy": int(order.isbuy()),
                    "created_size": float(order.created.size) if order.created is not None else 0.0,
                    "executed_size": float(order.executed.size),
                    "executed_price": float(order.executed.price),
                    "executed_value": float(order.executed.value),
                    "executed_comm": float(order.executed.comm),
                }
            )

            if order.status == order.Completed:
                pos = self.getposition(order.data)
                if pos.size > 0:
                    self.entry_price[code] = float(pos.price)
                    self.highest_price[code] = max(self.highest_price.get(code, float(pos.price)), float(pos.price))
                    self.hold_days[code] = self.hold_days.get(code, 0)
                else:
                    if code in self.entry_price:
                        del self.entry_price[code]
                    if code in self.highest_price:
                        del self.highest_price[code]
                    if code in self.hold_days:
                        del self.hold_days[code]
                    self.cooldown_until[code] = cur_date

    def _submit_target_size(self, d, target: float):
        code = d._name
        if code in self._pending_codes:
            return None

        # Long-only guard: never intentionally target a negative position.
        if (not self.p.allow_reverse) and target < 0:
            target = 0.0

        cur = float(self.getposition(d).size)
        if abs(float(target) - cur) < 1e-8:
            return None

        o = self.order_target_size(data=d, target=float(target))
        if o is not None:
            self._open_orders.append(o)
            self._pending_codes.add(code)
        return o

    def _record_positions(self, cur_date: str):
        for d in self.datas:
            pos = self.getposition(d).size
            if pos != 0:
                self.position_logs.append(
                    {
                        "date": cur_date,
                        "code": d._name,
                        "size": float(pos),
                        "price": float(d.close[0]),
                        "market_value": float(pos * d.close[0]),
                    }
                )

    def _is_in_cooldown(self, code: str, cur_date: str) -> bool:
        if self.p.cooldown_days <= 0:
            return False
        last_sell_date = self.cooldown_until.get(code)
        if not last_sell_date:
            return False
        d0 = pd.Timestamp(last_sell_date)
        d1 = pd.Timestamp(cur_date)
        return (d1 - d0).days < int(self.p.cooldown_days)

    def _update_risk_state(self):
        cur_value = self.broker.getvalue()
        self.peak_value = max(self.peak_value, cur_value)
        drawdown = 1.0 - (cur_value / self.peak_value if self.peak_value > 0 else 1.0)
        if drawdown >= float(self.p.max_drawdown_stop):
            self.kill_switch_on = True

    def _force_flatten_for_risk(self, cur_date: str) -> int:
        forced_sell = 0
        for d in self.datas:
            code = d._name
            pos = self.getposition(d).size
            if pos <= 0:
                continue

            px = float(d.close[0])
            if px <= 0:
                continue

            self.highest_price[code] = max(self.highest_price.get(code, px), px)
            entry = self.entry_price.get(code, float(self.getposition(d).price))
            highest = self.highest_price.get(code, px)

            stop_loss_hit = px <= entry * (1.0 - float(self.p.stop_loss))
            take_profit_hit = px >= entry * (1.0 + float(self.p.take_profit))
            trail_hit = px <= highest * (1.0 - float(self.p.trailing_stop))
            kill_hit = self.kill_switch_on

            if stop_loss_hit or take_profit_hit or trail_hit or kill_hit:
                can_sell = int(d.can_sell[0]) if self.p.use_can_buy_sell else 1
                if can_sell == 1:
                    self._submit_target_size(d, 0.0)
                    forced_sell += 1

        return forced_sell

    def _build_buy_list(self, cur_date: str) -> list[tuple[str, object, float, float]]:
        signal_df = self._signal_map.get(cur_date)
        if signal_df is None or signal_df.empty:
            return []

        desired_codes = signal_df["code"].head(int(self.p.max_positions)).tolist()
        signal_strength = self._signal_strength_map.get(cur_date, {})
        vol_map = self._vol_map.get(cur_date, {})

        code2data = {d._name: d for d in self.datas}
        buy_candidates = []

        for code in desired_codes:
            d = code2data.get(code)
            if d is None or len(d) == 0:
                continue

            if self.p.use_can_buy_sell and int(d.can_buy[0]) != 1:
                continue

            if self._is_in_cooldown(code, cur_date):
                continue

            pos = self.getposition(d).size
            if pos < 0 and (not self.p.allow_reverse):
                continue

            px = float(d.close[0])
            if px <= 0:
                continue

            strength = float(signal_strength.get(code, 1.0))
            vol = float(vol_map.get(code, 0.0))
            buy_candidates.append((code, d, px, max(0.0, strength), max(0.0, vol)))

        return buy_candidates

    def _sell_non_target_positions(self, target_codes: set[str]) -> int:
        blocked_sell = 0
        for d in self.datas:
            code = d._name
            pos = self.getposition(d).size
            if pos <= 0:
                continue

            min_hold = int(self.p.min_hold_days)
            held_days = int(self.hold_days.get(code, 0))
            if held_days < min_hold:
                continue

            if code not in target_codes:
                can_sell = int(d.can_sell[0]) if self.p.use_can_buy_sell else 1
                if can_sell == 1:
                    self._submit_target_size(d, 0.0)
                else:
                    blocked_sell += 1

        return blocked_sell

    def _rebalance_buys(self, buy_candidates: list[tuple[str, object, float, float, float]]) -> int:
        if not buy_candidates:
            return 0

        cur_value = float(self.broker.getvalue())
        cash_now = float(self.broker.getcash())
        per_name_cap = float(self.p.max_weight_per_stock)
        order_pct = float(self.p.order_pct)

        blocked_buy = 0
        needs = []
        weight_mode = str(self.p.weight_mode).lower()
        eps = 1e-8

        raw_weights: dict[str, float] = {}
        if weight_mode == "equal":
            w = 1.0 / len(buy_candidates)
            for code, *_ in buy_candidates:
                raw_weights[code] = w
        elif weight_mode in {"inv_vol", "risk_parity"}:
            inv_sum = 0.0
            inv_map: dict[str, float] = {}
            for code, _, _, _, vol in buy_candidates:
                inv = 1.0 / max(vol, eps)
                inv_map[code] = inv
                inv_sum += inv
            if inv_sum <= 0:
                w = 1.0 / len(buy_candidates)
                for code, *_ in buy_candidates:
                    raw_weights[code] = w
            else:
                for code, inv in inv_map.items():
                    raw_weights[code] = inv / inv_sum
        else:
            total_strength = sum(x[3] for x in buy_candidates)
            if total_strength <= 0:
                w = 1.0 / len(buy_candidates)
                for code, *_ in buy_candidates:
                    raw_weights[code] = w
            else:
                for code, _, _, strength, _ in buy_candidates:
                    raw_weights[code] = strength / total_strength

        for code, d, px, _, _ in buy_candidates:
            raw_weight = raw_weights.get(code, 0.0) * min(1.0, len(buy_candidates) * order_pct)
            target_weight = min(per_name_cap, raw_weight)
            target_value = max(0.0, target_weight * cur_value)
            current_value = float(self.getposition(d).size * px)
            need_value = max(0.0, target_value - current_value)
            if need_value > 0:
                needs.append((code, d, px, need_value))

        if not needs:
            return blocked_buy

        total_need = sum(x[3] for x in needs)
        gross_need = total_need * (1.0 + float(self.p.commission) + float(self.p.slippage))
        scale = min(1.0, cash_now / gross_need) if gross_need > 0 else 0.0

        batch_parts = int(self.p.batch_parts) if bool(self.p.batch_mode) else 1
        batch_parts = max(1, batch_parts)

        for code, d, px, need_value in needs:
            alloc_value = (need_value * scale) / batch_parts
            if alloc_value <= 0:
                blocked_buy += 1
                continue
            add_size = alloc_value / px
            target_size = self.getposition(d).size + add_size
            self._submit_target_size(d, float(target_size))

        return blocked_buy

    def _step_hold_days(self):
        for d in self.datas:
            code = d._name
            pos = self.getposition(d).size
            if pos > 0:
                self.hold_days[code] = self.hold_days.get(code, 0) + 1

    def _on_bar(self):
        cur_date = bt.num2date(self.datas[0].datetime[0]).date().isoformat()
        if self._processed_date == cur_date:
            return
        self._processed_date = cur_date

        self._update_risk_state()

        # Hard guard: if any short exists (from historical oversell), force flat first.
        if not self.p.allow_reverse:
            for d in self.datas:
                if self.getposition(d).size < 0:
                    self._submit_target_size(d, 0.0)

        forced_sell_n = self._force_flatten_for_risk(cur_date)

        if self.kill_switch_on:
            for o in list(self._open_orders):
                self.cancel(o)

        blocked_sell_n = 0
        blocked_buy_n = 0

        if (not self.kill_switch_on) and (cur_date in self._rebalance_dates):
            for o in list(self._open_orders):
                self.cancel(o)

            signal_df = self._signal_map.get(cur_date)
            target_codes = set(signal_df["code"].tolist()) if signal_df is not None else set()
            blocked_sell_n = self._sell_non_target_positions(target_codes)

            buy_candidates = self._build_buy_list(cur_date)
            blocked_buy_n = self._rebalance_buys(buy_candidates)

        self._step_hold_days()
        self._record_positions(cur_date)

        actual_hold_n = sum(1 for d in self.datas if self.getposition(d).size > 0)
        self.exec_logs.append(
            {
                "date": cur_date,
                "planned_max_positions": int(self.p.max_positions),
                "actual_hold_n": int(actual_hold_n),
                "forced_sell_n": int(forced_sell_n),
                "blocked_buy_n": int(blocked_buy_n),
                "blocked_sell_n": int(blocked_sell_n),
                "cash_after_step": float(self.broker.getcash()),
                "portfolio_value": float(self.broker.getvalue()),
                "kill_switch_on": int(self.kill_switch_on),
            }
        )
        self.nav_logs.append({"date": cur_date, "portfolio_value": float(self.broker.getvalue())})

    def prenext(self):
        self._on_bar()

    def next(self):
        self._on_bar()


def _rebalance_dates(all_dates: list[pd.Timestamp], freq: str) -> list[pd.Timestamp]:
    idx = pd.DatetimeIndex(all_dates).sort_values()
    if freq == "W":
        return list(pd.Series(idx, index=idx).resample("W-FRI").last().dropna().values)
    if freq == "M":
        return list(pd.Series(idx, index=idx).resample("ME").last().dropna().values)
    if freq == "Q":
        return list(pd.Series(idx, index=idx).resample("QE").last().dropna().values)
    raise ValueError(f"Unsupported rebalance_freq: {freq}")


def _build_signals(panel: pd.DataFrame, cfg: dict) -> tuple[list[str], dict[str, pd.DataFrame], dict[str, dict[str, float]], dict[str, dict[str, float]]]:
    signal_cfg = cfg["signal"]
    pos_cfg = cfg["position"]
    rules_cfg = cfg["trading_rules"]

    fast = int(signal_cfg["fast_period"])
    slow = int(signal_cfg["slow_period"])
    mom = int(signal_cfg["momentum_period"])
    entry = float(signal_cfg["entry_threshold"])
    direction = signal_cfg["factor_direction"]
    vol_lb = int(pos_cfg.get("vol_lookback", 20))

    x = panel.copy().sort_values(["code", "date"]).reset_index(drop=True)
    x["fast"] = x.groupby("code", group_keys=False)["factor_score"].transform(lambda s: s.rolling(fast, min_periods=1).mean())
    x["slow"] = x.groupby("code", group_keys=False)["factor_score"].transform(lambda s: s.rolling(slow, min_periods=1).mean())
    x["mom"] = x.groupby("code", group_keys=False)["factor_score"].transform(lambda s: s.diff(mom).fillna(0.0))
    x["signal_strength"] = (x["fast"] - x["slow"]) + x["mom"]
    x["ret"] = x.groupby("code", group_keys=False)["close"].transform(lambda s: s.pct_change())
    x["volatility"] = x.groupby("code", group_keys=False)["ret"].transform(
        lambda s: s.rolling(vol_lb, min_periods=5).std()
    )

    all_dates = sorted(pd.to_datetime(x["date"]).drop_duplicates().tolist())
    all_dates = [pd.Timestamp(d).normalize() for d in all_dates]
    rb_raw = _rebalance_dates(all_dates, rules_cfg["rebalance_freq"])

    lag = int(rules_cfg["signal_lag"])
    if lag != 1:
        raise ValueError("Current Backtrader engine supports signal_lag=1 only.")
    next_day = {all_dates[i]: all_dates[i + 1] for i in range(len(all_dates) - 1)}

    rebalance_exec_dates: list[str] = []
    signal_map: dict[str, pd.DataFrame] = {}
    signal_strength_map: dict[str, dict[str, float]] = {}
    vol_map: dict[str, dict[str, float]] = {}

    for d in rb_raw:
        d = pd.Timestamp(d).normalize()
        if d not in next_day:
            continue
        exec_d = next_day[d]
        day = x[x["date"].dt.normalize() == d].copy()

        if direction == "top":
            day = day[day["signal_strength"] >= entry].copy()
            day = day.sort_values("signal_strength", ascending=False)
        else:
            day = day[day["signal_strength"] <= -entry].copy()
            day = day.sort_values("signal_strength", ascending=True)

        day = day[["code", "signal_strength", "volatility"]].drop_duplicates("code", keep="first")
        if day.empty:
            continue

        key = exec_d.date().isoformat()
        rebalance_exec_dates.append(key)
        signal_map[key] = day[["code"]].copy()
        signal_strength_map[key] = {r["code"]: float(abs(r["signal_strength"])) for _, r in day.iterrows()}
        vol_map[key] = {r["code"]: float(r["volatility"]) for _, r in day.iterrows() if pd.notna(r["volatility"])}

    return rebalance_exec_dates, signal_map, signal_strength_map, vol_map


def run_backtrader(panel: pd.DataFrame, cfg: dict, data_feed_cls, commission_cls) -> BacktestResult:
    rebalance_exec_dates, signal_map, signal_strength_map, vol_map = _build_signals(panel, cfg)

    pos_cfg = cfg["position"]
    cost_cfg = cfg["cost"]
    risk_cfg = cfg["risk"]
    rules_cfg = cfg["trading_rules"]
    engine_cfg = cfg["engine"]

    cerebro = bt.Cerebro(stdstats=False)
    cerebro.broker.setcash(float(engine_cfg["initial_cash"]))
    cerebro.broker.addcommissioninfo(
        commission_cls(
            commission=float(cost_cfg["commission"]),
            stamp_duty=float(cost_cfg["stamp_duty"]),
        )
    )
    cerebro.broker.set_slippage_perc(
        float(cost_cfg["slippage"]),
        slip_open=False,
        slip_limit=False,
        slip_match=True,
        slip_out=False,
    )

    for code, dfc in panel.groupby("code", sort=False):
        dfd = dfc[["date", "open", "high", "low", "close", "volume", "can_buy", "can_sell", "factor_score"]].copy()
        dfd = dfd.sort_values("date").set_index("date")
        feed = data_feed_cls(dataname=dfd)
        cerebro.adddata(feed, name=code)

    cerebro.addstrategy(
        GeneralFactorStrategy,
        rebalance_dates=rebalance_exec_dates,
        signal_map=signal_map,
        signal_strength_map=signal_strength_map,
        vol_map=vol_map,
        order_pct=float(pos_cfg["order_pct"]),
        max_positions=int(pos_cfg["max_positions"]),
        max_weight_per_stock=float(pos_cfg["max_weight_per_stock"]),
        weight_mode=str(pos_cfg.get("weight_mode", "equal")),
        vol_lookback=int(pos_cfg.get("vol_lookback", 20)),
        batch_mode=bool(pos_cfg["batch_mode"]),
        batch_parts=int(pos_cfg["batch_parts"]),
        commission=float(cost_cfg["commission"]),
        slippage=float(cost_cfg["slippage"]),
        use_can_buy_sell=bool(rules_cfg["use_can_buy_sell"]),
        min_hold_days=int(rules_cfg["min_hold_days"]),
        cooldown_days=int(rules_cfg["cooldown_days"]),
        allow_reverse=bool(rules_cfg["allow_reverse"]),
        stop_loss=float(risk_cfg["stop_loss"]),
        take_profit=float(risk_cfg["take_profit"]),
        trailing_stop=float(risk_cfg["trailing_stop"]),
        max_drawdown_stop=float(risk_cfg["max_drawdown_stop"]),
    )

    results = cerebro.run()
    strat = results[0]

    nav_df = pd.DataFrame(strat.nav_logs)
    if nav_df.empty:
        nav_df = pd.DataFrame(columns=["date", "portfolio_value", "strategy_nav"])
    else:
        nav_df["date"] = pd.to_datetime(nav_df["date"])
        nav_df = nav_df.sort_values("date").drop_duplicates("date", keep="last").reset_index(drop=True)
        nav_df["strategy_nav"] = nav_df["portfolio_value"] / nav_df["portfolio_value"].iloc[0]

    execution_log = pd.DataFrame(strat.exec_logs)
    orders_log = pd.DataFrame(strat.order_logs)
    positions_daily = pd.DataFrame(strat.position_logs)

    return BacktestResult(
        nav_df=nav_df,
        execution_log=execution_log,
        orders_log=orders_log,
        positions_daily=positions_daily,
    )
