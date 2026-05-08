from __future__ import annotations

import backtrader as bt


class FactorData(bt.feeds.PandasData):
    lines = ("can_buy", "can_sell", "factor_score")
    params = (
        ("datetime", None),
        ("open", "open"),
        ("high", "high"),
        ("low", "low"),
        ("close", "close"),
        ("volume", "volume"),
        ("openinterest", -1),
        ("can_buy", "can_buy"),
        ("can_sell", "can_sell"),
        ("factor_score", "factor_score"),
    )


class AShareCommission(bt.CommInfoBase):
    params = (
        ("commission", 0.001),
        ("stamp_duty", 0.001),
        ("stocklike", True),
        ("commtype", bt.CommInfoBase.COMM_PERC),
    )

    def _getcommission(self, size, price, pseudoexec):
        fee = abs(size) * price * self.p.commission
        if size < 0:
            fee += abs(size) * price * self.p.stamp_duty
        return fee
