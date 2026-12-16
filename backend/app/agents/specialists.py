from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import desc, func, select

from app.agents.context import AnalysisContext
from app.agents.runtime import BaseAgent
from app.ai.ollama import ollama_client
from app.analytics.metrics import trade_statistics
from app.backtesting.engine import BacktestConfig, run_backtest
from app.core.logging import get_logger
from app.execution.simulator import current_risk_limits, peak_equity
from app.indicators.engine import (
    analyze_dataframe,
    classify_trend,
    relative_volume,
    support_resistance,
)
from app.market_data.service import market_data
from app.models.entities import NewsItem, Portfolio, Position, Signal, Trade
from app.patterns.engine import detect_all
from app.portfolio.engine import diversification, portfolio_snapshot, value_position
from app.risk.engine import evaluate_trade
from app.services.news import fetch_news_for
from app.signals.validator import validate_signal
from app.strategies.engine import aggregate_bias, evaluate_all

MAX_NEWS = 6
logger = get_logger(__name__)


class MarketIntelligenceAgent(BaseAgent):
    id = "A02"
    name = "Market Intelligence"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        quote = context.quote
        df = context.frame.dataframe
        rvol = relative_volume(df)
        change = quote.change_pct if quote else 0.0
        unusual = abs(change) >= 2.0 or (rvol is not None and rvol >= 2.0)
        summary = (
            f"{context.instrument.symbol} at {quote.price:.2f} "
            f"({change:+.2f}%) with relative volume {rvol}x."
            if quote
            else f"{context.instrument.symbol} quote unavailable."
        )
        return {
            "quote": quote.as_dict() if quote else None,
            "change_pct": change,
            "relative_volume": rvol,
            "unusual_activity": unusual,
            "summary": summary,
            "source": quote.source if quote else "unavailable",
            "is_demo": quote.is_demo if quote else False,
        }


class TechnicalIndicatorsAgent(BaseAgent):
    id = "A03"
    name = "Technical Indicators"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        if not context.analysis:
            context.analysis = analyze_dataframe(context.frame.dataframe)
        return {
            "summary": context.analysis.get("summary", {}),
            "trend": context.analysis.get("trend", {}),
            "signals": context.analysis.get("signals", []),
            "candles": context.analysis.get("candles", 0),
            "last_timestamp": context.analysis.get("last_timestamp"),
        }


class PriceActionAgent(BaseAgent):
    id = "A04"
    name = "Price Action"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        df = context.frame.dataframe
        levels = support_resistance(df)
        close = float(df["close"].iloc[-1])
        nearest_support = levels["support"][0] if levels["support"] else None
        nearest_resistance = levels["resistance"][0] if levels["resistance"] else None
        structure = "range"
        if len(df) >= 20:
            recent_highs = df["high"].tail(10).max()
            recent_lows = df["low"].tail(10).min()
            prior_highs = df["high"].iloc[-20:-10].max()
            prior_lows = df["low"].iloc[-20:-10].min()
            if recent_highs > prior_highs and recent_lows > prior_lows:
                structure = "higher highs and higher lows"
            elif recent_highs < prior_highs and recent_lows < prior_lows:
                structure = "lower highs and lower lows"
        distance_support = ((close - nearest_support) / close * 100) if nearest_support else None
        distance_resistance = ((nearest_resistance - close) / close * 100) if nearest_resistance else None
        return {
            "support": levels["support"],
            "resistance": levels["resistance"],
            "structure": structure,
            "distance_to_support_pct": round(distance_support, 2) if distance_support is not None else None,
            "distance_to_resistance_pct": round(distance_resistance, 2) if distance_resistance is not None else None,
            "bias": "bullish" if structure.startswith("higher") else "bearish" if structure.startswith("lower") else "neutral",
        }


class CandlestickAgent(BaseAgent):
    id = "A05"
    name = "Candlestick Patterns"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        patterns = detect_all(context.frame.dataframe)
        return {
            "patterns": patterns["candlestick"],
            "bias": patterns["bias"],
            "count": len(patterns["candlestick"]),
        }


class ChartPatternAgent(BaseAgent):
    id = "A06"
    name = "Chart Patterns"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        patterns = detect_all(context.frame.dataframe)
        return {
            "patterns": patterns["chart"],
            "bias": patterns["bias"],
            "count": len(patterns["chart"]),
        }


class VolumeAgent(BaseAgent):
    id = "A07"
    name = "Volume Analysis"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        df = context.frame.dataframe
        rvol = relative_volume(df)
        price_change = float(df["close"].iloc[-1]) - float(df["close"].iloc[-11]) if len(df) > 11 else 0.0
        volume_change = float(df["volume"].tail(5).mean()) - float(df["volume"].iloc[-15:-5].mean()) if len(df) > 15 else 0.0
        divergence = None
        if price_change > 0 and volume_change < 0:
            divergence = "bullish price with weakening volume"
        elif price_change < 0 and volume_change > 0:
            divergence = "bearish price with rising volume"
        elif price_change > 0 and volume_change > 0:
            divergence = "price and volume confirm each other"
        elif price_change < 0 and volume_change < 0:
            divergence = "declining price on fading volume"
        return {
            "relative_volume": rvol,
            "average_volume_20": round(float(df["volume"].tail(20).mean()), 2),
            "volume_change_pct": round((volume_change / max(float(df["volume"].iloc[-15:-5].mean()), 1e-9)) * 100, 2),
            "divergence": divergence,
            "confirmation": "strong" if rvol and rvol >= 1.5 else "normal" if rvol and rvol >= 0.8 else "weak",
        }


class TrendAgent(BaseAgent):
    id = "A08"
    name = "Trend Analysis"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        trend = classify_trend(context.frame.dataframe)
        return trend


class NewsAnalysisAgent(BaseAgent):
    id = "A09"
    name = "News Analysis"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        news_started = time.perf_counter()
        if not context.news:
            cutoff = datetime.now(timezone.utc) - timedelta(days=7)
            rows = list(
                await context.session.scalars(
                    select(NewsItem)
                    .where(
                        NewsItem.instrument_id == context.instrument.id,
                        NewsItem.published_at >= cutoff,
                    )
                    .order_by(desc(NewsItem.published_at))
                    .limit(MAX_NEWS)
                )
            )
            if rows:
                context.news = [
                    {
                        "headline": item.headline,
                        "source": item.source,
                        "published_at": item.published_at,
                        "sentiment": item.sentiment,
                        "sentiment_score": item.sentiment_score,
                        "url": item.url,
                    }
                    for item in rows
                ]
            else:
                context.news = await fetch_news_for(
                    [context.instrument.provider_symbol],
                    market_data.provider,
                    count=MAX_NEWS,
                    timeout_s=5.0,
                )
        items = context.news[:MAX_NEWS]
        logger = get_logger(__name__)
        logger.info("A09 news loaded in %.2fs (%s items)", time.perf_counter() - news_started, len(items))
        summary = "No recent headlines were returned by the configured provider."
        llm_used = False
        if items:
            headlines = "\n".join(
                f"- {item['headline']} ({item.get('source', 'unknown')}, {item.get('sentiment', 'neutral')})"
                for item in items[:5]
            )
            prompt = (
                "Summarise these financial headlines in 3 concise sentences. "
                "Do not invent facts. Separate confirmed facts from sentiment. "
                "If the headlines conflict, say so.\n\n" + headlines
            )
            try:
                llm_started = time.perf_counter()
                result = await ollama_client.chat(
                    [
                        {"role": "system", "content": "You are a factual financial news analyst."},
                        {"role": "user", "content": prompt},
                    ],
                    mode="FAST",
                    num_predict=120,
                    temperature=0.1,
                    timeout_s=10,
                )
                logger.info("A09 summary LLM in %.2fs", time.perf_counter() - llm_started)
                if result.content:
                    summary = result.content
                    llm_used = True
            except Exception:
                positives = sum(1 for item in items if item.get("sentiment") == "bullish")
                negatives = sum(1 for item in items if item.get("sentiment") == "bearish")
                summary = (
                    f"{len(items)} headlines retrieved; {positives} scored positive and "
                    f"{negatives} negative by the deterministic headline model."
                )
        return {
            "summary": summary,
            "items": [
                {
                    "headline": item["headline"],
                    "source": item.get("source"),
                    "published_at": item.get("published_at").isoformat() if item.get("published_at") else None,
                    "sentiment": item.get("sentiment"),
                    "url": item.get("url"),
                }
                for item in items
            ],
            "llm_summary": llm_used,
            "count": len(items),
            "sources": sorted({item.get("source") for item in items if item.get("source")}),
        }


class SentimentAgent(BaseAgent):
    id = "A10"
    name = "Market Sentiment"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        if not context.news:
            cutoff = datetime.now(timezone.utc) - timedelta(days=7)
            rows = list(
                await context.session.scalars(
                    select(NewsItem)
                    .where(
                        NewsItem.instrument_id == context.instrument.id,
                        NewsItem.published_at >= cutoff,
                    )
                    .order_by(desc(NewsItem.published_at))
                    .limit(MAX_NEWS)
                )
            )
            if rows:
                context.news = [
                    {
                        "headline": item.headline,
                        "source": item.source,
                        "published_at": item.published_at,
                        "sentiment": item.sentiment,
                        "sentiment_score": item.sentiment_score,
                        "url": item.url,
                    }
                    for item in rows
                ]
            else:
                context.news = await fetch_news_for(
                    [context.instrument.provider_symbol],
                    market_data.provider,
                    count=MAX_NEWS,
                    timeout_s=5.0,
                )
        scores = [float(item.get("sentiment_score", 0)) for item in context.news]
        positive = sum(1 for score in scores if score > 0.15)
        negative = sum(1 for score in scores if score < -0.15)
        neutral = len(scores) - positive - negative
        total = positive + negative
        score = round((positive - negative) / total, 3) if total else 0.0
        label = "bullish" if score > 0.15 else "bearish" if score < -0.15 else "neutral"
        summary = {
            "label": label,
            "score": score,
            "positive": positive,
            "negative": negative,
            "neutral": neutral,
            "sample_size": len(scores),
            "confidence": round(min(1.0, len(scores) / 15), 3),
            "conflicting": positive > 0 and negative > 0 and abs(score) < 0.3,
            "source": "deterministic headline lexicon",
        }
        context.sentiment = summary
        return summary


class StrategyResearchAgent(BaseAgent):
    id = "A11"
    name = "Strategy Research"
    mode = "DEEP"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        context.candidates = evaluate_all(context.frame.dataframe)
        bias = aggregate_bias(context.candidates)
        ranked = sorted(context.candidates, key=lambda item: item.confidence, reverse=True)
        return {
            "candidates": [
                {
                    "strategy": item.strategy,
                    "slug": item.strategy_slug,
                    "direction": item.direction,
                    "confidence": item.confidence,
                    "evidence_score": item.evidence_score,
                    "entry": item.entry_price,
                    "stop": item.stop_loss,
                    "target": item.take_profit,
                    "risk_reward": item.risk_reward,
                    "reasons": item.reasons,
                    "conditions_met": item.conditions_met,
                    "conditions_total": item.conditions_total,
                }
                for item in ranked
            ],
            "bias": bias,
            "count": len(ranked),
            "note": "Confidence is an evidence score from rule checks, not a probability of profit.",
        }


class SignalValidationAgent(BaseAgent):
    id = "A12"
    name = "Signal Validation"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        if not context.candidates:
            return {"status": "inconclusive", "score": 0.0, "reasons": ["No strategy produced a signal."]}
        ranked = sorted(context.candidates, key=lambda item: item.confidence, reverse=True)
        best = ranked[0]
        compatible = [item for item in ranked if item.direction == best.direction]
        outcome = validate_signal(
            direction=best.direction,
            confidence=best.confidence,
            indicators=best.indicators,
            trend=context.analysis.get("trend"),
            patterns=detect_all(context.frame.dataframe),
            sentiment=context.sentiment,
            strategy_count=len(compatible),
        )
        context.validation = outcome
        return {
            "signal": {
                "strategy": best.strategy,
                "direction": best.direction,
                "entry": best.entry_price,
                "stop": best.stop_loss,
                "target": best.take_profit,
                "confidence": best.confidence,
            },
            **outcome.as_dict(),
        }


class RiskManagementAgent(BaseAgent):
    id = "A13"
    name = "Risk Management"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        if not context.candidates:
            return {"approved": False, "reasons": ["No signal to evaluate."]}
        portfolio = await context.session.scalar(select(Portfolio).order_by(Portfolio.id).limit(1))
        if portfolio is None:
            return {"approved": False, "reasons": ["No paper portfolio is configured."]}
        best = sorted(context.candidates, key=lambda item: item.confidence, reverse=True)[0]
        positions = list(
            await context.session.scalars(
                select(Position).where(Position.portfolio_id == portfolio.id, Position.status == "OPEN")
            )
        )
        exposure = sum(position.market_value for position in positions)
        symbol_exposure = sum(
            position.market_value for position in positions if position.instrument_id == context.instrument.id
        )
        decision = evaluate_trade(
            direction=best.direction,
            price=best.entry_price,
            stop_loss=best.stop_loss,
            take_profit=best.take_profit,
            equity=portfolio.equity,
            cash=portfolio.cash,
            open_positions=len(positions),
            current_exposure_value=exposure,
            symbol_exposure_value=symbol_exposure,
            daily_pnl=portfolio.day_pnl,
            peak_equity=await peak_equity(context.session, portfolio),
            requested_quantity=None,
            halted=portfolio.halted,
            limits=await current_risk_limits(context.session),
        )
        context.risk = decision
        return {
            **decision.as_dict(),
            "portfolio_id": portfolio.id,
            "signal_direction": best.direction,
            "entry": best.entry_price,
            "stop": best.stop_loss,
            "target": best.take_profit,
        }


class PortfolioAgent(BaseAgent):
    id = "A14"
    name = "Portfolio Management"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        portfolio = await context.session.scalar(select(Portfolio).order_by(Portfolio.id).limit(1))
        if portfolio is None:
            return {"positions": [], "equity": 0}
        positions = list(
            await context.session.scalars(
                select(Position).where(Position.portfolio_id == portfolio.id, Position.status == "OPEN")
            )
        )
        views = [
            value_position(
                symbol=context.instrument.symbol if position.instrument_id == context.instrument.id else str(position.instrument_id),
                name="",
                side=position.side,
                quantity=position.quantity,
                avg_entry=position.avg_entry,
                current_price=position.current_price,
                stop_loss=position.stop_loss,
                take_profit=position.take_profit,
                equity=portfolio.equity,
            )
            for position in positions
        ]
        snapshot = portfolio_snapshot(
            cash=portfolio.cash,
            initial_balance=portfolio.initial_balance,
            positions=views,
            realized_pnl=portfolio.realized_pnl,
            day_pnl=portfolio.day_pnl,
        )
        snapshot["diversification"] = diversification(views)
        return snapshot


class ExecutionAgent(BaseAgent):
    id = "A15"
    name = "Execution Simulator"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        return {
            "mode": "paper",
            "short_selling": False,
            "message": "Execution simulator ready. Orders are only submitted through the explicit paper-trading endpoint.",
            "live_broker": False,
        }


class ExitStrategyAgent(BaseAgent):
    id = "A16"
    name = "Exit Strategy"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        if not context.candidates:
            return {"message": "No active signal."}
        best = sorted(context.candidates, key=lambda item: item.confidence, reverse=True)[0]
        atr_value = best.indicators.get("atr") or 0
        trailing = None
        if context.quote and atr_value:
            trailing = round(best.entry_price - atr_value * 1.5, 4) if best.direction == "BUY" else round(best.entry_price + atr_value * 1.5, 4)
        return {
            "direction": best.direction,
            "stop_loss": best.stop_loss,
            "take_profit": best.take_profit,
            "trailing_stop_reference": trailing,
            "thesis_invalidation": (
                f"Close back through {best.stop_loss} invalidates the setup."
                if best.stop_loss
                else "No valid invalidation level."
            ),
        }


class BacktestingAgent(BaseAgent):
    id = "A17"
    name = "Backtesting"
    mode = "DEEP"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        slug = context.extras.get("strategy_slug", "ema-crossover")
        params = context.extras.get("parameters", {})
        config = BacktestConfig(strategy_slug=slug, parameters=params)
        result = run_backtest(context.frame.dataframe, config)
        return {
            "strategy": slug,
            "ok": result.get("ok"),
            "metrics": result.get("metrics", {}),
            "trades": result.get("trades", [])[-20:],
            "warnings": [
                "Long-only simulation.",
                "Next-bar execution, intrabar stop/target checks.",
                "No survivorship-bias adjustment.",
            ],
        }


class PerformanceAgent(BaseAgent):
    id = "A18"
    name = "Performance Evaluation"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        portfolio = await context.session.scalar(select(Portfolio).order_by(Portfolio.id).limit(1))
        if portfolio is None:
            return trade_statistics([])
        trades = list(
            await context.session.scalars(select(Trade).where(Trade.portfolio_id == portfolio.id))
        )
        stats = trade_statistics(
            [{"pnl": trade.pnl} for trade in trades]
        )
        return {
            **stats,
            "realized_pnl": round(portfolio.realized_pnl, 2),
            "unrealized_pnl": round(portfolio.unrealized_pnl, 2),
            "equity": round(portfolio.equity, 2),
            "basis": "closed paper trades",
        }


class LearningAgent(BaseAgent):
    id = "A19"
    name = "Learning and Optimization"
    mode = "DEEP"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        signals = list(
            await context.session.scalars(
                select(Signal).order_by(desc(Signal.created_at)).limit(30)
            )
        )
        approved = sum(1 for signal in signals if signal.status == "approved")
        rejected = sum(1 for signal in signals if signal.status == "rejected")
        return {
            "sample_size": len(signals),
            "approved": approved,
            "rejected": rejected,
            "recommendation": (
                "Keep collecting out-of-sample results before changing strategy parameters."
                if len(signals) < 20
                else "Review strategies with the highest validation scores across distinct market regimes."
            ),
            "disclaimer": "Optimisation recommendations are hypotheses until validated out of sample.",
        }


class MonitoringAgent(BaseAgent):
    id = "A20"
    name = "Monitoring and Anomaly Detection"
    mode = "FAST"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        df = context.frame.dataframe
        issues: list[str] = []
        if df.empty:
            issues.append("No market data returned.")
        else:
            gaps = df["timestamp"].diff().dropna()
            if len(gaps) and gaps.max() > gaps.median() * 5:
                issues.append("Detected an abnormal gap between candles.")
            if df[["open", "high", "low", "close"]].isna().any().any():
                issues.append("Missing OHLC values detected.")
            if (df["high"] < df["low"]).any():
                issues.append("Invalid candle with high below low.")
        if context.quote and context.quote.freshness_seconds > 3600:
            issues.append("Quote is more than one hour old.")
        return {
            "healthy": not issues,
            "issues": issues,
            "data_source": context.frame.source,
            "is_demo": context.frame.is_demo,
            "candles": len(df),
        }


SPECIALISTS: list[BaseAgent] = [
    MarketIntelligenceAgent(),
    TechnicalIndicatorsAgent(),
    PriceActionAgent(),
    CandlestickAgent(),
    ChartPatternAgent(),
    VolumeAgent(),
    TrendAgent(),
    NewsAnalysisAgent(),
    SentimentAgent(),
    StrategyResearchAgent(),
    SignalValidationAgent(),
    RiskManagementAgent(),
    PortfolioAgent(),
    ExecutionAgent(),
    ExitStrategyAgent(),
    BacktestingAgent(),
    PerformanceAgent(),
    LearningAgent(),
    MonitoringAgent(),
]

BY_ID = {agent.id: agent for agent in SPECIALISTS}
