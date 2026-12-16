"""Risk limits, order accounting and the HTTP API under many different conditions."""
from __future__ import annotations

import json
import math
import random
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.analytics.scorecard import readiness
from app.autopilot.engine import Autopilot, AutopilotConfig
from app.binary.engine import BinaryConfig
from app.core.config import settings
from app.execution.simulator import cancel_order, mark_to_market, match_open_orders, submit_order
from app.market_data.yahoo import TIMEFRAME_MAP, YahooFinanceProvider
from app.models.entities import Execution, Order, Position, Trade
from app.risk.engine import RiskLimits, evaluate_trade
from app.services.judge_service import LOSS_CLASSIFICATIONS, MasterTradeJudge
from app.signals.validator import validate_signal
from app.strategies.engine import STRATEGIES
from tests.helpers import API, MARKETS, live_quote, stub_quotes
from tests.test_autopilot import _setup
from tests.test_risk import BASE

COST = 1 + (settings.paper_fee_bps + settings.paper_slippage_bps) / 10_000


# ── risk engine ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("price", [0.5, 1.08, 100.0, 90_000.0])
@pytest.mark.parametrize("stop_pct", [0.1, 0.5, 2, 10])
@pytest.mark.parametrize("cash_share", [1.0, 0.45, 0.02])
@pytest.mark.parametrize("risk_pct", [0.25, 1.0, 5.0])
def test_automatic_size_respects_every_limit(price, stop_pct, cash_share, risk_pct) -> None:
    equity = 100_000.0
    invested = equity * (1 - cash_share)
    limits = RiskLimits(max_risk_per_trade_pct=risk_pct)
    stop = price * (1 - stop_pct / 100)
    decision = evaluate_trade(
        **{
            **BASE, "price": price, "stop_loss": stop, "take_profit": price * (1 + stop_pct / 50),
            "cash": equity * cash_share, "current_exposure_value": invested, "limits": limits,
        }
    )
    quantity = decision.suggested_quantity
    json.dumps(decision.as_dict(), allow_nan=False)
    if not decision.approved:
        assert decision.reasons
        return
    assert quantity > 0
    assert quantity * price * COST <= equity * cash_share + 0.02
    assert quantity * (price - stop) <= equity * risk_pct / 100 * (1 + 1e-9)
    assert quantity * price <= equity * limits.max_concentration_pct / 100 + 0.01
    assert invested + quantity * price <= equity * limits.max_exposure_pct / 100 + 0.01


@pytest.mark.parametrize("value", [None, math.nan, math.inf, -math.inf, 0.0, -1.0])
def test_unusable_prices_are_never_approved(value) -> None:
    assert not evaluate_trade(**{**BASE, "price": value if value is not None else 0}).approved


@pytest.mark.parametrize("stop", [None, 0.0, -5.0, 100.0, 100.01, 500.0])
def test_unusable_stops_are_never_approved(stop) -> None:
    assert not evaluate_trade(**{**BASE, "stop_loss": stop}).approved


@pytest.mark.parametrize(
    "change",
    [
        {"halted": True}, {"cash": 0.0}, {"equity": 0.0}, {"equity": -1.0}, {"open_positions": 5},
        {"daily_pnl": -2000.0}, {"daily_pnl": -50_000.0}, {"peak_equity": 111_200.0},
        {"current_exposure_value": 60_000.0}, {"symbol_exposure_value": 25_000.0},
        {"take_profit": 100.0}, {"take_profit": 104.0}, {"requested_quantity": 251.0},
    ],
    ids=lambda change: ",".join(change),
)
def test_each_hard_limit_blocks_on_its_own(change) -> None:
    assert evaluate_trade(**BASE).approved  # the baseline is fine, so the change is the cause
    assert not evaluate_trade(**{**BASE, **change}).approved


@pytest.mark.parametrize("bad", ["x", None, True, -1, 0, math.nan, math.inf, [], {}])
def test_corrupt_saved_limits_keep_the_default(bad) -> None:
    limits = RiskLimits.from_settings({key: bad for key in settings.risk})
    assert limits == RiskLimits.from_settings()


# ── signal validation ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("direction", ["BUY", "SELL"])
@pytest.mark.parametrize("trend", ["bullish", "bearish", "sideways"])
@pytest.mark.parametrize("bias", ["bullish", "bearish", "neutral"])
@pytest.mark.parametrize("sentiment", ["bullish", "bearish"])
def test_validator_is_symmetric_and_bounded(direction, trend, bias, sentiment) -> None:
    flip = {"bullish": "bearish", "bearish": "bullish", "sideways": "sideways", "neutral": "neutral"}

    def check(side, t, b, s, hist):
        return validate_signal(
            direction=side, confidence=0.7, indicators={"macd_histogram": hist, "relative_volume": 1.3},
            trend={"direction": t}, patterns={"bias": b}, sentiment={"label": s},
        )

    outcome = check(direction, trend, bias, sentiment, 1.0)
    mirror = check("SELL" if direction == "BUY" else "BUY", flip[trend], flip[bias], flip[sentiment], -1.0)
    assert 0 <= outcome.score <= 1
    assert (outcome.status, outcome.score) == (mirror.status, mirror.score)
    if outcome.status == "approved":
        assert len(outcome.conflicts) <= 1


# ── order accounting ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("seed", range(40))
async def test_random_trading_keeps_the_books_balanced(db_session, seed) -> None:
    """Whatever is bought and sold, cash, holdings and P&L must agree."""
    rng = random.Random(seed)
    portfolio, instrument = await _setup(db_session, watch=False)
    price, held = 100.0, 0.0
    for _ in range(14):
        price = round(price * rng.uniform(0.93, 1.08), 4)
        if held and rng.random() < 0.5:
            quantity = held if rng.random() < 0.4 else round(held * rng.uniform(0.1, 0.9), 4)
            order = await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="SELL", quantity=quantity, market_price=price)
        else:
            quantity = round(rng.uniform(0.5, 40), 4)
            order = await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=quantity, market_price=price)
        assert order.status == "FILLED"
        held = round(held + (quantity if order.side == "BUY" else -quantity), 6)
    await mark_to_market(db_session, portfolio, {instrument.id: price})

    positions = [p for p in await db_session.scalars(select(Position)) if p.status == "OPEN"]
    orders = list(await db_session.scalars(select(Order)))
    trades = list(await db_session.scalars(select(Trade)))
    executions = list(await db_session.scalars(select(Execution)))
    assert len(positions) == (1 if held else 0)
    assert sum(p.quantity for p in positions) == pytest.approx(held, abs=1e-4)
    cash_flow = sum((1 if o.side == "SELL" else -1) * o.quantity * o.fill_price - o.fees for o in orders)
    assert portfolio.cash == pytest.approx(100_000 + cash_flow, abs=0.2)
    assert portfolio.equity == pytest.approx(portfolio.cash + held * price, abs=0.02)
    assert sum(t.pnl for t in trades) == pytest.approx(portfolio.realized_pnl, abs=0.1)
    # Equity = start + realised + unrealised - buy fees of what is still held.
    open_fees = sum(p.quantity * p.avg_entry for p in positions) * settings.paper_fee_bps / 10_000
    assert portfolio.equity == pytest.approx(100_000 + portfolio.realized_pnl + portfolio.unrealized_pnl - open_fees, abs=0.2)
    assert len(executions) == len(orders)
    assert len(trades) == sum(o.side == "SELL" for o in orders)
    assert portfolio.day_pnl == pytest.approx(portfolio.equity - 100_000, abs=0.01)
    assert portfolio.peak_equity >= portfolio.equity


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("side", "limit", "market", "status"),
    [
        ("BUY", 100, 100, "FILLED"), ("BUY", 101, 100, "FILLED"), ("BUY", 99, 100, "OPEN"),
        ("SELL", 100, 100, "FILLED"), ("SELL", 99, 100, "FILLED"), ("SELL", 101, 100, "OPEN"),
    ],
)
async def test_limit_orders_never_fill_worse_than_the_limit(db_session, side, limit, market, status) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=5, market_price=100)
    order = await submit_order(
        db_session, portfolio=portfolio, instrument=instrument, side=side, quantity=1,
        order_type="LIMIT", limit_price=limit, market_price=market,
    )
    assert order.status == status
    if status == "FILLED":
        assert order.fill_price <= limit if side == "BUY" else order.fill_price >= limit


@pytest.mark.asyncio
@pytest.mark.parametrize("quantity", [0, -1, math.nan, math.inf])
async def test_impossible_quantities_are_refused(db_session, quantity) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    with pytest.raises(ValueError):
        await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=quantity, market_price=100)


@pytest.mark.asyncio
async def test_selling_more_than_held_is_rejected_without_side_effects(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=5, market_price=100)
    cash = portfolio.cash
    order = await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="SELL", quantity=6, market_price=100)
    assert order.status == "REJECTED" and portfolio.cash == cash


@pytest.mark.asyncio
async def test_cancelled_orders_never_fill(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    order = await submit_order(
        db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=1, order_type="LIMIT",
        limit_price=90, stop_loss=80, take_profit=120, market_price=100,
    )
    await cancel_order(db_session, order)
    assert await match_open_orders(db_session, portfolio, {instrument.id: 85.0}) == []
    with pytest.raises(ValueError):
        await cancel_order(db_session, order)


@pytest.mark.asyncio
async def test_a_trade_made_elsewhere_is_not_overwritten(tmp_path) -> None:
    """The autopilot holds its portfolio object for many seconds while it analyses."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.database.base import Base
    from app.models.entities import Instrument, Portfolio

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'shared.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as autopilot, maker() as user:
        slow_portfolio, slow_instrument = await _setup(autopilot, watch=False)
        portfolio = await user.get(Portfolio, slow_portfolio.id)
        instrument = await user.get(Instrument, slow_instrument.id)
        await submit_order(user, portfolio=portfolio, instrument=instrument, side="BUY", quantity=10, market_price=100)
        await submit_order(autopilot, portfolio=slow_portfolio, instrument=slow_instrument, side="BUY", quantity=10, market_price=100)
        position = await autopilot.scalar(select(Position))
        assert position.quantity == 20
        assert slow_portfolio.cash == pytest.approx(100_000 - 2 * 1000 * COST, abs=0.05)
    await engine.dispose()


# ── loss classes, readiness, stored configuration ─────────────────────────────


@pytest.mark.parametrize("slug", [*STRATEGIES, "", "news-fade", "support-bounce", "manual"])
@pytest.mark.parametrize("exit_price", [99.9, 99.6, 98, 85, 100, 120])
def test_losses_always_get_a_declared_class(slug, exit_price) -> None:
    label = MasterTradeJudge._classify_loss(exit_price - 100.0, 100.0, exit_price, "LONG", slug)
    assert label in LOSS_CLASSIFICATIONS
    assert (label == "other") == (exit_price >= 100)


@pytest.mark.parametrize(
    ("trades", "days", "win", "loss", "drawdown", "ready"),
    [
        (30, 14, 20, -10, 5, True), (29, 14, 20, -10, 5, False), (30, 13, 20, -10, 5, False),
        (30, 14, 10, -20, 5, False), (30, 14, 11, -10, 5, False), (30, 14, 20, -10, 10.01, False), (0, 0, 0, 0, 0, False),
    ],
)
def test_real_money_gate_needs_every_check(trades, days, win, loss, drawdown, ready) -> None:
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    rows = [
        {"pnl": win if i % 2 else loss, "opened_at": start, "closed_at": start + timedelta(days=days)} for i in range(trades)
    ]
    result = readiness(rows, drawdown)
    json.dumps(result, allow_nan=False)
    assert result["ready"] is ready


@pytest.mark.parametrize("config", [AutopilotConfig, BinaryConfig])
@pytest.mark.parametrize("junk", [None, {}, {"enabled": None}, {"interval_minutes": [], "payout_pct": "x"}, {"symbols": "AAPL", "timeframes": 5}])
def test_corrupt_engine_settings_fall_back_to_defaults(config, junk) -> None:
    try:
        assert config.from_dict(junk) == config()
    except TypeError as exc:  # pragma: no cover - documents the failure
        pytest.fail(f"stored junk crashed the engine: {exc}")


@pytest.mark.parametrize(
    ("price", "age", "demo", "ok"),
    [(100, 0, False, True), (100, 1800, False, True), (100, 1801, False, False), (100, 0, True, False), (0, 0, False, False)],
)
def test_autopilot_only_trades_fresh_live_quotes(price, age, demo, ok) -> None:
    quote = live_quote("AAPL", price, demo=demo)
    quote.freshness_seconds = age
    assert (Autopilot()._fresh(quote, AutopilotConfig()) is None) is ok


@pytest.mark.asyncio
@pytest.mark.parametrize("timeframe", TIMEFRAME_MAP)
@pytest.mark.parametrize("symbol", ["AAPL", "BTC-USD", "EURUSD=X", "^GSPC"])
async def test_fallback_candles_are_valid_and_labelled(symbol, timeframe) -> None:
    result = await YahooFinanceProvider().fetch_candles(symbol, timeframe, limit=120)
    data = result.dataframe
    assert result.is_demo and result.source == "DEMO DATA" and len(data) == 120
    assert (data["high"] >= data[["open", "close"]].max(axis=1)).all()
    assert (data["low"] <= data[["open", "close"]].min(axis=1)).all()
    assert data["timestamp"].is_monotonic_increasing


# ── HTTP API ──────────────────────────────────────────────────────────────────

PAGES = [
    "health", "dashboard", "markets", "markets?sort=price", "markets?sort=change_pct", "markets?sort=volume",
    "markets?asset_class=crypto", "markets?search=apple", "instruments", "instruments/AAPL", "instruments/aapl",
    "instruments/BTC-USD/quote", "charts/AAPL", "charts/^GSPC?timeframe=1h", "charts/EURUSD=X?timeframe=5m",
    "indicators/AAPL", "indicators/AAPL?timeframe=4h", "patterns/AAPL", "watchlists", "news", "news?symbol=AAPL",
    "sentiment", "sentiment?symbol=AAPL", "agents", "agents/A01", "agents/tasks", "signals", "signals?status=approved",
    "signals?symbol=AAPL", "strategies", "strategies/ema-crossover", "strategies/ema-crossover/evaluate?symbol=AAPL",
    "portfolio", "portfolio/history", "portfolio/orders", "positions", "orders", "orders?status=filled", "trades",
    "risk/status", "analytics/performance", "backtesting/runs", "judge/history", "judge/failure-patterns",
    "judge/learning-records", "judge/instrument/AAPL/status", "ai/inference-logs", "alerts", "autopilot", "binary",
    "binary/signals", "binary/stats", "binary/quotex", "settings", "audit", "monitoring/logs", "monitoring/alerts",
]


@pytest.mark.parametrize("path", PAGES)
def test_every_read_endpoint_answers_with_valid_json(client, path) -> None:
    response = client.get(f"{API}/{path}")
    assert response.status_code == 200, response.text[:300]
    json.dumps(response.json(), allow_nan=False)


@pytest.mark.parametrize(
    "path",
    [
        "instruments/NOPE", "instruments/NOPE/quote", "charts/NOPE", "indicators/NOPE", "patterns/NOPE", "news?symbol=NOPE",
        "sentiment?symbol=NOPE", "agents/A99", "signals/999999", "signals?symbol=NOPE", "strategies/nope",
        "strategies/nope/evaluate?symbol=AAPL", "strategies/ema-crossover/evaluate?symbol=NOPE", "backtesting/runs/999999",
        "judge/history?symbol=NOPE", "judge/strategy-health/nope", "judge/instrument/NOPE/status",
    ],
)
def test_unknown_things_are_404_not_a_crash(client, path) -> None:
    assert client.get(f"{API}/{path}").status_code == 404


@pytest.mark.parametrize("limit", [-5, 0, 1, 10**9])
@pytest.mark.parametrize("path", ["audit", "orders", "trades", "signals", "news", "portfolio/history", "backtesting/runs", "binary/signals"])
def test_list_limits_are_always_safe(client, path, limit) -> None:
    assert client.get(f"{API}/{path}", params={"limit": limit}).status_code in {200, 422}


ORDER = {"symbol": "AAPL", "side": "BUY", "quantity": 1, "stop_loss": 95, "take_profit": 110}


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({"quantity": 0}, 422), ({"quantity": -1}, 422), ({"quantity": "x"}, 422), ({"side": "HOLD"}, 422),
        ({"order_type": "STOP"}, 422), ({"stop_loss": -1}, 422), ({"take_profit": 0}, 422), ({"symbol": ""}, 422),
        ({"strategy": "x" * 121}, 422), ({"symbol": "NOPE"}, 404), ({"confirm_simulation": False}, 400),
        ({"stop_loss": None}, 409), ({"stop_loss": 105}, 409), ({"take_profit": 99}, 409), ({"quantity": 1_000_000}, 409),
        ({"side": "SELL"}, 409),
    ],
    ids=str,
)
def test_bad_orders_are_refused_and_change_nothing(client, monkeypatch, change, status) -> None:
    stub_quotes(monkeypatch, 100.0)
    before = client.get(f"{API}/portfolio").json()["portfolio"]["cash"]
    response = client.post(f"{API}/orders", json={**ORDER, **change})
    assert response.status_code == status, response.text
    assert client.get(f"{API}/portfolio").json()["portfolio"]["cash"] == before


def test_order_lifecycle_over_http(client, monkeypatch) -> None:
    stub_quotes(monkeypatch, 100.0)
    order = client.post(f"{API}/orders", json={**ORDER, "symbol": "XOM", "quantity": 4}).json()["order"]
    assert order["status"] == "FILLED"
    held = next(p for p in client.get(f"{API}/positions").json()["positions"] if p["symbol"] == "XOM")
    assert held["quantity"] == 4
    client.post(f"{API}/paper-trading/halt", json={"halted": True, "reason": "test"})
    try:
        assert client.post(f"{API}/orders", json=ORDER).status_code == 409
        # You can still get out while halted.
        assert client.post(f"{API}/positions/{held['id']}/close", json={}).status_code == 200
    finally:
        client.post(f"{API}/paper-trading/halt", json={"halted": False})
    assert client.post(f"{API}/positions/{held['id']}/close", json={}).status_code == 404
    trade = next(t for t in client.get(f"{API}/trades").json()["trades"] if t["symbol"] == "XOM")
    assert trade["quantity"] == 4 and trade["closed_at"].endswith("+00:00")


def test_resting_order_fills_through_the_portfolio_refresh(client, monkeypatch) -> None:
    stub_quotes(monkeypatch, 100.0)
    body = {"symbol": "DIA", "side": "BUY", "quantity": 2, "order_type": "LIMIT", "limit_price": 98, "stop_loss": 90, "take_profit": 120}
    order = client.post(f"{API}/orders", json=body).json()["order"]
    assert order["status"] == "OPEN"
    stub_quotes(monkeypatch, 97.0)
    client.get(f"{API}/portfolio")
    row = next(o for o in client.get(f"{API}/orders").json()["orders"] if o["id"] == order["id"])
    assert row["status"] == "FILLED" and row["fill_price"] <= 98
    held = next(p for p in client.get(f"{API}/positions").json()["positions"] if p["symbol"] == "DIA")
    client.post(f"{API}/positions/{held['id']}/close", json={})


@pytest.mark.parametrize("slug", STRATEGIES)
def test_every_strategy_backtests_over_http(client, monkeypatch, slug) -> None:
    from app.market_data.service import market_data
    from app.market_data.yahoo import MarketFrame

    async def candles(symbol, timeframe="1d", limit=300):
        return MarketFrame(symbol, timeframe, MARKETS["random_walk"], "test", False, {})

    monkeypatch.setattr(market_data.provider, "fetch_candles", candles)
    response = client.post(f"{API}/backtesting/run", json={"strategy_slug": slug, "symbol": "AAPL"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "COMPLETED" and body["is_demo"] is False
    detail = client.get(f"{API}/backtesting/runs/{body['run_id']}").json()
    assert len(detail["trades"]) == len(body["trades"])


@pytest.mark.parametrize(
    "body",
    [
        {"initial_capital": 0}, {"fees_bps": -1}, {"slippage_bps": 201}, {"risk_per_trade_pct": 0}, {"risk_per_trade_pct": 11},
        {"stop_atr_mult": 0}, {"risk_reward": 0}, {"max_holding_bars": 0}, {"min_confidence": 2}, {"timeframe": "2h"},
    ],
    ids=str,
)
def test_bad_backtest_settings_are_refused(client, body) -> None:
    base = {"strategy_slug": "ema-crossover", "symbol": "AAPL"}
    assert client.post(f"{API}/backtesting/run", json={**base, **body}).status_code == 422


@pytest.mark.parametrize("field", list(settings.risk))
@pytest.mark.parametrize("value", [0, -1, 1e9, "x"])
def test_bad_risk_limits_are_refused(client, field, value) -> None:
    before = client.get(f"{API}/risk/status").json()["limits"]
    assert client.put(f"{API}/risk/limits", json={field: value}).status_code == 422
    assert client.get(f"{API}/risk/status").json()["limits"] == before


def test_full_analysis_runs_offline_without_agent_errors(client) -> None:
    response = client.post(f"{API}/agents/analyze", json={"symbol": "AAPL", "deep": False})
    assert response.status_code == 200
    body = response.json()
    json.dumps(body, allow_nan=False)
    assert not [name for name, output in body["agent_outputs"].items() if output.get("error")]
    assert body["is_demo"] is True and body["explanation"]


@pytest.mark.parametrize("message", ["analyze AAPL", "how is my portfolio?", "run a backtest", "hello", "signal for NVDA on 1h"])
def test_assistant_answers_without_a_model(client, message) -> None:
    response = client.post(f"{API}/agents/ask", json={"message": message})
    assert response.status_code == 200 and response.json()["answer"]


def test_secrets_are_masked_and_never_audited(client) -> None:
    secret = "sk-test-do-not-leak"
    assert client.put(f"{API}/settings", json={"provider_api_keys": {"yahoo": secret}}).status_code == 200
    client.put(f"{API}/alerts", json={"telegram_token": secret})
    for path in ("settings", "alerts", "audit", "monitoring/logs"):
        assert secret not in client.get(f"{API}/{path}").text, path
    client.put(f"{API}/alerts", json={"telegram_token": ""})


def _breakout_market():
    """A steady uptrend with normal pullbacks (RSI not overbought) that breaks out on volume."""
    from tests.helpers import frame

    steps = [0.9, -0.5, 0.7, -0.6, 0.8, -0.4] * 43
    closes = [100.0]
    for step in steps:
        closes.append(closes[-1] + step)
    closes.append(closes[-1] + 2.5)
    data = frame(closes)
    data.loc[data.index[-1], "volume"] = 4_000_000.0
    return data


@pytest.mark.asyncio
async def test_judge_waits_on_an_overbought_spike(db_session, monkeypatch) -> None:
    _, instrument = await _setup(db_session, watch=False)
    outputs = {"A12": {"signal": {"direction": "BUY", "confidence": 0.8}}}
    result = await MasterTradeJudge(db_session)._identify_conflicts(outputs, {"rsi": 95}, {}, {})
    assert result["conflicts"] == ["rsi_overbought_for_long"]


@pytest.mark.asyncio
@pytest.mark.parametrize("use_ai_judge", [False, True])
async def test_autopilot_buys_through_the_whole_real_pipeline(db_session, monkeypatch, use_ai_judge) -> None:
    """Real agents, validator, Judge, risk engine and simulator; only the candles are stubbed."""
    from app.database.seed import seed_database
    from app.market_data.service import market_data
    from app.market_data.yahoo import MarketFrame

    data = _breakout_market()
    price = float(data["close"].iloc[-1])

    async def candles(symbol, timeframe="1d", limit=300):
        return MarketFrame(symbol, timeframe, data.tail(limit).reset_index(drop=True), "test", False, {})

    async def no_news(*_args, **_kwargs):
        return []

    monkeypatch.setattr(market_data.provider, "fetch_candles", candles)
    monkeypatch.setattr(market_data.provider, "search_news", no_news)
    stub_quotes(monkeypatch, price)
    await seed_database(db_session)
    report = await Autopilot().run_cycle(db_session, AutopilotConfig(enabled=True, use_ai_judge=use_ai_judge))
    assert report["errors"] == []
    assert report["entries"], [item.get("reason") or item["why"] for item in report["decisions"]]
    assert all(entry["status"] == "FILLED" and entry["stop_loss"] < price < entry["take_profit"] for entry in report["entries"])
    positions = [p for p in await db_session.scalars(select(Position)) if p.status == "OPEN"]
    invested = sum(p.market_value for p in positions)
    assert len(positions) <= 5 and invested <= 60_000 * 1.001
