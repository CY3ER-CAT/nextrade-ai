from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import pandas as pd

from app.analytics.metrics import summarize_trades
from app.core.logging import get_logger
from app.indicators.engine import atr
from app.strategies.engine import evaluate_strategy

logger = get_logger(__name__)

# Bars in a trading year of US market hours, used to annualise per-bar returns.
BARS_PER_YEAR = {
    "1m": 252 * 390,
    "5m": 252 * 78,
    "15m": 252 * 26,
    "30m": 252 * 13,
    "1h": 252 * 7,
    "4h": 252 * 2,
    "1d": 252,
    "1wk": 52,
}


@dataclass(slots=True)
class BacktestConfig:
    strategy_slug: str = "ema-crossover"
    parameters: dict[str, Any] = field(default_factory=dict)
    initial_capital: float = 100000.0
    fees_bps: float = 5.0
    slippage_bps: float = 2.0
    risk_per_trade_pct: float = 1.0
    stop_atr_mult: float = 1.5
    risk_reward: float = 2.0
    warmup_bars: int = 60
    max_holding_bars: int = 60
    min_confidence: float = 0.5
    timeframe: str = "1d"


def _slipped(price: float, side: str, slippage_bps: float) -> float:
    return price * (1 + slippage_bps / 10000) if side == "BUY" else price * (1 - slippage_bps / 10000)


def _fee(notional: float, fees_bps: float) -> float:
    return notional * fees_bps / 10000


def run_backtest(df: pd.DataFrame, config: BacktestConfig) -> dict[str, Any]:
    """Long-only event-driven backtest with next-bar execution.

    Decision at bar close, fill at the next bar open. Stops and targets are
    evaluated intrabar using the bar's high/low. No future data is used.
    """
    if df is None or len(df) < config.warmup_bars + 5:
        return {
            "ok": False,
            "error": "Insufficient candles for the requested warmup period.",
            "metrics": {},
            "trades": [],
        }
    data = df.reset_index(drop=True).copy()
    data["timestamp"] = pd.to_datetime(data["timestamp"], utc=True)

    cash = float(config.initial_capital)
    position: dict[str, Any] | None = None
    trades: list[dict[str, Any]] = []
    equity_curve: list[float] = []
    pending_entry: dict[str, Any] | None = None

    def close_trade(exit_price: float, timestamp: Any, reason: str) -> None:
        nonlocal cash, position
        if position is None:
            return
        notional = position["quantity"] * exit_price
        fees = _fee(notional, config.fees_bps)
        pnl = (exit_price - position["entry_price"]) * position["quantity"] - fees - position["entry_fees"]
        cash += position["quantity"] * exit_price - fees
        trades.append(
            {
                "entry_time": position["entry_time"],
                "exit_time": timestamp,
                "entry_price": round(position["entry_price"], 4),
                "exit_price": round(exit_price, 4),
                "quantity": round(position["quantity"], 6),
                "pnl": round(pnl, 2),
                "fees": round(fees + position["entry_fees"], 4),
                "reason": reason,
                "bars_held": position["bars_held"],
            }
        )
        position = None

    for index in range(config.warmup_bars, len(data)):
        row = data.iloc[index]
        timestamp = row["timestamp"]
        open_price = float(row["open"])
        high = float(row["high"])
        low = float(row["low"])
        close = float(row["close"])

        entered = pending_entry is not None
        if pending_entry is not None and position is None:
            entry_price = _slipped(open_price, "BUY", config.slippage_bps)
            quantity = pending_entry["quantity"]
            # The open may be above the close the size was based on, and fees come
            # on top: buy what the cash covers instead of dropping the trade.
            affordable = cash / (entry_price * (1 + config.fees_bps / 10000))
            quantity = min(quantity, math.floor(affordable * 10000) / 10000)
            notional = quantity * entry_price
            fees = _fee(notional, config.fees_bps)
            if quantity > 0:
                cash -= notional + fees
                position = {
                    "entry_price": entry_price,
                    "quantity": quantity,
                    "entry_time": timestamp,
                    "entry_fees": fees,
                    "stop": pending_entry["stop"],
                    "target": pending_entry["target"],
                    "bars_held": 0,
                }
            pending_entry = None

        # The entry bar counts too: its low can hit the stop right after the open.
        if position is not None:
            if not entered:
                position["bars_held"] += 1
            stop = position["stop"]
            target = position["target"]
            exit_price = None
            reason = ""
            if low <= stop:
                exit_price = min(open_price, stop)
                reason = "stop loss"
            elif high >= target:
                exit_price = max(open_price, target)
                reason = "take profit"
            elif position["bars_held"] >= config.max_holding_bars:
                exit_price = close
                reason = "max holding period"
            if exit_price is not None:
                close_trade(_slipped(exit_price, "SELL", config.slippage_bps), timestamp, reason)

        if position is not None:
            equity_curve.append(cash + position["quantity"] * close)
        else:
            equity_curve.append(cash)

        if index >= len(data) - 1 or position is not None or pending_entry is not None:
            continue

        window = data.iloc[: index + 1]
        candidate = evaluate_strategy(config.strategy_slug, window, config.parameters)
        if candidate is None or candidate.direction != "BUY" or candidate.confidence < config.min_confidence:
            continue
        atr_value = candidate.indicators.get("atr") or float(atr(window, 14).iloc[-1] or 0)
        if not atr_value or atr_value <= 0:
            continue
        stop = close - atr_value * config.stop_atr_mult
        target = close + atr_value * config.stop_atr_mult * config.risk_reward
        risk_budget = (cash + (position["quantity"] * close if position else 0)) * config.risk_per_trade_pct / 100
        per_share_risk = close - stop
        if per_share_risk <= 0:
            continue
        quantity = math.floor(min(risk_budget / per_share_risk, cash / close) * 10000) / 10000
        if quantity <= 0:
            continue
        pending_entry = {"quantity": quantity, "stop": stop, "target": target}

    if position is not None:
        last_close = _slipped(float(data["close"].iloc[-1]), "SELL", config.slippage_bps)
        close_trade(last_close, data["timestamp"].iloc[-1], "end of data")
        equity_curve[-1] = cash

    if not equity_curve:
        equity_curve = [config.initial_capital]
    metrics = summarize_trades(
        trades, equity_curve, config.initial_capital, BARS_PER_YEAR.get(config.timeframe, 252)
    )
    return {
        "ok": True,
        "strategy": config.strategy_slug,
        "metrics": metrics,
        "trades": trades,
        "candles": int(len(data)),
        "first_timestamp": data["timestamp"].iloc[0].isoformat(),
        "last_timestamp": data["timestamp"].iloc[-1].isoformat(),
    }
