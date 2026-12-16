"""Each test here reproduces a bug found in the December 2026 review.

They all failed before the matching fix. Market data is stubbed, so nothing
touches the network.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import func, select

from app.autopilot.engine import Autopilot, AutopilotConfig
from app.backtesting.engine import BacktestConfig, run_backtest
from app.execution import simulator
from app.execution.simulator import mark_to_market, pre_trade_check, submit_order
from app.indicators.engine import rsi
from app.market_data.yahoo import Quote, YahooFinanceProvider
from app.models.entities import Instrument, Order, PortfolioSnapshot, Position, Setting, Trade, Watchlist
from app.risk.engine import evaluate_trade
from app.services.judge_service import MasterTradeJudge
from app.services.news import score_text
from app.strategies.engine import evaluate_strategy
from tests.helpers import API, frame, live_quote, stub_quotes
from tests.test_autopilot import CONFIG, _analysis, _open_position, _quote, _setup
from tests.test_risk import BASE


# ── risk engine ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_saved_risk_limits_reach_the_risk_engine(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    db_session.add(Setting(key="risk", value={"max_risk_per_trade_pct": 0.1}))
    await db_session.commit()
    decision = await pre_trade_check(
        db_session, portfolio, instrument, direction="BUY", quantity=None,
        price=100.0, stop_loss=95.0, take_profit=110.0,
    )
    assert decision.checks["max_risk_per_trade_pct"] == 0.1
    assert decision.risk_amount <= 100.0 + 1e-6


def test_risk_status_reports_the_limits_that_were_saved(client) -> None:
    before = client.get(f"{API}/risk/status").json()["limits"]
    try:
        assert client.put(f"{API}/risk/limits", json={"max_open_positions": 3}).status_code == 200
        assert client.get(f"{API}/risk/status").json()["limits"]["max_open_positions"] == 3
    finally:
        client.put(f"{API}/risk/limits", json=before)


@pytest.mark.asyncio
async def test_daily_loss_limit_triggers_on_a_real_loss(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await _open_position(db_session, portfolio, instrument)
    await mark_to_market(db_session, portfolio, {instrument.id: 100.0})
    position = await db_session.scalar(select(Position))
    position.quantity = 250  # a large holding that then falls 10%: a 2.5% account loss
    await mark_to_market(db_session, portfolio, {instrument.id: 100.0})
    portfolio.day_start_equity = portfolio.equity
    await mark_to_market(db_session, portfolio, {instrument.id: 90.0})
    assert portfolio.day_pnl == pytest.approx(-2500, abs=1)
    decision = await pre_trade_check(
        db_session, portfolio, instrument, direction="BUY", quantity=1,
        price=90.0, stop_loss=85.0, take_profit=100.0,
    )
    assert not decision.approved
    assert any("Daily loss limit" in reason for reason in decision.reasons)


@pytest.mark.asyncio
async def test_yesterdays_loss_does_not_block_today(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    portfolio.day_pnl = -5000.0
    portfolio.day_start_equity = 105_000.0
    portfolio.day_start_date = "2000-01-01"
    await db_session.commit()
    decision = await pre_trade_check(
        db_session, portfolio, instrument, direction="BUY", quantity=1,
        price=100.0, stop_loss=95.0, take_profit=110.0,
    )
    assert decision.approved, decision.reasons
    assert portfolio.day_pnl == 0.0


@pytest.mark.asyncio
async def test_drawdown_is_measured_from_the_real_peak(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    db_session.add(PortfolioSnapshot(portfolio_id=portfolio.id, equity=120_000, cash=120_000, invested=0))
    await db_session.commit()
    decision = await pre_trade_check(
        db_session, portfolio, instrument, direction="BUY", quantity=1,
        price=100.0, stop_loss=95.0, take_profit=110.0,
    )
    assert not decision.approved  # 100k is 16.7% below the 120k peak
    assert any("drawdown" in reason.lower() for reason in decision.reasons)


def test_take_profit_on_the_wrong_side_is_rejected() -> None:
    long = evaluate_trade(**{**BASE, "take_profit": 80.0})
    assert not long.approved
    short = evaluate_trade(**{**BASE, "direction": "SELL", "stop_loss": 105.0, "take_profit": 120.0})
    assert not short.approved


def test_buy_must_leave_room_for_fees() -> None:
    from app.risk.engine import RiskLimits

    limits = RiskLimits(max_risk_per_trade_pct=20, max_exposure_pct=100, max_concentration_pct=100)
    decision = evaluate_trade(**{**BASE, "requested_quantity": 1000.0, "limits": limits})
    assert not decision.approved  # 1000 x $100 uses all the cash and cannot pay the fee


# ── market data safety ────────────────────────────────────────────────────────


def test_demo_prices_never_value_the_real_portfolio(client, monkeypatch) -> None:
    stub_quotes(monkeypatch, 100.0)
    ok = client.post(f"{API}/orders", json={"symbol": "MSFT", "side": "BUY", "quantity": 2, "stop_loss": 95, "take_profit": 110})
    assert ok.status_code == 200, ok.text
    equity = client.get(f"{API}/portfolio").json()["portfolio"]["equity"]
    stub_quotes(monkeypatch, 9_999.0, demo=True)
    assert client.get(f"{API}/portfolio").json()["portfolio"]["equity"] == pytest.approx(equity, abs=0.5)
    assert client.get(f"{API}/dashboard").json()["portfolio"]["equity"] == pytest.approx(equity, abs=0.5)
    stub_quotes(monkeypatch, 100.0)
    position = next(p for p in client.get(f"{API}/positions").json()["positions"] if p["symbol"] == "MSFT")
    client.post(f"{API}/positions/{position['id']}/close", json={})


@pytest.mark.asyncio
async def test_cached_quote_gets_older_when_the_provider_is_down(monkeypatch) -> None:
    provider = YahooFinanceProvider()
    old = live_quote("AAPL", 100.0)
    old.timestamp = datetime.now(timezone.utc) - timedelta(hours=3)
    old.freshness_seconds = 5
    provider._quote_cache["AAPL"] = (time.monotonic() - 100, old)

    async def down():
        raise RuntimeError("offline")

    monkeypatch.setattr(provider, "_get_client", down)
    quote = await provider.fetch_quote("AAPL")
    assert quote.freshness_seconds >= 3 * 3600 - 5
    assert Autopilot()._fresh(quote, AutopilotConfig()) is not None


@pytest.mark.asyncio
async def test_a_zero_price_is_never_a_live_quote(monkeypatch) -> None:
    provider = YahooFinanceProvider()

    class Client:
        async def get(self, *_a, **_k):
            return SimpleNamespace(
                raise_for_status=lambda: None,
                json=lambda: {"chart": {"result": [{"meta": {"regularMarketPrice": 0}}]}},
            )

    async def fake_client():
        return Client()

    monkeypatch.setattr(provider, "_get_client", fake_client)
    quote = await provider.fetch_quote("AAPL")
    assert quote.is_demo or quote.price > 0 and not quote.is_demo
    assert quote.is_demo


@pytest.mark.asyncio
async def test_demo_candles_are_retried_soon(monkeypatch) -> None:
    provider = YahooFinanceProvider()

    async def down():
        raise RuntimeError("offline")

    monkeypatch.setattr(provider, "_get_client", down)
    await provider.fetch_candles("AAPL", "1wk")
    cached_at, cached = provider._frame_cache[("AAPL", "1wk")]
    assert cached.is_demo
    assert time.monotonic() - cached_at >= 3600 - 60  # expires within a minute, not an hour


# ── Judge and autopilot ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_agents_without_an_opinion_are_not_a_disagreement(db_session) -> None:
    """Only A12 reports a direction. The other 14 were counted as HOLD votes,

    so every BUY was "agent_direction_disagreement" and the autopilot could never trade.
    """
    outputs = {f"A{i:02d}": {"summary": "data only"} for i in range(2, 12)}
    outputs["A12"] = {"signal": {"direction": "BUY", "confidence": 0.7}}
    result = await MasterTradeJudge(db_session)._identify_conflicts(outputs, {}, {"trend": "sideways"}, {})
    assert "agent_direction_disagreement" not in result["conflicts"]
    real = {**outputs, "A11": {"signal": {"direction": "SELL", "confidence": 0.7}}}
    result = await MasterTradeJudge(db_session)._identify_conflicts(real, {}, {"trend": "sideways"}, {})
    assert "agent_direction_disagreement" in result["conflicts"]


@pytest.mark.asyncio
async def test_autopilot_buys_with_real_shaped_agent_outputs(db_session, monkeypatch) -> None:
    from app.agents.supervisor import SupervisorAgent

    await _setup(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch)
    plain = SupervisorAgent.analyze

    async def with_agents(self, *args, **kwargs):
        report = await plain(self, *args, **kwargs)
        report["agent_outputs"] = {f"A{i:02d}": {"summary": "x"} for i in range(2, 12)}
        report["agent_outputs"]["A12"] = {"signal": {"direction": "BUY", "confidence": 0.7}}
        return report

    monkeypatch.setattr(SupervisorAgent, "analyze", with_agents)
    report = await Autopilot().run_cycle(db_session, CONFIG)
    assert len(report["entries"]) == 1, report["decisions"]


async def _two_instruments(session):
    portfolio, first = await _setup(session)
    second = Instrument(symbol="MSFT", name="Microsoft", asset_class="equity", provider_symbol="MSFT")
    session.add(second)
    await session.flush()
    session.add(Watchlist(user_id=portfolio.user_id, instrument_id=second.id))
    await session.commit()
    return portfolio, first, second


@pytest.mark.asyncio
async def test_one_broken_exit_does_not_stop_the_next_stop_loss(db_session, monkeypatch) -> None:
    portfolio, first, second = await _two_instruments(db_session)
    for instrument in (first, second):
        await _open_position(db_session, portfolio, instrument)
    from app.market_data.service import market_data

    async def quote(instrument):
        if instrument.symbol == "AAPL":
            raise RuntimeError("boom")
        return SimpleNamespace(is_demo=False, price=90.0, freshness_seconds=1)

    monkeypatch.setattr(market_data, "quote", quote)
    report = await Autopilot().run_cycle(db_session, CONFIG)
    assert [item["symbol"] for item in report["exits"]] == ["MSFT"]


@pytest.mark.asyncio
async def test_one_broken_entry_does_not_stop_the_next_symbol(db_session, monkeypatch) -> None:
    from app.agents.supervisor import SupervisorAgent

    await _two_instruments(db_session)
    _quote(monkeypatch, 100.0)
    _analysis(monkeypatch)
    plain = SupervisorAgent.analyze

    async def flaky(self, session, symbol, *args, **kwargs):
        if symbol == "AAPL":
            raise RuntimeError("boom")
        return await plain(self, session, symbol, *args, **kwargs)

    monkeypatch.setattr(SupervisorAgent, "analyze", flaky)
    report = await Autopilot().run_cycle(db_session, CONFIG)
    assert [item["symbol"] for item in report["entries"]] == ["MSFT"]


def test_judge_status_endpoint_works(client) -> None:
    response = client.get(f"{API}/judge/instrument/AAPL/status")
    assert response.status_code == 200, response.text
    assert response.json()["instrument"] == "AAPL"


def test_judge_analyze_unknown_symbol_is_404(client) -> None:
    response = client.post(f"{API}/judge/analyze", params={"symbol": "NOPE", "direction": "BUY", "entry_price": 1})
    assert response.status_code == 404


def test_loss_analysis_for_a_missing_trade_is_404(client) -> None:
    params = {"trade_id": 987654, "direction": "LONG", "entry_price": 1, "exit_price": 1, "pnl": -1, "strategy_slug": "x"}
    assert client.post(f"{API}/judge/loss-analysis", params=params).status_code == 404


@pytest.mark.asyncio
async def test_judge_reads_stored_news_when_none_is_given(db_session) -> None:
    _, instrument = await _setup(db_session, watch=False)
    result = await MasterTradeJudge(db_session)._analyze_news_sentiment(None, instrument, "1d")
    assert result["sentiment_label"] == "neutral"


def test_loss_class_does_not_depend_on_position_size() -> None:
    classify = MasterTradeJudge._classify_loss
    small = classify(-2.0, 100.0, 98.0, "LONG", "ema-crossover")
    large = classify(-2000.0, 100.0, 98.0, "LONG", "ema-crossover")
    assert small == large
    assert large != "unexpected_volatility"  # a 2% move is not a volatility shock


# ── orders and accounting ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_partial_sells_are_recorded_as_trades(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    await _open_position(db_session, portfolio, instrument)
    for price in (120.0, 80.0):
        await submit_order(db_session, portfolio=portfolio, instrument=instrument, side="SELL", quantity=5, market_price=price)
    trades = list(await db_session.scalars(select(Trade)))
    assert len(trades) == 2
    assert sum(t.pnl for t in trades) == pytest.approx(portfolio.realized_pnl, abs=0.02)


@pytest.mark.asyncio
async def test_resting_limit_order_fills_when_price_arrives(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    order = await submit_order(
        db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=5, order_type="LIMIT",
        limit_price=95.0, stop_loss=90.0, take_profit=110.0, market_price=100.0,
    )
    assert order.status == "OPEN"
    assert await simulator.match_open_orders(db_session, portfolio, {instrument.id: 99.0}) == []
    assert await simulator.match_open_orders(db_session, portfolio, {instrument.id: 94.0}) == [order]
    assert order.status == "FILLED" and order.fill_price <= 95.0


@pytest.mark.asyncio
async def test_resting_buy_is_risk_checked_again_before_it_fills(db_session) -> None:
    portfolio, instrument = await _setup(db_session, watch=False)
    order = await submit_order(
        db_session, portfolio=portfolio, instrument=instrument, side="BUY", quantity=5, order_type="LIMIT",
        limit_price=95.0, stop_loss=90.0, take_profit=110.0, market_price=100.0,
    )
    portfolio.halted = True
    await db_session.commit()
    await simulator.match_open_orders(db_session, portfolio, {instrument.id: 94.0})
    assert order.status == "OPEN"  # halted: nothing fills, the order waits
    portfolio.halted = False
    portfolio.day_start_date = datetime.now(timezone.utc).date().isoformat()
    portfolio.day_start_equity = 110_000.0  # down 9% today
    await mark_to_market(db_session, portfolio, {})
    await simulator.match_open_orders(db_session, portfolio, {instrument.id: 94.0})
    assert order.status == "REJECTED"
    assert await db_session.scalar(select(func.count()).select_from(Position)) == 0


def test_limit_order_can_be_cancelled(client, monkeypatch) -> None:
    stub_quotes(monkeypatch, 100.0)
    body = {"symbol": "JPM", "side": "BUY", "quantity": 1, "order_type": "LIMIT", "limit_price": 96, "stop_loss": 90, "take_profit": 120}
    order = client.post(f"{API}/orders", json=body).json()["order"]
    assert order["status"] == "OPEN"
    assert client.post(f"{API}/orders/{order['id']}/cancel").json()["order"]["status"] == "CANCELLED"
    assert client.post(f"{API}/orders/{order['id']}/cancel").status_code == 409
    assert client.post(f"{API}/orders/999999/cancel").status_code == 404


def test_limit_order_needs_a_limit_price(client) -> None:
    body = {"symbol": "AAPL", "side": "BUY", "quantity": 1, "order_type": "LIMIT", "stop_loss": 90}
    assert client.post(f"{API}/orders", json=body).status_code == 422


# ── indicators, strategies, backtests ─────────────────────────────────────────


def test_flat_market_rsi_is_neutral() -> None:
    assert rsi(pd.Series([100.0] * 60), 14).iloc[-1] == 50.0


def test_breakout_counts_volume_confirmation() -> None:
    closes = [100 + np.sin(i / 3) for i in range(80)] + [106.0]
    data = frame(closes)
    data.loc[data.index[-1], "volume"] = 9_000_000.0
    candidate = evaluate_strategy("breakout-confirmation", data)
    assert candidate is not None and candidate.direction == "BUY"
    assert candidate.conditions_met == 3


def test_bearish_ema_cross_is_confirmed_by_price_below_the_slow_ema() -> None:
    closes = [100 + i * 0.5 for i in range(70)]
    for _ in range(60):
        closes.append(closes[-1] - 1.5)
        candidate = evaluate_strategy("ema-crossover", frame(closes))
        if candidate:
            break
    assert candidate.direction == "SELL"
    assert any("below the slow EMA" in reason for reason in candidate.reasons)


def _signal_once(monkeypatch, bar: int):
    """Make the backtester see exactly one BUY, at the close of ``bar``."""
    from app.backtesting import engine

    def fake(_slug, window, _params):
        if len(window) - 1 != bar:
            return None
        return SimpleNamespace(direction="BUY", confidence=1.0, indicators={"atr": 2.0})

    monkeypatch.setattr(engine, "evaluate_strategy", fake)


def test_backtest_checks_the_stop_on_the_entry_bar(monkeypatch) -> None:
    data = frame([100.0] * 80)
    data.loc[61, "low"] = 50.0  # the bar we enter on crashes through the stop
    _signal_once(monkeypatch, 60)
    trade = run_backtest(data, BacktestConfig(warmup_bars=60))["trades"][0]
    assert trade["reason"] == "stop loss"
    assert trade["exit_time"] == trade["entry_time"]


def test_backtest_final_equity_matches_its_trades(monkeypatch) -> None:
    data = frame([100.0] * 80)
    _signal_once(monkeypatch, 70)
    result = run_backtest(data, BacktestConfig(warmup_bars=60))
    assert result["trades"][-1]["reason"] == "end of data"
    total = sum(trade["pnl"] for trade in result["trades"])
    assert result["metrics"]["final_equity"] == pytest.approx(100_000 + total, abs=0.05)


def test_backtest_does_not_skip_a_trade_it_can_afford(monkeypatch) -> None:
    data = frame([100.0] * 80)
    _signal_once(monkeypatch, 60)
    result = run_backtest(data, BacktestConfig(warmup_bars=60, risk_per_trade_pct=10, stop_atr_mult=0.5))
    assert len(result["trades"]) == 1  # sized to all cash, then dropped because of the fee


def test_intraday_backtests_are_annualised_by_their_own_bar_size(sample_candles) -> None:
    daily = run_backtest(sample_candles, BacktestConfig(strategy_slug="trend-following"))["metrics"]
    intraday = run_backtest(sample_candles, BacktestConfig(strategy_slug="trend-following", timeframe="1h"))["metrics"]
    assert daily["sharpe_ratio"] and abs(intraday["sharpe_ratio"]) > abs(daily["sharpe_ratio"])


# ── settings, seeding, API ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "body",
    [
        {"fast_mode": {"num_predict": "abc"}},
        {"deep_mode": {"num_predict": None}},
        {"risk": {"max_open_positions": "many"}},
        {"risk": {"max_risk_per_trade_pct": 5000}},
        {"paper_account": {"fee_bps": -5}},
        {"default_timeframe": "1M"},
        {"ollama_endpoint": "file:///etc/passwd"},
    ],
)
def test_bad_settings_are_refused_not_stored(client, body) -> None:
    """A stored bad value used to crash every later start of the app."""
    before = client.get(f"{API}/settings").json()
    assert client.put(f"{API}/settings", json=body).status_code == 422
    assert client.get(f"{API}/settings").json() == before


def test_paper_costs_and_model_settings_take_effect(client) -> None:
    from app.ai.ollama import ollama_client
    from app.core.config import settings

    before = client.get(f"{API}/settings").json()
    try:
        body = {"paper_account": {"initial_balance": 100000, "fee_bps": 11, "slippage_bps": 7}, "ollama_model": "other:1b"}
        assert client.put(f"{API}/settings", json=body).status_code == 200
        assert (settings.paper_fee_bps, settings.paper_slippage_bps) == (11, 7)
        assert ollama_client.model == "other:1b"
    finally:
        client.put(f"{API}/settings", json={key: before[key] for key in ("paper_account", "ollama_model")})


@pytest.mark.asyncio
async def test_removed_watchlist_symbols_stay_removed_after_restart(db_session) -> None:
    from app.database.seed import seed_database

    await seed_database(db_session)
    item = await db_session.scalar(select(Watchlist))
    removed = item.instrument_id
    await db_session.delete(item)
    await db_session.commit()
    await seed_database(db_session)
    assert removed not in set(await db_session.scalars(select(Watchlist.instrument_id)))


@pytest.mark.asyncio
async def test_times_read_from_the_database_carry_utc(db_session) -> None:
    """Without an offset the browser reads them as local time (5.5 h off in India)."""
    portfolio, _ = await _setup(db_session, watch=False)
    db_session.expire_all()
    await db_session.refresh(portfolio)
    assert portfolio.created_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize("path", ["charts/AAPL", "indicators/AAPL", "patterns/AAPL", "strategies/ema-crossover/evaluate"])
def test_unknown_timeframes_are_refused(client, path) -> None:
    assert client.get(f"{API}/{path}", params={"timeframe": "7y", "symbol": "AAPL"}).status_code in {400, 422}


@pytest.mark.parametrize("path", ["backtesting/run", "agents/analyze"])
def test_unknown_timeframes_are_refused_in_bodies(client, path) -> None:
    body = {"symbol": "AAPL", "strategy_slug": "ema-crossover", "timeframe": "7y", "deep": False}
    assert client.post(f"{API}/{path}", json=body).status_code == 422


def test_infinite_quantity_is_refused(client) -> None:
    raw = '{"symbol":"AAPL","side":"BUY","quantity":Infinity,"stop_loss":1}'
    response = client.post(f"{API}/orders", content=raw, headers={"content-type": "application/json"})
    assert response.status_code == 422


def test_negative_limits_do_not_return_everything(client) -> None:
    for path, key in (("audit", "records"), ("judge/history", "decisions"), ("judge/learning-records", "records")):
        response = client.get(f"{API}/{path}", params={"limit": -1})
        assert response.status_code == 422 or len(response.json()[key]) <= 1


@pytest.mark.parametrize("channel", ["binary", "alerts", "paper", "*"])
def test_websocket_channels_are_the_ones_the_app_publishes(client, channel) -> None:
    with client.websocket_connect(f"/ws/{channel}") as socket:
        assert socket.receive_json()["channel"] == channel


def test_static_files_cannot_escape_the_build_folder(tmp_path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.main import mount_frontend

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("INDEX")
    (dist / "robots.txt").write_text("ROBOTS")
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET")
    app = FastAPI()
    mount_frontend(app, dist)
    web = TestClient(app)
    assert web.get("/robots.txt").text == "ROBOTS"
    assert web.get("/live").text == "INDEX"
    for path in ("/%2e%2e/secret.txt", "/..%2fsecret.txt", f"/%2f{str(secret).lstrip('/')}", f"//{str(secret).lstrip('/')}"):
        assert "SECRET" not in web.get(path).text, path
    assert web.get("/api/v1/nope").status_code == 404


@pytest.mark.parametrize(
    ("text", "label"),
    [("strong growth without fraud", "bullish"), ("no growth and heavy losses", "bearish"), ("shares are flat", "neutral")],
)
def test_negated_words_do_not_cancel_the_score(text, label) -> None:
    assert score_text(text)[1] == label


@pytest.mark.asyncio
async def test_queue_depth_counts_waiting_requests(monkeypatch) -> None:
    from app.ai.ollama import OllamaClient

    client, release = OllamaClient(), asyncio.Event()

    async def slow(*_a, **_k):
        await release.wait()
        raise RuntimeError("done")

    monkeypatch.setattr(client, "_single_call", slow)
    real_chat = OllamaClient.chat
    tasks = [asyncio.create_task(real_chat(client, [{"role": "user", "content": "x"}])) for _ in range(3)]
    await asyncio.sleep(0.01)
    assert client.snapshot()["queue_depth"] == 2
    release.set()
    await asyncio.gather(*tasks, return_exceptions=True)
    assert client.snapshot()["queue_depth"] == 0
