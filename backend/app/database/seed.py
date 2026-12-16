from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.entities import (
    AgentDefinition,
    Instrument,
    MarketProvider,
    Portfolio,
    Setting,
    Strategy,
    StrategyVersion,
    User,
    Watchlist,
)


INSTRUMENTS = [
    # symbol, name, asset_class, exchange, sector, provider_symbol
    ("SPY", "SPDR S&P 500 ETF Trust", "ETF", "NYSE Arca", "Broad Market", "SPY"),
    ("QQQ", "Invesco QQQ Trust", "ETF", "NASDAQ", "Technology", "QQQ"),
    ("DIA", "SPDR Dow Jones Industrial Average ETF", "ETF", "NYSE Arca", "Broad Market", "DIA"),
    ("AAPL", "Apple Inc.", "STOCK", "NASDAQ", "Technology", "AAPL"),
    ("MSFT", "Microsoft Corporation", "STOCK", "NASDAQ", "Technology", "MSFT"),
    ("NVDA", "NVIDIA Corporation", "STOCK", "NASDAQ", "Semiconductors", "NVDA"),
    ("TSLA", "Tesla, Inc.", "STOCK", "NASDAQ", "Automotive", "TSLA"),
    ("AMZN", "Amazon.com, Inc.", "STOCK", "NASDAQ", "Consumer Discretionary", "AMZN"),
    ("META", "Meta Platforms, Inc.", "STOCK", "NASDAQ", "Communication Services", "META"),
    ("GOOGL", "Alphabet Inc.", "STOCK", "NASDAQ", "Communication Services", "GOOGL"),
    ("JPM", "JPMorgan Chase & Co.", "STOCK", "NYSE", "Financials", "JPM"),
    ("XOM", "Exxon Mobil Corporation", "STOCK", "NYSE", "Energy", "XOM"),
    ("BTC-USD", "Bitcoin", "CRYPTO", "Crypto", "Digital Assets", "BTC-USD"),
    ("ETH-USD", "Ethereum", "CRYPTO", "Crypto", "Digital Assets", "ETH-USD"),
    ("EURUSD=X", "EUR/USD", "FOREX", "FX", "Currency", "EURUSD=X"),
    ("^GSPC", "S&P 500 Index", "INDEX", "INDEX", "Broad Market", "^GSPC"),
    ("^IXIC", "NASDAQ Composite", "INDEX", "INDEX", "Technology", "^IXIC"),
    ("^DJI", "Dow Jones Industrial Average", "INDEX", "INDEX", "Broad Market", "^DJI"),
]


AGENTS = [
    ("A01", "Central Supervisor", "Orchestration", "Interprets requests, routes work, coordinates agents, validates outputs, resolves conflicts, and produces the final explanation.", "DEEP"),
    ("A02", "Market Intelligence", "Market monitoring", "Monitors configured markets, tracks instruments, identifies unusual price movement, and summarizes market activity.", "FAST"),
    ("A03", "Technical Indicators", "Technical analysis", "Calculates RSI, MACD, EMA, SMA, VWAP, Bollinger Bands, ATR, ADX, Stochastic, and Fibonacci levels.", "FAST"),
    ("A04", "Price Action", "Price structure", "Finds support and resistance, breakouts, pullbacks, reversals, market structure, and supply/demand zones.", "FAST"),
    ("A05", "Candlestick Patterns", "Pattern recognition", "Detects doji, hammer, shooting star, engulfing, morning/evening star, and three soldiers/crows formations.", "FAST"),
    ("A06", "Chart Patterns", "Pattern recognition", "Detects head and shoulders, double tops/bottoms, triangles, flags, pennants, wedges, and channels.", "FAST"),
    ("A07", "Volume Analysis", "Volume analysis", "Measures volume spikes, relative volume, divergence, accumulation, distribution, and confirmation.", "FAST"),
    ("A08", "Trend Analysis", "Trend analysis", "Classifies bullish, bearish, and sideways regimes, trend strength, and multi-timeframe alignment.", "FAST"),
    ("A09", "News Analysis", "News intelligence", "Collects financial headlines, company announcements, earnings, and economic events with source validation.", "FAST"),
    ("A10", "Market Sentiment", "Sentiment analysis", "Scores positive, negative, and neutral sentiment and detects conflicting narratives.", "FAST"),
    ("A11", "Strategy Research", "Strategy research", "Discovers, compares, and explains strategy suitability and entry/exit hypotheses.", "DEEP"),
    ("A12", "Signal Validation", "Signal validation", "Checks cross-agent confirmation, conflicts, indicator agreement, trend, volume, and signal quality.", "FAST"),
    ("A13", "Risk Management", "Independent risk engine", "Performs deterministic position sizing, stop validation, exposure, drawdown, and trade rejection.", "FAST"),
    ("A14", "Portfolio Management", "Portfolio management", "Tracks positions, balance, exposure, P&L, diversification, and portfolio reporting.", "FAST"),
    ("A15", "Execution Simulator", "Paper execution", "Simulates orders, fills, fees, slippage, order tracking, and execution history.", "FAST"),
    ("A16", "Exit Strategy", "Exit planning", "Defines stop-loss, take-profit, trailing stops, and thesis invalidation conditions.", "FAST"),
    ("A17", "Backtesting", "Historical simulation", "Runs historical simulations, simulates fills, evaluates strategies, and prevents look-ahead bias.", "DEEP"),
    ("A18", "Performance Evaluation", "Performance analytics", "Calculates Sharpe, Sortino, profit factor, win rate, drawdown, expectancy, and comparisons.", "FAST"),
    ("A19", "Learning and Optimization", "Optimization", "Tracks strategy history, performance changes, parameter experiments, and improvement recommendations.", "DEEP"),
    ("A20", "Monitoring and Anomaly Detection", "System monitoring", "Detects data anomalies, agent errors, inference failures, market-data interruptions, and execution anomalies.", "FAST"),
]


STRATEGIES = [
    ("EMA Crossover", "ema-crossover", "Trend following using fast and slow exponential moving averages.", "trend", {"fast": 20, "slow": 50, "atr_mult": 2.0, "rr": 2.0}),
    ("RSI Reversal", "rsi-reversal", "Mean-reversion entries from oversold/overbought RSI extremes.", "mean_reversion", {"period": 14, "oversold": 30, "overbought": 70, "atr_mult": 2.0, "rr": 2.0}),
    ("MACD Momentum", "macd-momentum", "Momentum entries on MACD line and signal-line crossovers.", "momentum", {"fast": 12, "slow": 26, "signal": 9, "atr_mult": 2.0, "rr": 2.0}),
    ("Bollinger Mean Reversion", "bollinger-mean-reversion", "Fade stretched moves outside Bollinger Bands.", "mean_reversion", {"period": 20, "std": 2.0, "atr_mult": 2.0, "rr": 2.0}),
    ("Breakout Confirmation", "breakout-confirmation", "Buy range expansion above a rolling high with confirmation.", "breakout", {"lookback": 20, "atr_mult": 2.0, "rr": 2.0}),
    ("Trend Following", "trend-following", "Follow established trends with EMA structure and ADX strength.", "trend", {"fast": 20, "slow": 50, "adx_min": 20, "atr_mult": 2.0, "rr": 2.0}),
    ("Pullback Strategy", "pullback-strategy", "Buy pullbacks toward a rising EMA in an uptrend.", "trend", {"ema": 20, "atr_mult": 2.0, "rr": 2.0}),
    ("Volume-Confirmed Breakout", "volume-breakout", "Breakout above a rolling high confirmed by relative volume.", "breakout", {"lookback": 20, "volume_mult": 1.5, "atr_mult": 2.0, "rr": 2.0}),
    ("Multi-Indicator Confirmation", "multi-indicator", "Requires trend, momentum, and volume confirmation together.", "hybrid", {"fast": 20, "slow": 50, "rsi_min": 50, "atr_mult": 2.0, "rr": 2.0}),
]


DEFAULT_SETTINGS = {
    "ollama_endpoint": settings.ollama_url,
    "ollama_model": settings.ollama_model,
    "fast_mode": {"think": False, "num_predict": 128, "temperature": 0.1, "timeout_s": 12},
    "deep_mode": {"think": True, "num_predict": 1024, "temperature": 1.0, "timeout_s": 90},
    # The Judge model: local Ollama by default. Claude (via the signed-in
    # `claude` CLI) is chosen in Settings; if unavailable the Judge falls back
    # to its deterministic rules.
    "judge_ai": {"provider": "ollama", "claude_model": "opus"},
    "default_market": "US",
    "default_timeframe": "1d",
    "watchlist": ["AAPL", "NVDA", "MSFT", "TSLA", "BTC-USD"],
    "theme": "dark",
    "notifications": {"signals": True, "risk": True, "system": True},
    "risk": settings.risk,
    "paper_account": {
        "initial_balance": settings.paper_initial_balance,
        "fee_bps": settings.paper_fee_bps,
        "slippage_bps": settings.paper_slippage_bps,
    },
}


async def seed_database(session: AsyncSession) -> None:
    user = await session.scalar(select(User).where(User.email == "local@nextrade.ai"))
    if user is None:
        user = User(email="local@nextrade.ai", display_name="Local Trader")
        session.add(user)
        await session.flush()

    for symbol, name, asset_class, exchange, sector, provider_symbol in INSTRUMENTS:
        existing = await session.scalar(select(Instrument).where(Instrument.symbol == symbol))
        if existing is None:
            session.add(
                Instrument(
                    symbol=symbol,
                    name=name,
                    asset_class=asset_class,
                    exchange=exchange,
                    sector=sector,
                    provider_symbol=provider_symbol,
                )
            )
    await session.flush()

    for key, value in DEFAULT_SETTINGS.items():
        existing = await session.scalar(select(Setting).where(Setting.key == key))
        if existing is None:
            session.add(Setting(key=key, value=value))

    provider = await session.scalar(select(MarketProvider).where(MarketProvider.name == "Yahoo Finance"))
    if provider is None:
        session.add(MarketProvider(name="Yahoo Finance", kind="market_data", status="available"))

    for index, (agent_id, name, role, description, mode) in enumerate(AGENTS, start=1):
        existing = await session.scalar(select(AgentDefinition).where(AgentDefinition.id == agent_id))
        if existing is None:
            session.add(
                AgentDefinition(
                    id=agent_id,
                    name=name,
                    role=role,
                    description=description,
                    mode=mode,
                    sort_order=index,
                )
            )

    for name, slug, description, category, params in STRATEGIES:
        strategy = await session.scalar(select(Strategy).where(Strategy.slug == slug))
        if strategy is None:
            strategy = Strategy(name=name, slug=slug, description=description, category=category)
            session.add(strategy)
            await session.flush()
            session.add(
                StrategyVersion(
                    strategy_id=strategy.id,
                    version=1,
                    parameters=params,
                    entry_rules={"description": "See strategy implementation"},
                    exit_rules={"stop_loss": "atr", "take_profit": "risk_reward"},
                    risk_config={"max_risk_per_trade_pct": settings.risk["max_risk_per_trade_pct"]},
                    is_current=True,
                )
            )

    portfolio = await session.scalar(
        select(Portfolio).where(Portfolio.user_id == user.id, Portfolio.name == "Paper Portfolio")
    )
    if portfolio is None:
        portfolio = Portfolio(
            user_id=user.id,
            name="Paper Portfolio",
            initial_balance=settings.paper_initial_balance,
            cash=settings.paper_initial_balance,
            equity=settings.paper_initial_balance,
        )
        session.add(portfolio)
        await session.flush()
        first_run = True
    else:
        first_run = False

    # Only on first run: re-adding these on every start undid the user's removals.
    for symbol in DEFAULT_SETTINGS["watchlist"] if first_run else []:
        instrument = await session.scalar(select(Instrument).where(Instrument.symbol == symbol))
        if instrument is None:
            continue
        existing = await session.scalar(
            select(Watchlist).where(
                Watchlist.user_id == user.id, Watchlist.instrument_id == instrument.id
            )
        )
        if existing is None:
            session.add(Watchlist(user_id=user.id, instrument_id=instrument.id))

    await session.commit()

# New seed data for Judge system (populated on first run if tables are empty)


async def seed_judge_system(session: AsyncSession) -> None:
    """Seed judge system tables if empty."""
    from app.models.entities import JudgeDecision, JudgeFailurePattern, JudgeStrategyHealth, JudgeLearningRecord, TradeLossAnalysis

    # Judge failure patterns - pre-seeded with common patterns
    existing = await session.scalar(
        select(JudgeFailurePattern).where(
            JudgeFailurePattern.pattern_name == "false_breakout"
        )
    )
    if existing is None:
        session.add(
            JudgeFailurePattern(
                pattern_name="false_breakout",
                associated_indicators={
                    "volume_condition": "low",
                    "trend_condition": "sideways",
                    "volatility_at_entry": "high",
                },
                associated_patterns={"candlestick": ["hammer", "shooting_star"], "chart": ["head_and_shoulders"]},
                associated_volatility_range={"min": 0.02, "max": 0.05},
                associated_volume_condition="below_average",
                associated_market_context="range_bound",
                associated_news_sentiment="neutral",
                min_sample_size=5,
                failure_threshold=0.6,
            )
        )

    existing = await session.scalar(
        select(JudgeFailurePattern).where(
            JudgeFailurePattern.pattern_name == "trend_reversal"
        )
    )
    if existing is None:
        session.add(
            JudgeFailurePattern(
                pattern_name="trend_reversal",
                associated_indicators={
                    "volume_condition": "spiking",
                    "trend_condition": "established",
                    "volatility_at_entry": "medium",
                },
                associated_patterns={"candlestick": ["engulfing"], "chart": ["double_top"]},
                associated_volatility_range={"min": 0.01, "max": 0.03},
                associated_volume_condition="above_average",
                associated_market_context="trend_exhaustion",
                associated_news_sentiment="mixed",
                min_sample_size=5,
                failure_threshold=0.55,
            )
        )

    existing = await session.scalar(
        select(JudgeFailurePattern).where(
            JudgeFailurePattern.pattern_name == "poor_entry_timing"
        )
    )
    if existing is None:
        session.add(
            JudgeFailurePattern(
                pattern_name="poor_entry_timing",
                associated_indicators={
                    "volume_condition": "normal",
                    "trend_condition": "sideways",
                    "volatility_at_entry": "low",
                },
                associated_patterns={"candlestick": ["doji"], "chart": []},
                associated_volatility_range={"min": 0.005, "max": 0.02},
                associated_volume_condition="normal",
                associated_market_context="choppy",
                associated_news_sentiment="neutral",
                min_sample_size=3,
                failure_threshold=0.7,
            )
        )

    # Initialize strategy health for seeded strategies
    strategy_slugs = ["ema-crossover", "rsi-reversal", "macd-momentum", "bollinger-mean-reversion",
                      "breakout-confirmation", "trend-following", "pullback-strategy", 
                      "volume-breakout", "multi-indicator"]
    
    for slug in strategy_slugs:
        existing = await session.scalar(
            select(JudgeStrategyHealth).where(
                JudgeStrategyHealth.strategy_slug == slug
            )
        )
        if existing is None:
            session.add(
                JudgeStrategyHealth(
                    strategy_slug=slug,
                    win_rate=0.45,
                    profit_factor=1.1,
                    expectancy=-0.5,
                    max_drawdown=8.0,
                    consecutive_losses=3,
                )
            )

    await session.flush()
