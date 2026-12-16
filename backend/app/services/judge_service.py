from __future__ import annotations

import logging
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.core_routes import default_portfolio
from app.execution.simulator import pre_trade_check
from app.indicators.engine import (
    _clean,
    adx,
    atr,
    bollinger,
    ema,
    macd,
    rsi,
    sma,
    stochastic,
    support_resistance,
    vwap,
)
from app.patterns.engine import detect_all
from app.risk.engine import RiskDecision
from app.models.entities import (
    JudgeDecision,
    JudgeFailurePattern,
    JudgeStrategyHealth,
    JudgeLearningRecord,
    TradeLossAnalysis,
    Signal,
    Instrument,
    Strategy,
    StrategyVersion,
)
from app.core.logging import get_logger

logger = get_logger(__name__)

# The Judge LLM only explains and may add caution. It answers with exactly this
# JSON object; anything else is rejected by ``_parse_judge_json`` (fail closed).
JUDGE_LLM_MAX_TOKENS = 512
JUDGE_LLM_TIMEOUT_S = 60.0
JUDGE_SYSTEM_PROMPT = (
    "You are the NEXTRADE AI Master Trade Judge for a paper-trading research tool. "
    "Read the FACTS and the DETERMINISTIC VERDICT. Explain the verdict in plain "
    "language and list the evidence for and against the trade. You may keep the "
    "verdict or make it MORE cautious; you can never make it less cautious.\n"
    "Caution order, least to most: APPROVED, WAITING, RE_EVALUATE, "
    "BLOCKED_BY_RISK, REJECTED.\n"
    "Respond with ONLY one JSON object with exactly these keys:\n"
    '{"decision": "<one of APPROVED|WAITING|RE_EVALUATE|BLOCKED_BY_RISK|REJECTED>", '
    '"reason": "<one or two sentences>", '
    '"confidence": <number from 0 to 1>, '
    '"supporting_evidence": ["<short fact>", ...], '
    '"contradicting_evidence": ["<short fact>", ...], '
    '"historical_failure_match": <true or false>}'
)

# The one canonical vocabulary. Import these instead of re-declaring literals.
VALID_DECISION_STATES = (
    "APPROVED",
    "REJECTED",
    "WAITING",
    "RE_EVALUATE",
    "BLOCKED_BY_RISK",
)
VALID_RECOMMENDED_ACTIONS = (
    "APPROVE",
    "REJECT",
    "WAIT",
    "REEVALUATE",
    "BLOCK",
)

# 13 loss categories required by the Judge specification.
LOSS_CLASSIFICATIONS = (
    "false_breakout",
    "trend_reversal",
    "weak_momentum",
    "poor_entry_timing",
    "insufficient_volume",
    "support_resistance_failure",
    "unexpected_volatility",
    "news_driven_movement",
    "strategy_mismatch",
    "execution_slippage",
    "stop_loss_too_tight",
    "data_quality_problem",
    "other",
)

# Ordered from least to most cautious.
DECISION_STRICTNESS = {
    "APPROVED": 0,
    "WAITING": 1,
    "RE_EVALUATE": 2,
    "BLOCKED_BY_RISK": 3,
    "REJECTED": 4,
}

# Learning-loop bounds. These are Judge inputs only; they never touch risk limits.
FAILURE_PATTERN_MIN_SAMPLE = 5
FAILURE_PATTERN_THRESHOLD = 0.6
FAILURE_PATTERN_DECAY_HALF_LIFE_DAYS = 30.0


def decay_weight(
    created_at: datetime | None,
    now: datetime | None = None,
    half_life_days: float = FAILURE_PATTERN_DECAY_HALF_LIFE_DAYS,
) -> float:
    """Recency weight in (0, 1]; halves every ``half_life_days``."""
    if created_at is None:
        return 0.0
    now = now or datetime.now(timezone.utc)
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    age_days = max((now - created_at).total_seconds(), 0.0) / 86400.0
    if half_life_days <= 0:
        return 1.0
    return 0.5 ** (age_days / half_life_days)


JUDGE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": list(VALID_DECISION_STATES)},
        "reason": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "supporting_evidence": {"type": "array", "items": {"type": "string"}},
        "contradicting_evidence": {"type": "array", "items": {"type": "string"}},
        "historical_failure_match": {"type": "boolean"},
    },
    "required": [
        "decision",
        "reason",
        "confidence",
        "supporting_evidence",
        "contradicting_evidence",
        "historical_failure_match",
    ],
    "additionalProperties": False,
}

JUDGE_AI_SETTING = "judge_ai"
JUDGE_PROVIDERS = ("ollama", "claude")


async def judge_model_choice(session: AsyncSession) -> tuple[str, str]:
    """Return (provider, claude_model) from settings; defaults to local Ollama."""
    from app.ai.claude_cli import CLAUDE_MODELS
    from app.models.entities import Setting

    row = await session.scalar(select(Setting).where(Setting.key == JUDGE_AI_SETTING))
    value = row.value if row and isinstance(row.value, dict) else {}
    provider = value.get("provider") if value.get("provider") in JUDGE_PROVIDERS else "ollama"
    model = value.get("claude_model") if value.get("claude_model") in CLAUDE_MODELS else "sonnet"
    return provider, model


async def _log_claude_call(
    model: str,
    started: datetime,
    *,
    duration_ms: int | None = None,
    output_tokens: int = 0,
    input_tokens: int = 0,
    error: str = "",
) -> None:
    """Record a Claude call in the same inference log the Ollama client uses."""
    from app.database.session import SessionLocal
    from app.models.entities import InferenceLog

    if duration_ms is None:
        duration_ms = int((datetime.now(timezone.utc) - started).total_seconds() * 1000)
    try:
        async with SessionLocal() as log_session:
            log_session.add(
                InferenceLog(
                    mode="CLAUDE",
                    model=model[:80],
                    prompt_tokens=input_tokens,
                    output_tokens=output_tokens,
                    duration_ms=duration_ms,
                    status="ERROR" if error else "OK",
                    error=error[:500],
                )
            )
            await log_session.commit()
    except Exception as exc:  # telemetry must never break the Judge
        logger.debug("Claude inference log write failed: %s", exc)


def judge_inputs_from_report(
    report: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Map a SupervisorAgent report to the Judge's market-data and news inputs."""
    market_data = {
        "volume": report.get("volume") or {},
        "indicators": report.get("indicators") or {},
    }
    sentiment = report.get("sentiment") or {}
    news_sentiment = {
        "sentiment_label": (
            sentiment.get("label") or sentiment.get("sentiment_label") or "neutral"
        ),
        "sentiment_score": sentiment.get("score", sentiment.get("sentiment_score", 0.0)),
        "sample_size": sentiment.get("sample_size", 0),
        "headlines": sentiment.get("headlines") or [],
    }
    return market_data, news_sentiment


class MasterTradeJudge:
    """Central intelligence component that reviews, approves, rejects, pauses and learns
    from every trading opportunity generated by the 20 specialist agents."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── 1. RECEIVE PROPOSED TRADING SIGNAL ──────────────────────────────────────

    async def receive_signal(
        self,
        symbol: str,
        timeframe: str,
        direction: str,
        entry_price: float,
        stop_loss: float | None,
        take_profit: float | None,
        strategy_slug: str,
        candidate: Any,
        agent_outputs: dict[str, Any],
        market_data: dict[str, Any],
        news_sentiment: dict[str, Any] | None,
    ) -> JudgeDecision:
        """Entry point: receive a proposed trading signal and begin the judging pipeline."""
        instrument = await self.session.scalar(
            select(Instrument).where(Instrument.symbol == symbol.upper())
        )
        if instrument is None:
            raise ValueError(f"Unknown instrument: {symbol}")

        # 2. Collect outputs from the 20 specialist agents
        agent_summary = await self._summarize_agent_outputs(agent_outputs)

        # 3. Retrieve relevant historical trades
        historical_trades = await self._get_historical_trades(
            instrument.id, strategy_slug, timeframe
        )

        # 4. Retrieve previous losing trade records
        losing_trades = await self._get_losing_trades(
            instrument.id, strategy_slug, timeframe
        )

        # 5. Retrieve strategy performance
        strategy_health = await self._get_strategy_health(strategy_slug)

        # 6. Compare current market conditions with previous losing setups
        market_comparison = await self._compare_market_conditions(
            instrument.id, historical_trades, losing_trades, market_data
        )

        # 7. Examine indicators and patterns
        indicators_analysis = await self._analyze_indicators(
            instrument, timeframe, market_data
        )

        # 8. Evaluate trend and volume confirmation
        trend_volume = await self._evaluate_trend_volume(
            instrument, timeframe, market_data
        )

        # 9. Check news and sentiment evidence
        news_analysis = await self._analyze_news_sentiment(
            news_sentiment, instrument, timeframe
        )

        # 10. Identify conflicting evidence
        conflicts = await self._identify_conflicts(
            agent_outputs, indicators_analysis, trend_volume, news_analysis
        )

        # 11. Calculate historical strategy statistics
        strategy_stats = await self._calculate_strategy_stats(
            strategy_slug, instrument.id
        )

        # 12. Generate structured decision
        failure_pattern = await self._matching_failure_pattern(
            strategy_slug, timeframe
        )
        decision = await self._generate_decision(
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            strategy_slug=strategy_slug,
            candidate=candidate,
            agent_summary=agent_summary,
            market_comparison=market_comparison,
            indicators_analysis=indicators_analysis,
            trend_volume=trend_volume,
            news_analysis=news_analysis,
            conflicts=conflicts,
            strategy_health=strategy_health,
            strategy_stats=strategy_stats,
            failure_pattern=failure_pattern,
        )
        decision.instrument_id = instrument.id
        decision.strategy_slug = strategy_slug

        # 13. Submit to independent risk engine (final authority).
        risk_decision = await self._submit_to_risk_engine(
            decision,
            instrument,
            direction=direction,
            entry_price=entry_price,
            quantity=getattr(candidate, "quantity", None) if candidate is not None else None,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )

        decision.risk_approved = risk_decision.approved
        decision.risk_reasons = risk_decision.reasons
        # The risk engine has final authority: an approval it refuses is blocked,
        # exactly as on the evaluate_order path.
        if not risk_decision.approved and decision.decision == "APPROVED":
            decision.decision = "BLOCKED_BY_RISK"
            decision.recommended_action = "BLOCK"

        # 14. Mode authorization (MANUAL/SEMI-AUTONOMOUS/AUTONOMOUS)
        # For now, we follow the risk engine result

        # 15. Record the decision
        await self._record_decision(decision)

        logger.info(
            "Judge decision for %s %s: %s (risk:%s)",
            symbol,
            direction,
            decision.decision,
            risk_decision.approved,
        )

        return decision

    # ── INTERNAL PIPELINE STEPS ────────────────────────────────────────────────

    async def _summarize_agent_outputs(self, agent_outputs: dict[str, Any]) -> dict[str, Any]:
        """2. Collect outputs from the 20 specialist agents."""
        summary: dict[str, Any] = {
            "total_agents": len(agent_outputs),
            "agent_count_by_mode": {"FAST": 0, "DEEP": 0},
            "directions": {"BUY": 0, "SELL": 0, "HOLD": 0},
            "confidence_range": {"min": 1.0, "max": 0.0},
            "patterns_detected": [],
            "indicators": {},
            "conflicts": [],
        }

        for agent_id, output in agent_outputs.items():
            if isinstance(output, dict):
                mode = output.get("mode", "FAST")
                summary["agent_count_by_mode"][mode] = (
                    summary["agent_count_by_mode"].get(mode, 0) + 1
                )
                opinion = output.get("signal") or {}
                direction = opinion.get("direction")
                if direction is None:
                    continue  # a data agent: it reports facts, not a direction
                summary["directions"][direction] = (
                    summary["directions"].get(direction, 0) + 1
                )
                confidence = opinion.get("confidence") or 0
                summary["confidence_range"]["min"] = min(
                    summary["confidence_range"]["min"], confidence
                )
                summary["confidence_range"]["max"] = max(
                    summary["confidence_range"]["max"], confidence
                )

        return summary

    async def _get_historical_trades(
        self, instrument_id: int, strategy_slug: str | None, timeframe: str
    ) -> list[dict[str, Any]]:
        """3. Retrieve relevant historical trades."""
        from app.models.entities import Trade

        stmt = (
            select(Trade)
            .where(Trade.instrument_id == instrument_id)
            .where(Trade.is_simulated == True)
            .order_by(Trade.closed_at.desc())
            .limit(50)
        )
        if strategy_slug:
            stmt = stmt.where(Trade.strategy == strategy_slug)
        if timeframe:
            # Trades with an unknown timeframe (recorded before the column
            # existed, or manual trades) stay visible rather than vanishing.
            stmt = stmt.where(or_(Trade.timeframe == timeframe, Trade.timeframe.is_(None)))
        result = await self.session.scalars(stmt)
        trades = result.all()

        return [
            {
                "id": trade.id,
                "strategy": trade.strategy,
                "timeframe": trade.timeframe,
                "direction": trade.side,
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "pnl": trade.pnl,
                "opened_at": trade.opened_at.isoformat() if trade.opened_at else None,
                "closed_at": trade.closed_at.isoformat() if trade.closed_at else None,
                "notes": trade.notes or "",
            }
            for trade in trades
        ]

    async def _get_losing_trades(
        self, instrument_id: int, strategy_slug: str | None, timeframe: str
    ) -> list[dict[str, Any]]:
        """4. Retrieve previous losing trade records."""
        from app.models.entities import Trade

        stmt = (
            select(Trade)
            .where(Trade.instrument_id == instrument_id)
            .where(Trade.is_simulated == True)
            .where(Trade.pnl < 0)
            .order_by(Trade.closed_at.desc())
            .limit(50)
        )
        if strategy_slug:
            stmt = stmt.where(Trade.strategy == strategy_slug)
        if timeframe:
            # Trades with an unknown timeframe (recorded before the column
            # existed, or manual trades) stay visible rather than vanishing.
            stmt = stmt.where(or_(Trade.timeframe == timeframe, Trade.timeframe.is_(None)))
        result = await self.session.scalars(stmt)
        trades = result.all()

        return [
            {
                "id": trade.id,
                "strategy": trade.strategy,
                "timeframe": trade.timeframe,
                "direction": trade.side,
                "entry_price": trade.entry_price,
                "exit_price": trade.exit_price,
                "pnl": trade.pnl,
                "opened_at": trade.opened_at.isoformat() if trade.opened_at else None,
                "closed_at": trade.closed_at.isoformat() if trade.closed_at else None,
                "notes": trade.notes or "",
            }
            for trade in trades
        ]

    async def _get_strategy_health(self, strategy_slug: str | None) -> JudgeStrategyHealth:
        """Retrieve strategy performance.

        Read-only: never inserts a row as a side effect. Returns a transient
        default when no DB row exists; the caller must never rely on DB state
        across sessions.
        """
        if strategy_slug is None:
            return JudgeStrategyHealth(
                strategy_slug="unknown",
                win_rate=0.0,
                total_trades=0,
                winning_trades=0,
                losing_trades=0,
                health_classification="HEALTHY",
            )

        stmt = select(JudgeStrategyHealth).where(
            JudgeStrategyHealth.strategy_slug == strategy_slug
        )
        result = await self.session.scalar(stmt)
        if result is not None:
            return result
        # No row in DB: return a transient default. Do NOT add to session.
        return JudgeStrategyHealth(
            strategy_slug=strategy_slug,
            win_rate=0.0,
            total_trades=0,
            winning_trades=0,
            losing_trades=0,
            health_classification="HEALTHY",
        )

    async def _compare_market_conditions(
        self,
        instrument_id: int,
        historical_trades: list[dict[str, Any]],
        losing_trades: list[dict[str, Any]],
        market_data: dict[str, Any],
    ) -> dict[str, Any]:
        """6. Compare current market conditions with previous losing setups."""
        losing_patterns: list[dict[str, Any]] = []

        for trade in losing_trades:
            pattern = {
                "strategy": trade.get("strategy"),
                "entry_price": trade.get("entry_price"),
                "exit_price": trade.get("exit_price"),
                "pnl": trade.get("pnl"),
                "direction": trade.get("direction"),
                "timeframe": trade.get("timeframe"),
                "notes": trade.get("notes", ""),
            }
            losing_patterns.append(pattern)

        return {
            "losing_trade_count": len(losing_trades),
            "historical_trade_count": len(historical_trades),
            "losing_patterns": losing_patterns,
            "strategy_distribution": self._count_by_strategy(losing_trades),
        }

    @staticmethod
    def _count_by_strategy(trades: list[dict[str, Any]]) -> dict[str, int]:
        counts: dict[str, int] = {}
        for trade in trades:
            strat = trade.get("strategy", "")
            counts[strat] = counts.get(strat, 0) + 1
        return counts

    async def _analyze_indicators(
        self, instrument: Instrument, timeframe: str, market_data: dict[str, Any]
    ) -> dict[str, Any]:
        """7. Examine indicators and patterns."""
        from app.market_data.service import market_data as md_service

        candles = await md_service.candles(instrument, timeframe=timeframe, limit=200)

        if candles.dataframe.empty:
            return {"indicators": {}, "patterns": []}

        close = candles.dataframe["close"].astype(float)

        rsi_val = rsi(close, 14).iloc[-1] if len(close) >= 14 else None
        ema20 = ema(close, 20).iloc[-1] if len(close) >= 20 else None
        ema50 = ema(close, 50).iloc[-1] if len(close) >= 50 else None
        macd_result = macd(close)
        macd_hist = (
            (_clean(macd_result["histogram"].iloc[-1], 4)
            if len(macd_result.dropna()) > 0
            else None)
        )
        adx_result = adx(candles.dataframe, 14)
        adx_val = (_clean(adx_result["adx"].iloc[-1], 2) if len(adx_result.dropna()) > 0 else None)
        stoch = stochastic(candles.dataframe)
        stoch_k = (_clean(stoch["k"].iloc[-1], 4) if len(stoch.dropna()) > 0 else None)
        bb = bollinger(close, 20, 2.0)
        bb_upper = (_clean(bb["upper"].iloc[-1], 4) if len(bb.dropna()) > 0 else None)
        bb_middle = (_clean(bb["middle"].iloc[-1], 4) if len(bb.dropna()) > 0 else None)
        bb_lower = (_clean(bb["lower"].iloc[-1], 4) if len(bb.dropna()) > 0 else None)

        pattern_result = detect_all(candles.dataframe)
        patterns = pattern_result.get("combined", []) if pattern_result else []

        return {
            "rsi": round(_clean(rsi_val, 2), 2) if rsi_val is not None else None,
            "ema20": round(_clean(ema20, 4), 4) if ema20 is not None else None,
            "ema50": round(_clean(ema50, 4), 4) if ema50 is not None else None,
            "macd_histogram": round(_clean(macd_hist, 4), 4) if macd_hist is not None else None,
            "adx": round(_clean(adx_val, 2), 2) if adx_val is not None else None,
            "stochastic_k": round(_clean(stoch_k, 4), 4) if stoch_k is not None else None,
            "bollinger_bands": {
                "upper": round(_clean(bb_upper, 4), 4) if bb_upper is not None else None,
                "middle": round(_clean(bb_middle, 4), 4) if bb_middle is not None else None,
                "lower": round(_clean(bb_lower, 4), 4) if bb_lower is not None else None,
            },
            "patterns": [
                {"name": p.get("name"), "direction": p.get("direction")}
                for p in patterns[:8]
            ],
            "volume": market_data.get("volume"),
        }

    async def _evaluate_trend_volume(
        self, instrument: Instrument, timeframe: str, market_data: dict[str, Any]
    ) -> dict[str, Any]:
        """8. Evaluate trend and volume confirmation."""
        from app.market_data.service import market_data as md_service

        candles = await md_service.candles(instrument, timeframe=timeframe, limit=100)
        if candles.dataframe.empty:
            return {"trend": "sideways", "volume": "normal", "relative_volume": None}

        close = candles.dataframe["close"].astype(float)
        volume = candles.dataframe["volume"].astype(float)

        adx_result = adx(candles.dataframe, 14)
        adx_val = (_clean(adx_result["adx"].iloc[-1], 2) if len(adx_result.dropna()) > 0 else 0)

        if adx_val > 25:
            trend = "strong"
        elif adx_val > 20:
            trend = "moderate"
        else:
            trend = "sideways"

        avg_volume = volume.mean()
        current_volume = volume.iloc[-1]
        relative_volume = current_volume / avg_volume if avg_volume > 0 else 1.0

        if relative_volume > 1.5:
            vol_status = "high"
        elif relative_volume < 0.7:
            vol_status = "low"
        else:
            vol_status = "normal"

        return {
            "trend": trend,
            "adx": round(adx_val, 2),
            "volume_status": vol_status,
            "relative_volume": round(relative_volume, 3),
        }

    async def _analyze_news_sentiment(
        self, news_sentiment: dict[str, Any] | None, instrument: Instrument, timeframe: str
    ) -> dict[str, Any]:
        """9. Check news and sentiment evidence."""
        if news_sentiment is not None:
            return news_sentiment

        from app.services.news import sentiment_summary

        try:
            summary = await sentiment_summary(self.session, instrument.id)
            return {
                "sentiment_label": summary.get("label", "neutral"),
                "sentiment_score": summary.get("score", 0.0),
                "sample_size": summary.get("sample_size", 0),
                "headlines": [item["headline"] for item in summary.get("items", [])[:3]],
            }
        except Exception as exc:
            logger.warning("News sentiment failed: %s", exc)
            return {
                "sentiment_label": "neutral",
                "sentiment_score": 0.0,
                "sample_size": 0,
                "headlines": [],
            }

    async def _identify_conflicts(
        self,
        agent_outputs: dict[str, Any],
        indicators_analysis: dict[str, Any],
        trend_volume: dict[str, Any],
        news_analysis: dict[str, Any],
    ) -> dict[str, Any]:
        """10. Identify conflicting evidence."""
        conflicts: list[str] = []
        agreements: list[str] = []

        # Only agents that state a direction can disagree. Counting the data
        # agents as HOLD made every BUY a "disagreement" that blocked the trade.
        directions = {
            (output.get("signal") or {}).get("direction")
            for output in agent_outputs.values()
            if isinstance(output, dict)
        } - {None}

        if len(directions) > 1:
            conflicts.append("agent_direction_disagreement")
        else:
            agreed = next(iter(directions)) if directions else "HOLD"
            agreements.append(f"all_agents_aligned_on_{agreed}")

        rsi = indicators_analysis.get("rsi")
        if rsi is not None:
            # ``trend_volume`` reports strength (strong/moderate/sideways), not
            # direction, so it must not be compared to bullish/bearish.
            if rsi > 70 and directions and "BUY" in directions:
                conflicts.append("rsi_overbought_for_long")
            elif rsi < 30 and directions and "SELL" in directions:
                conflicts.append("rsi_oversold_for_short")
            elif rsi > 70:
                agreements.append("rsi_overbought")
            elif rsi < 30:
                agreements.append("rsi_oversold")

        sentiment_label = str(news_analysis.get("sentiment_label", "neutral")).lower()
        implied_direction = {
            "bullish": "BUY",
            "positive": "BUY",
            "bearish": "SELL",
            "negative": "SELL",
        }.get(sentiment_label)
        if implied_direction and directions and implied_direction not in directions:
            conflicts.append("news_sentiment_contradicts_agent_direction")

        return {
            "conflicts": conflicts,
            "agreements": agreements,
            "direction_agreement": len(directions) <= 1 if directions else True,
        }

    async def _calculate_strategy_stats(
        self, strategy_slug: str | None, instrument_id: int | None
    ) -> dict[str, Any]:
        """11. Calculate historical strategy statistics."""
        from app.models.entities import JudgeStrategyHealth, Trade

        if strategy_slug is None:
            return {
                "total_trades": 0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "expectancy": 0.0,
                "max_drawdown": 0.0,
                "consecutive_losses": 0,
            }

        stmt = select(JudgeStrategyHealth).where(
            JudgeStrategyHealth.strategy_slug == strategy_slug
        )
        result = await self.session.scalar(stmt)
        if result is not None:
            return {
                "total_trades": result.total_trades or 0,
                "win_rate": result.win_rate or 0.0,
                "profit_factor": result.profit_factor or 0.0,
                "expectancy": result.expectancy or 0.0,
                "max_drawdown": result.max_drawdown or 0.0,
                "consecutive_losses": result.consecutive_losses or 0,
            }

        stmt = (
            select(Trade)
            .where(Trade.strategy == strategy_slug)  # type: ignore[attr-defined]
            .where(Trade.is_simulated == True)
        )
        result = await self.session.scalars(stmt)
        trades = result.all()

        winning = sum(1 for t in trades if t.pnl and t.pnl > 0)
        losing = sum(1 for t in trades if t.pnl and t.pnl < 0)
        total = len(trades)

        if total == 0:
            return {
                "total_trades": 0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "expectancy": 0.0,
                "max_drawdown": 0.0,
                "consecutive_losses": 0,
            }

        total_winning_pnl = sum(t.pnl for t in trades if t.pnl and t.pnl > 0)
        total_losing_pnl = abs(sum(t.pnl for t in trades if t.pnl and t.pnl < 0))

        profit_factor = total_winning_pnl / total_losing_pnl if total_losing_pnl > 0 else 0.0
        expectancy = (
            (winning / total * (total_winning_pnl / winning if winning > 0 else 0))
            - (losing / total * (total_losing_pnl / losing if losing > 0 else 0))
        )

        ordered = sorted(
            trades,
            key=lambda t: t.closed_at.timestamp() if t.closed_at else float("inf"),
        )
        equity = 0.0
        peak = 0.0
        max_dd = 0.0
        for trade in ordered:
            equity += trade.pnl or 0.0
            peak = max(peak, equity)
            max_dd = max(max_dd, peak - equity)

        return {
            "total_trades": total,
            "win_rate": round(winning / total, 3) if total > 0 else 0.0,
            "profit_factor": round(profit_factor, 3),
            "expectancy": round(expectancy, 4),
            "max_drawdown": round(max_dd, 2),
            "consecutive_losses": self._max_consecutive_losses(ordered),
        }

    @staticmethod
    def _max_consecutive_losses(trades) -> int:
        """Calculate max consecutive losses from a trade list."""
        if not trades:
            return 0

        max_streak = 0
        current_streak = 0

        for trade in trades:
            if trade.pnl and trade.pnl < 0:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
            else:
                current_streak = 0

        return max_streak

    # ── DECISION GENERATION ────────────────────────────────────────────────────

    async def _generate_decision(
        self,
        direction: str,
        entry_price: float,
        stop_loss: float | None,
        take_profit: float | None,
        strategy_slug: str | None,
        candidate: Any,
        agent_summary: dict[str, Any],
        market_comparison: dict[str, Any],
        indicators_analysis: dict[str, Any],
        trend_volume: dict[str, Any],
        news_analysis: dict[str, Any],
        conflicts: dict[str, Any],
        strategy_health: JudgeStrategyHealth,
        strategy_stats: dict[str, Any],
        failure_pattern: JudgeFailurePattern | None = None,
    ) -> JudgeDecision:
        """Build the Judge decision: deterministic verdict, LLM explanation only.

        The LLM can never approve or upgrade. Its verdict is merged with the
        deterministic verdict using a strictness ordering, so the final state is
        always at least as cautious as the deterministic result.
        """
        fallback = await self._deterministic_fallback(
            direction,
            entry_price,
            stop_loss,
            take_profit,
            strategy_slug,
            agent_summary,
            market_comparison,
            indicators_analysis,
            trend_volume,
            news_analysis,
            conflicts,
            strategy_health,
            strategy_stats,
        )

        facts = self._build_judge_facts(
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            strategy_slug=strategy_slug,
            agent_summary=agent_summary,
            market_comparison=market_comparison,
            indicators_analysis=indicators_analysis,
            trend_volume=trend_volume,
            news_analysis=news_analysis,
            conflicts=conflicts,
            strategy_health=strategy_health,
            strategy_stats=strategy_stats,
            historical_trades=market_comparison.get("losing_patterns", []),
        )

        llm_data: dict[str, Any] | None = None
        user_content = (
            f"FACTS:\n{facts}\n\n"
            f"DETERMINISTIC VERDICT: {fallback['decision']}\n"
            f"DETERMINISTIC REASON: {fallback['reason']}"
        )
        try:
            raw = await self._ask_judge_model(user_content)
            parsed = self._parse_judge_json(raw or "{}")
            if not parsed.get("parse_error"):
                llm_data = parsed
        except Exception as exc:  # LLM failure must never approve anything
            logger.warning("Judge LLM failed: %s", exc)

        # Strictness ordering: index grows as the verdict gets more cautious.
        strictness = {
            "APPROVED": 0,
            "WAITING": 1,
            "RE_EVALUATE": 2,
            "BLOCKED_BY_RISK": 3,
            "REJECTED": 4,
        }
        final_decision = fallback["decision"]
        if llm_data is not None:
            candidate = llm_data.get("decision")
            if candidate in strictness and strictness[candidate] > strictness[final_decision]:
                final_decision = candidate

        action_by_decision = {
            "APPROVED": "APPROVE",
            "REJECTED": "REJECT",
            "WAITING": "WAIT",
            "RE_EVALUATE": "REEVALUATE",
            "BLOCKED_BY_RISK": "BLOCK",
        }

        reason = fallback["reason"]
        confidence = float(fallback["confidence"])
        supporting = list(fallback["supporting_evidence"])
        contradicting = list(fallback["contradicting_evidence"])
        historical_match = bool(fallback["historical_failure_match"])
        if llm_data is not None:
            if isinstance(llm_data.get("reason"), str) and llm_data["reason"].strip():
                reason = llm_data["reason"]
            confidence = min(confidence, float(llm_data["confidence"]))
            supporting = list(llm_data.get("supporting_evidence") or [])
            contradicting = list(llm_data.get("contradicting_evidence") or [])
            historical_match = historical_match or bool(
                llm_data.get("historical_failure_match", False)
            )

        decision = JudgeDecision(
            decision=final_decision,
            reason=reason,
            historical_failure_match=historical_match,
            failure_pattern_id=None,
            strategy_health=strategy_health.health_classification or "HEALTHY",
            supporting_evidence=supporting,
            contradicting_evidence=contradicting,
            confidence=confidence,
            recommended_action=action_by_decision[final_decision],
            requires_risk_validation=True,
            agent_outputs_summary=agent_summary,
        )

        return self._apply_failure_pattern(decision, failure_pattern)

    async def _ask_judge_model(self, user_content: str) -> str:
        """Ask the configured model (Ollama or Claude) for the Judge JSON.

        Returns the raw JSON text; ``_parse_judge_json`` validates it either way.
        """
        provider, claude_model = await judge_model_choice(self.session)
        if provider == "claude":
            from app.ai.claude_cli import claude_cli

            started = datetime.now(timezone.utc)
            try:
                result = await claude_cli.structured(
                    system=JUDGE_SYSTEM_PROMPT,
                    prompt=user_content,
                    schema=JUDGE_OUTPUT_SCHEMA,
                    model=claude_model,
                )
            except Exception as exc:
                await _log_claude_call(claude_model, started, error=str(exc))
                raise
            await _log_claude_call(
                result.model,
                started,
                duration_ms=result.duration_ms,
                output_tokens=result.output_tokens,
                input_tokens=result.input_tokens,
            )
            return json.dumps(result.output)

        from app.ai.ollama import ollama_client

        result = await ollama_client.chat(
            [
                {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            # Structured output, no hidden reasoning: thinking mode spent the
            # whole token budget on reasoning and returned empty content.
            mode="FAST",
            json_mode=True,
            num_predict=JUDGE_LLM_MAX_TOKENS,
            timeout_s=JUDGE_LLM_TIMEOUT_S,
        )
        return result.content or "{}"

    def _parse_judge_json(self, json_str: str) -> dict[str, Any]:
        """Parse and strictly validate the Judge's JSON output.

        Anything missing, malformed or out of range fails closed: the returned
        decision is never APPROVED and ``parse_error`` is set so callers can see
        the failure.
        """

        def fail(reason: str) -> dict[str, Any]:
            logger.error("Judge JSON rejected: %s", reason)
            return {
                "decision": "WAITING",
                "reason": f"Judge output rejected: {reason}",
                "confidence": 0.0,
                "historical_failure_match": False,
                "supporting_evidence": [],
                "contradicting_evidence": [],
                "recommended_action": "WAIT",
                "requires_risk_validation": True,
                "parse_error": True,
            }

        try:
            data = json.loads(json_str)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            return fail(f"invalid JSON: {exc}")

        if not isinstance(data, dict):
            return fail("top-level value is not an object")

        required = (
            "decision",
            "reason",
            "confidence",
            "supporting_evidence",
            "contradicting_evidence",
        )
        missing = [
            field
            for field in required
            if field not in data or data[field] in (None, "")
        ]
        if missing:
            return fail(f"missing required fields: {', '.join(missing)}")

        if data["decision"] not in VALID_DECISION_STATES:
            return fail(f"unknown decision {data['decision']!r}")

        confidence = data["confidence"]
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not 0.0 <= float(confidence) <= 1.0
        ):
            return fail("confidence must be a number in [0, 1]")

        if not isinstance(data["reason"], str) or not data["reason"].strip():
            return fail("reason must be a non-empty string")

        for field in ("supporting_evidence", "contradicting_evidence"):
            if not isinstance(data[field], list):
                return fail(f"{field} must be a list")

        action = data.get("recommended_action", "WAIT")
        if action not in VALID_RECOMMENDED_ACTIONS:
            action = "WAIT"

        data["confidence"] = float(confidence)
        data["recommended_action"] = action
        data["parse_error"] = False
        return data

    def _build_judge_facts(
        self,
        direction: str,
        entry_price: float,
        stop_loss: float | None,
        take_profit: float | None,
        strategy_slug: str | None,
        agent_summary: dict[str, Any],
        market_comparison: dict[str, Any],
        indicators_analysis: dict[str, Any],
        trend_volume: dict[str, Any],
        news_analysis: dict[str, Any],
        conflicts: dict[str, Any],
        strategy_health: JudgeStrategyHealth,
        strategy_stats: dict[str, Any],
        historical_trades: list[dict[str, Any]],
    ) -> str:
        """Build the facts string for the Judge LLM prompt."""
        parts = [
            "TRADING SIGNAL EVALUATION",
            "",
            f"DIRECTION: {direction}",
            f"ENTRY PRICE: {entry_price}",
        ]

        if stop_loss is not None:
            parts.append(f"STOP LOSS: {stop_loss}")
        if take_profit is not None:
            parts.append(f"TAKE PROFIT: {take_profit}")

        parts.extend(
            [
                "",
                f"STRATEGY: {strategy_slug or 'unspecified'}",
                "",
                "AGENT SUMMARY:",
                f"  - Total agents: {agent_summary.get('total_agents', 0)}",
                f"  - FAST agents: {agent_summary.get('agent_count_by_mode', {}).get('FAST', 0)}",
                f"  - DEEP agents: {agent_summary.get('agent_count_by_mode', {}).get('DEEP', 0)}",
                f"  - Direction distribution: {agent_summary.get('directions', {})}",
                f"  - Confidence range: ["
                f"{agent_summary.get('confidence_range', {}).get('min', 'N/A')}, "
                f"{agent_summary.get('confidence_range', {}).get('max', 'N/A')}]",
                "",
                "MARKET CONDITIONS:",
                f"  - Trend: {trend_volume.get('trend', 'unknown')}",
                f"  - ADX: {trend_volume.get('adx', 'N/A')}",
                f"  - Volume status: {trend_volume.get('volume_status', 'unknown')}",
                f"  - Relative volume: {trend_volume.get('relative_volume', 'N/A')}",
                "",
                "INDICATOR ANALYSIS:",
                f"  - RSI: {indicators_analysis.get('rsi', 'N/A')}",
                f"  - Stochastic K: {indicators_analysis.get('stochastic_k', 'N/A')}",
                f"  - Patterns detected: {len(indicators_analysis.get('patterns', []))}",
                f"  - Bollinger Bands: analysis completed",
                "",
                "NEWS & SENTIMENT:",
                f"  - Sentiment: {news_analysis.get('sentiment_label', 'neutral')}",
                f"  - Sentiment score: {news_analysis.get('sentiment_score', 'N/A')}",
                f"  - Sample size: {news_analysis.get('sample_size', 0)}",
                "",
                "CONFLICTING EVIDENCE:",
                f"  - Conflicts: {conflicts.get('conflicts', [])}",
                f"  - Agreements: {conflicts.get('agreements', [])}",
                f"  - Direction agreement: {conflicts.get('direction_agreement', False)}",
                "",
                "STRATEGY PERFORMANCE:",
                f"  - Health: {strategy_health.health_classification or 'HEALTHY'}",
                f"  - Total trades: {strategy_stats.get('total_trades', 0)}",
                f"  - Win rate: {strategy_stats.get('win_rate', 'N/A')}",
                f"  - Profit factor: {strategy_stats.get('profit_factor', 'N/A')}",
                f"  - Max drawdown: {strategy_stats.get('max_drawdown', 'N/A')}",
                f"  - Consecutive losses: {strategy_stats.get('consecutive_losses', 'N/A')}",
                "",
                "HISTORICAL LOSING PATTERNS:",
                f"  - Losing trade count: {len(historical_trades)}",
            ]
        )

        return "\n".join(parts)

    async def _deterministic_fallback(
        self,
        direction: str,
        entry_price: float,
        stop_loss: float | None,
        take_profit: float | None,
        strategy_slug: str | None,
        agent_summary: dict[str, Any],
        market_comparison: dict[str, Any],
        indicators_analysis: dict[str, Any],
        trend_volume: dict[str, Any],
        news_analysis: dict[str, Any],
        conflicts: dict[str, Any],
        strategy_health: JudgeStrategyHealth,
        strategy_stats: dict[str, Any],
    ) -> dict[str, Any]:
        """Fallback deterministic decision when LLM is unavailable."""

        reasons: list[str] = []
        decision = "WAITING"
        confidence = 0.0

        if stop_loss is None:
            reasons.append("A valid stop-loss is required before any order is approved.")
            decision = "REJECTED"
            confidence = 0.3
        elif direction == "BUY" and stop_loss >= entry_price:
            reasons.append("Stop-loss must be below the entry price for a long position.")
            decision = "REJECTED"
            confidence = 0.4

        if decision != "REJECTED" and take_profit is not None and stop_loss is not None:
            risk_per_unit = abs(entry_price - stop_loss)
            risk_reward = (
                abs(take_profit - entry_price) / risk_per_unit
                if risk_per_unit > 0
                else 0.0
            )
            if risk_reward < 1.0:
                reasons.append(f"Risk/reward ratio {risk_reward:.2f} is below minimum 1.0.")
                decision = "REJECTED"
                confidence = max(confidence, 0.3)

        total_trades = int(strategy_stats.get("total_trades", 0) or 0)
        win_rate = strategy_stats.get("win_rate", 0.0) or 0.0
        if total_trades >= 5 and win_rate < 0.4 and decision != "REJECTED":
            reasons.append(f"Strategy win rate {win_rate:.1%} is below acceptable threshold.")
            decision = "WAITING"
            confidence = max(confidence, 0.3)

        if conflicts.get("conflicts") and decision != "REJECTED":
            reasons.append("Conflicting evidence: " + ", ".join(conflicts["conflicts"][:3]))
            decision = "WAITING"
            confidence = max(confidence, 0.4)

        trend = trend_volume.get("trend", "sideways")
        if direction == "BUY" and trend == "bearish" and decision != "REJECTED":
            reasons.append("Trend is bearish but signal is bullish - requires waiting.")
            decision = "WAITING"
            confidence = max(confidence, 0.3)

        if decision == "WAITING" and not reasons:
            decision = "APPROVED"
            confidence = 0.5

        return {
            "decision": decision,
            "reason": "; ".join(reasons) if reasons else "Deterministic evaluation completed",
            "historical_failure_match": False,
            "supporting_evidence": [],
            "contradicting_evidence": conflicts.get("conflicts", []),
            "confidence": round(confidence, 3),
            "recommended_action": (
                "WAIT" if decision in ("WAITING", "REJECTED") else "APPROVE"
            ),
            "requires_risk_validation": True,
            "parse_error": False,
        }

    # ── ORDER GATE (deterministic, LLM-free) ───────────────────────────────────

    async def evaluate_order(
        self,
        *,
        instrument: Instrument,
        direction: str,
        entry_price: float,
        quantity: float | None,
        stop_loss: float | None,
        take_profit: float | None,
        strategy_slug: str | None,
        agent_outputs: dict[str, Any] | None = None,
        news_sentiment: dict[str, Any] | None = None,
        signal_id: int | None = None,
        timeframe: str = "1d",
    ) -> JudgeDecision:
        """Deterministic order gate used by every signal-driven order path.

        This path never calls an LLM. The Judge computes a deterministic verdict,
        then the risk engine has final authority. Either side can reject; neither
        can upgrade the other. On any unexpected error the caller must fail closed.
        """
        if direction not in ("BUY", "SELL"):
            raise ValueError(f"Unsupported direction: {direction}")

        agent_summary = await self._summarize_agent_outputs(agent_outputs or {})
        strategy_stats = await self._calculate_strategy_stats(
            strategy_slug, instrument.id
        )
        strategy_health = await self._get_strategy_health(strategy_slug)
        conflicts = await self._identify_conflicts(
            agent_outputs or {},
            {},
            {"trend": "sideways"},
            news_sentiment or {},
        )

        fallback = await self._deterministic_fallback(
            direction,
            entry_price,
            stop_loss,
            take_profit,
            strategy_slug,
            agent_summary,
            {},
            {},
            {"trend": "sideways"},
            news_sentiment or {},
            conflicts,
            strategy_health,
            strategy_stats,
        )

        decision = JudgeDecision(
            signal_id=signal_id,
            instrument_id=instrument.id,
            strategy_slug=strategy_slug,
            decision=fallback["decision"],
            reason=fallback["reason"],
            historical_failure_match=False,
            failure_pattern_id=None,
            strategy_health=strategy_health.health_classification or "HEALTHY",
            supporting_evidence=fallback["supporting_evidence"],
            contradicting_evidence=fallback["contradicting_evidence"],
            confidence=fallback["confidence"],
            recommended_action=fallback["recommended_action"],
            requires_risk_validation=True,
            agent_outputs_summary=agent_summary,
        )
        failure_pattern = await self._matching_failure_pattern(
            strategy_slug, timeframe
        )
        self._apply_failure_pattern(decision, failure_pattern)

        risk = await self._submit_to_risk_engine(
            decision,
            instrument,
            direction=direction,
            entry_price=entry_price,
            quantity=quantity,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        decision.risk_approved = risk.approved
        decision.risk_reasons = risk.reasons
        if not risk.approved and decision.decision == "APPROVED":
            decision.decision = "BLOCKED_BY_RISK"
            decision.recommended_action = "BLOCK"

        await self._record_decision(decision)
        return decision

    # ── RISK ENGINE INTEGRATION ────────────────────────────────────────────────

    async def _submit_to_risk_engine(
        self,
        decision: JudgeDecision,
        instrument: Instrument,
        *,
        direction: str,
        entry_price: float,
        quantity: float | None,
        stop_loss: float | None,
        take_profit: float | None,
    ) -> RiskDecision:
        """Submit the Judge's decision to the real, deterministic risk engine.

        The risk engine keeps final authority. The Judge can only make the result
        stricter, never more permissive.
        """
        if decision.decision != "APPROVED":
            return RiskDecision(
                approved=False,
                reasons=[f"Judge decision is {decision.decision}."],
                checks={"judge_decision": decision.decision},
            )

        portfolio = await default_portfolio(self.session)
        risk = await pre_trade_check(
            self.session,
            portfolio,
            instrument,
            direction=direction,
            quantity=quantity,
            price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
        )
        if not risk.approved:
            return risk

        # Judge confidence is an extra caution gate; it can only downgrade.
        if decision.confidence is not None and decision.confidence < 0.3:
            return RiskDecision(
                approved=False,
                reasons=["Judge confidence too low for approval."],
                checks=risk.checks,
            )
        return risk

    # ── DECISION RECORDING ─────────────────────────────────────────────────────

    async def _record_decision(self, decision: JudgeDecision) -> None:
        """Record every Judge decision as a new immutable history row.

        The old code looked up by ``signal_id``; when that was NULL it matched the
        first NULL row and overwrote prior history. Always insert instead.
        """
        self.session.add(decision)
        await self.session.flush()

    # ── FAILURE PATTERNS (bounded, decayed, reversible) ────────────────────────

    async def _update_failure_pattern(
        self, strategy_slug: str | None, timeframe: str, classification: str
    ) -> JudgeFailurePattern | None:
        """Create/update a failure pattern from real closed-trade learning records.

        - fewer than 2 same-class losses: no pattern row at all
        - 2..min_sample-1: CANDIDATE only
        - >= min_sample and failure_rate >= threshold and >= strategy baseline:
          CONFIRMED (blocks later matching signals)
        - recency decay is applied to every count; a stale pattern can be demoted
        """
        if not strategy_slug or classification == "other":
            return None

        rows = list(
            await self.session.scalars(
                select(JudgeLearningRecord)
                .where(JudgeLearningRecord.strategy_slug == strategy_slug)
                .order_by(JudgeLearningRecord.created_at)
            )
        )
        class_rows = [r for r in rows if r.loss_classification == classification]
        if len(class_rows) < 2:
            return None

        now = datetime.now(timezone.utc)
        total_w = sum(decay_weight(r.created_at, now) for r in rows)
        loss_w = sum(
            decay_weight(r.created_at, now) for r in rows if (r.pnl or 0) < 0
        )
        occ_w = sum(decay_weight(r.created_at, now) for r in class_rows)
        fail_w = sum(
            decay_weight(r.created_at, now)
            for r in class_rows
            if (r.pnl or 0) < 0
        )
        if occ_w <= 0:
            return None
        baseline = loss_w / total_w if total_w else 0.0
        failure_rate = fail_w / occ_w

        if len(class_rows) < FAILURE_PATTERN_MIN_SAMPLE:
            status = "CANDIDATE"
        elif (
            round(occ_w, 6) >= FAILURE_PATTERN_MIN_SAMPLE
            and failure_rate >= FAILURE_PATTERN_THRESHOLD
            and failure_rate >= baseline
        ):
            status = "CONFIRMED"
        else:
            status = "CANDIDATE"

        consecutive = 0
        for row in sorted(
            class_rows,
            key=lambda r: r.created_at.timestamp() if r.created_at else 0.0,
            reverse=True,
        ):
            if (row.pnl or 0) < 0:
                consecutive += 1
            else:
                break

        pattern = await self.session.scalar(
            select(JudgeFailurePattern).where(
                JudgeFailurePattern.strategy_slug == strategy_slug,
                JudgeFailurePattern.timeframe == timeframe,
                JudgeFailurePattern.pattern_name == classification,
            )
        )
        if pattern is None:
            pattern = JudgeFailurePattern(
                strategy_slug=strategy_slug,
                timeframe=timeframe,
                pattern_name=classification,
                min_sample_size=FAILURE_PATTERN_MIN_SAMPLE,
                failure_threshold=FAILURE_PATTERN_THRESHOLD,
            )
            self.session.add(pattern)

        pattern.total_occurrences = len(class_rows)
        pattern.total_failures = sum(
            1 for row in class_rows if (row.pnl or 0) < 0
        )
        pattern.failure_rate = round(failure_rate, 4)
        pattern.consecutive_failures = consecutive
        pattern.suspension_status = status
        pattern.match_score = round(failure_rate, 4)
        pattern.last_triggered_at = now
        pattern.associated_indicators = {
            "baseline_loss_rate": round(baseline, 4),
            "decay_half_life_days": FAILURE_PATTERN_DECAY_HALF_LIFE_DAYS,
            "effective_occurrences": round(occ_w, 3),
            "effective_losses": round(fail_w, 3),
        }
        await self.session.flush()
        return pattern

    async def _matching_failure_pattern(
        self, strategy_slug: str | None, timeframe: str = "1d"
    ) -> JudgeFailurePattern | None:
        """Return a still-valid confirmed pattern, applying decay at read time.

        A confirmed pattern whose decayed sample/rate falls below the bounds is
        demoted to CANDIDATE (reversible) and no longer blocks signals.
        """
        if not strategy_slug:
            return None
        patterns = list(
            await self.session.scalars(
                select(JudgeFailurePattern).where(
                    JudgeFailurePattern.strategy_slug == strategy_slug,
                    JudgeFailurePattern.timeframe == timeframe,
                    JudgeFailurePattern.suspension_status.in_(
                        ("CONFIRMED", "SUSPENDED", "CAUTION")
                    ),
                )
            )
        )
        if not patterns:
            return None

        rows = list(
            await self.session.scalars(
                select(JudgeLearningRecord).where(
                    JudgeLearningRecord.strategy_slug == strategy_slug
                )
            )
        )
        now = datetime.now(timezone.utc)
        total_w = sum(decay_weight(r.created_at, now) for r in rows)
        loss_w = sum(
            decay_weight(r.created_at, now) for r in rows if (r.pnl or 0) < 0
        )
        baseline = loss_w / total_w if total_w else 0.0

        for pattern in patterns:
            class_rows = [
                r
                for r in rows
                if r.loss_classification == pattern.pattern_name
            ]
            occ_w = sum(decay_weight(r.created_at, now) for r in class_rows)
            fail_w = sum(
                decay_weight(r.created_at, now)
                for r in class_rows
                if (r.pnl or 0) < 0
            )
            rate = fail_w / occ_w if occ_w else 0.0
            still_valid = (
                round(occ_w, 6)
                >= (pattern.min_sample_size or FAILURE_PATTERN_MIN_SAMPLE)
                and rate >= (pattern.failure_threshold or FAILURE_PATTERN_THRESHOLD)
                and rate >= baseline
            )
            if still_valid:
                pattern.failure_rate = round(rate, 4)
                pattern.match_score = round(rate, 4)
                await self.session.flush()
                return pattern
            pattern.suspension_status = "CANDIDATE"
        await self.session.flush()
        return None

    @staticmethod
    def _apply_failure_pattern(
        decision: JudgeDecision, pattern: JudgeFailurePattern | None
    ) -> JudgeDecision:
        if pattern is None:
            return decision
        decision.historical_failure_match = True
        decision.failure_pattern_id = pattern.id
        target = (
            "REJECTED"
            if (pattern.consecutive_failures or 0) >= 3
            or (pattern.failure_rate or 0.0) >= 0.8
            else "WAITING"
        )
        if DECISION_STRICTNESS[target] > DECISION_STRICTNESS.get(
            decision.decision, 0
        ):
            decision.decision = target
            decision.recommended_action = (
                "REJECT" if target == "REJECTED" else "WAIT"
            )
            decision.reason = (
                decision.reason
                + f" | confirmed failure pattern: {pattern.pattern_name}"
            ).strip(" |")
        return decision

    # ── LOSS ANALYSIS ──────────────────────────────────────────────────────────

    async def record_trade_loss_analysis(
        self,
        trade_id: int,
        direction: str,
        entry_price: float,
        exit_price: float,
        pnl: float,
        strategy_slug: str | None,
        trade_notes: str = "",
        entry_indicators: dict[str, Any] | None = None,
        exit_indicators: dict[str, Any] | None = None,
        loss_classification: str | None = None,
        timeframe: str = "1d",
    ) -> TradeLossAnalysis:
        """Record post-trade loss analysis and update bounded learning state.

        This closes the loop: every analysed trade writes a learning record, updates
        strategy health, and updates failure patterns. It never edits risk limits or
        position sizing.
        """
        if loss_classification not in LOSS_CLASSIFICATIONS:
            loss_classification = self._classify_loss(
                pnl, entry_price, exit_price, direction, strategy_slug or ""
            )
        if loss_classification not in LOSS_CLASSIFICATIONS:
            loss_classification = "other"

        analysis = TradeLossAnalysis(
            trade_id=trade_id,
            entry_price=entry_price,
            exit_price=exit_price,
            direction=direction,
            realized_pnl=pnl,
            strategy_slug=strategy_slug,
            timeframe=timeframe,
            entry_indicators=entry_indicators or {},
            exit_indicators=exit_indicators or {},
            entry_candlestick_pattern="",
            exit_candlestick_pattern="",
            entry_chart_pattern="",
            exit_chart_pattern="",
            volume_condition="normal",
            trend_condition="sideways",
            volatility_at_entry=0.0,
            news_headline="",
            news_sentiment="neutral",
            judge_decision="",
            judge_reason_summary="",
            risk_approved=False,
            risk_reasons=[],
            loss_classification=loss_classification,
            classification_confidence=0.5,
        )
        self.session.add(analysis)

        # REAL losses drive the pattern database; nothing is fabricated here.
        issues: list[str] = []

        learning = JudgeLearningRecord(
            trade_id=trade_id,
            direction=direction,
            entry_price=entry_price,
            exit_price=exit_price,
            pnl=pnl,
            strategy_slug=strategy_slug,
            timeframe=timeframe,
            judge_decision="",
            loss_classification=loss_classification,
            risk_approved=False,
            risk_reasons=[],
            identified_issues=issues,
        )
        self.session.add(learning)

        if strategy_slug:
            health = await self.session.scalar(
                select(JudgeStrategyHealth).where(
                    JudgeStrategyHealth.strategy_slug == strategy_slug
                )
            )
            if health is None:
                health = JudgeStrategyHealth(strategy_slug=strategy_slug)
                self.session.add(health)
                await self.session.flush()

            health.total_trades = (health.total_trades or 0) + 1
            if pnl < 0:
                health.losing_trades = (health.losing_trades or 0) + 1
                health.consecutive_losses = (health.consecutive_losses or 0) + 1
            else:
                health.winning_trades = (health.winning_trades or 0) + 1
                health.consecutive_losses = 0
            health.win_rate = (
                (health.winning_trades or 0) / health.total_trades
                if health.total_trades
                else 0.0
            )

            # Bounded state machine; SUSPENDED is sticky and can only be cleared
            # by a human, never by this loop.
            if health.health_classification != "SUSPENDED":
                if health.total_trades < 5:
                    health.health_classification = "INSUFFICIENT_DATA"
                elif (health.consecutive_losses or 0) >= 3 or health.win_rate < 0.35:
                    health.health_classification = "UNDERPERFORMING"
                elif health.win_rate < 0.5:
                    health.health_classification = "CAUTION"
                else:
                    health.health_classification = "HEALTHY"

        await self.session.flush()
        pattern = await self._update_failure_pattern(
            strategy_slug, timeframe, loss_classification
        )
        if pattern is not None:
            issues.append(
                f"failure_pattern:{pattern.pattern_name}:{pattern.suspension_status}"
            )
            learning.identified_issues = list(issues)
        await self.session.flush()
        return analysis

    @staticmethod
    def _classify_loss(
        pnl: float,
        entry_price: float,
        exit_price: float,
        direction: str,
        strategy_slug: str,
    ) -> str:
        """Classify a loss into one of the 13 declared categories.

        Deterministic and bounded: no LLM, no risk-limit changes. The caller may
        override the label, but it must still be one of LOSS_CLASSIFICATIONS.
        """
        if entry_price is None or entry_price <= 0:
            return "data_quality_problem"
        if pnl >= 0:
            return "other"

        slug = (strategy_slug or "").lower()
        price_move = abs(entry_price - (exit_price or entry_price)) / entry_price
        # Per unit, so the class does not change with the position size.
        loss_pct = price_move * 100

        if loss_pct > 8.0:
            return "unexpected_volatility"
        if "news" in slug:
            return "news_driven_movement"
        if "reversal" in slug:
            return "trend_reversal"
        if "breakout" in slug:
            return "false_breakout"
        if "support" in slug or "resistance" in slug:
            return "support_resistance_failure"
        if "momentum" in slug and loss_pct < 1.5:
            return "weak_momentum"
        if slug == "":
            return "strategy_mismatch"
        if price_move < 0.002:
            return "execution_slippage"
        if loss_pct < 0.5:
            return "stop_loss_too_tight"
        if loss_pct < 1.0:
            return "insufficient_volume"
        return "poor_entry_timing"