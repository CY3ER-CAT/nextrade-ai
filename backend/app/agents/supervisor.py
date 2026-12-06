from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.context import AnalysisContext
from app.agents.runtime import BaseAgent, runtime
from app.agents.specialists import SPECIALISTS
from app.ai.ollama import ollama_client
from app.core.logging import get_logger
from app.market_data.service import market_data
from app.models.entities import (
    Instrument,
    Portfolio,
    RiskEvaluation,
    Signal,
    SignalValidation,
    Strategy,
    StrategyVersion,
)
from app.patterns.engine import detect_all
from app.risk.engine import RiskDecision
from app.signals.validator import ValidationOutcome

logger = get_logger(__name__)

PIPELINE_AGENTS = ["A02", "A03", "A04", "A05", "A06", "A07", "A08", "A09", "A10", "A11", "A12", "A13", "A14", "A16", "A20"]


def _compact(value: Any, limit: int = 1200) -> str:
    text = json.dumps(value, default=str, separators=(",", ":"))
    return text if len(text) <= limit else text[: limit - 3] + "..."


class SupervisorAgent(BaseAgent):
    id = "A01"
    name = "Central Supervisor"
    mode = "DEEP"

    async def execute(self, task_type: str, context: AnalysisContext) -> dict[str, Any]:
        if task_type == "market_analysis":
            return await self._pipeline(context)
        return {"message": "No supervisor workflow registered for this task."}

    async def _pipeline(self, context: AnalysisContext) -> dict[str, Any]:
        agent_map = {agent.id: agent for agent in SPECIALISTS}
        results: dict[str, Any] = {}
        for agent_id in PIPELINE_AGENTS:
            agent = agent_map[agent_id]
            output = await runtime.run(context.session, agent, self._task_name(agent_id), context)
            results[agent_id] = output
            if output.get("error"):
                logger.warning("Pipeline continuing after %s error", agent_id)

        if not context.analysis:
            context.analysis = {}
        best = None
        if context.candidates:
            best = sorted(context.candidates, key=lambda item: item.confidence, reverse=True)[0]
        signal_id = await self._persist_signal(context, best)
        context.signal_id = signal_id

        explanation = await self._explain(context, best)
        return {
            "symbol": context.instrument.symbol,
            "name": context.instrument.name,
            "asset_class": context.instrument.asset_class,
            "timeframe": context.timeframe,
            "as_of": datetime.now(timezone.utc).isoformat(),
            "data_source": context.frame.source,
            "is_demo": context.frame.is_demo,
            "quote": context.quote.as_dict() if context.quote else None,
            "trend": context.analysis.get("trend", {}),
            "indicators": context.analysis.get("summary", {}),
            "patterns": {
                "candlestick": results.get("A05", {}).get("patterns", []),
                "chart": results.get("A06", {}).get("patterns", []),
            },
            "price_action": results.get("A04", {}),
            "volume": results.get("A07", {}),
            "news": results.get("A09", {}),
            "sentiment": results.get("A10", {}),
            "strategies": results.get("A11", {}),
            "validation": context.validation.as_dict() if context.validation else None,
            "risk": context.risk.as_dict() if context.risk else None,
            "exit_plan": results.get("A16", {}),
            "monitoring": results.get("A20", {}),
            "signal": {
                "id": signal_id,
                "direction": best.direction if best else "HOLD",
                "strategy": best.strategy if best else None,
                "entry": best.entry_price if best else None,
                "stop_loss": best.stop_loss if best else None,
                "take_profit": best.take_profit if best else None,
                "confidence": best.confidence if best else 0.0,
                "status": context.validation.status if context.validation else "inconclusive",
            },
            "explanation": explanation,
            "agent_outputs": results,
            "disclaimer": (
                "Analysis is generated from observed market data and deterministic rules. "
                "It is not a prediction, guarantee, or investment recommendation. "
                "All trades are simulated."
            ),
        }

    def _task_name(self, agent_id: str) -> str:
        return {
            "A02": "quote_scan",
            "A03": "indicator_suite",
            "A04": "price_action_scan",
            "A05": "candlestick_scan",
            "A06": "chart_pattern_scan",
            "A07": "volume_analysis",
            "A08": "trend_classification",
            "A09": "news_brief",
            "A10": "sentiment_score",
            "A11": "strategy_evaluation",
            "A12": "signal_validation",
            "A13": "risk_evaluation",
            "A14": "portfolio_snapshot",
            "A16": "exit_planning",
            "A20": "data_health_check",
        }.get(agent_id, "analysis")

    async def _persist_signal(self, context: AnalysisContext, best: Any) -> int | None:
        if best is None:
            return None
        strategy = await context.session.scalar(select(Strategy).where(Strategy.slug == best.strategy_slug))
        version = None
        if strategy is not None:
            version = await context.session.scalar(
                select(StrategyVersion)
                .where(StrategyVersion.strategy_id == strategy.id)
                .order_by(StrategyVersion.version.desc())
                .limit(1)
            )
        timeframe = context.timeframe
        patterns = detect_all(context.frame.dataframe)
        signal = Signal(
            instrument_id=context.instrument.id,
            strategy_version_id=version.id if version else None,
            direction=best.direction,
            timeframe=timeframe,
            entry_price=best.entry_price,
            stop_loss=best.stop_loss,
            take_profit=best.take_profit,
            risk_reward=best.risk_reward,
            confidence=best.confidence,
            rationale="; ".join(best.reasons),
            indicators=best.indicators,
            patterns=[
                {"name": item["name"], "direction": item["direction"], "type": item["type"]}
                for item in patterns["combined"]
            ],
            news_context=(context.sentiment or {}).get("label", "neutral"),
            status=(context.validation.status if context.validation else "inconclusive"),
            data_timestamp=datetime.now(timezone.utc),
            is_demo=context.frame.is_demo,
        )
        context.session.add(signal)
        await context.session.flush()

        if context.validation:
            for name, value in context.validation.checks.items():
                context.session.add(
                    SignalValidation(
                        signal_id=signal.id,
                        validator=name,
                        status="agree" if str(value) in {"bullish", "bearish"} else "neutral",
                        score=context.validation.score,
                        reasons=[f"{name}: {value}"],
                    )
                )
            context.session.add(
                SignalValidation(
                    signal_id=signal.id,
                    validator="cross_agent",
                    status=context.validation.status,
                    score=context.validation.score,
                    reasons=context.validation.reasons,
                )
            )

        if context.risk:
            context.session.add(
                RiskEvaluation(
                    signal_id=signal.id,
                    approved=context.risk.approved,
                    reasons=context.risk.reasons,
                    position_size=context.risk.suggested_quantity,
                    risk_amount=context.risk.risk_amount,
                    metrics=context.risk.checks,
                )
            )
        await context.session.commit()
        return signal.id

    async def _explain(self, context: AnalysisContext, best: Any) -> str:
        quote = context.quote
        summary = context.analysis.get("summary", {})
        trend = context.analysis.get("trend", {})
        patterns = detect_all(context.frame.dataframe)
        validation = context.validation
        risk = context.risk
        facts = {
            "symbol": context.instrument.symbol,
            "timeframe": context.timeframe,
            "price": quote.price if quote else summary.get("close"),
            "change_pct": round(quote.change_pct, 2) if quote else None,
            "source": context.frame.source,
            "trend": trend,
            "rsi": summary.get("rsi"),
            "macd_histogram": summary.get("macd_histogram"),
            "adx": summary.get("adx"),
            "relative_volume": summary.get("relative_volume"),
            "patterns": [item["name"] for item in patterns["combined"][:6]],
            "sentiment": context.sentiment,
            "candidates": [
                {
                    "strategy": item.strategy,
                    "direction": item.direction,
                    "confidence": item.confidence,
                    "reasons": item.reasons[:3],
                }
                for item in sorted(context.candidates, key=lambda item: item.confidence, reverse=True)[:3]
            ],
            "validation": validation.as_dict() if validation else None,
            "risk": risk.as_dict() if risk else None,
        }
        prompt = (
            "You are NEXTRADE AI, a cautious market analyst. Using ONLY these computed facts, "
            "write a concise 5-7 sentence analysis. State the observed data, what the evidence "
            "suggests, the main conflicting evidence, and what would invalidate the setup. "
            "Never claim certainty or a guaranteed outcome. Say explicitly that this is not "
            "investment advice and that orders are simulated.\n\nFACTS:\n" + _compact(facts, 3500)
        )
        try:
            if not context.deep:
                # FAST mode: a single editorial pass without the extended reasoning
                # budget, so the interactive endpoint stays responsive.
                quick = await ollama_client.chat(
                    [
                        {"role": "system", "content": "You are a factual, skeptical financial analysis supervisor."},
                        {"role": "user", "content": prompt},
                    ],
                    mode="FAST",
                    num_predict=280,
                    temperature=0.2,
                    timeout_s=25,
                )
                if quick.content:
                    return quick.content
                return self._fallback_explanation(context, best)
            result = await ollama_client.chat(
                [
                    {"role": "system", "content": "You are a factual, skeptical financial analysis supervisor."},
                    {"role": "user", "content": prompt},
                ],
                mode="DEEP",
                num_predict=1024,
                timeout_s=90,
                allow_deep_retry=False,
            )
            if result.content:
                return result.content
            if result.thinking and not result.content:
                logger.info(
                    "DEEP reasoning filled the %s-token cap; synthesising final answer from the reasoning trace.",
                    result.eval_count,
                )
                synthesis = await ollama_client.chat(
                    [
                        {
                            "role": "system",
                            "content": (
                                "You are a concise financial editor. Use the internal notes only as "
                                "private reasoning. Do not reveal or quote them. Write the final answer."
                            ),
                        },
                        {
                            "role": "user",
                            "content": (
                                "FACTS:\n"
                                + _compact(facts, 3000)
                                + "\n\nPRIVATE INTERNAL NOTES (do not quote):\n"
                                + result.thinking[-2600:]
                                + "\n\nWrite a 5-7 sentence analysis using only the facts. State the "
                                "observed data, what the evidence suggests, the main conflicting "
                                "evidence, and what would invalidate it. End by saying this is not "
                                "investment advice and execution is simulated."
                            ),
                        },
                    ],
                    mode="FAST",
                    num_predict=240,
                    temperature=0.2,
                    timeout_s=30,
                )
                if synthesis.content:
                    return synthesis.content
        except Exception as exc:
            logger.warning("Supervisor explanation fallback: %s", exc)
        return self._fallback_explanation(context, best)

    def _fallback_explanation(self, context: AnalysisContext, best: Any) -> str:
        trend = context.analysis.get("trend", {}).get("label", "unclear")
        summary = context.analysis.get("summary", {})
        price = context.quote.price if context.quote else summary.get("close")
        parts = [
            f"{context.instrument.symbol} is trading near {price} on the {context.timeframe} timeframe.",
            f"The dominant structure is {trend.lower()} with RSI at {summary.get('rsi')} and "
            f"ADX at {summary.get('adx')}.",
        ]
        if context.sentiment:
            parts.append(
                f"Headline sentiment is {context.sentiment.get('label')} across "
                f"{context.sentiment.get('sample_size', 0)} articles."
            )
        if best is not None:
            parts.append(
                f"The strongest rule-based candidate is {best.strategy} ({best.direction}) "
                f"with an evidence score of {best.confidence}."
            )
        if context.validation:
            parts.append(
                f"Independent validation is {context.validation.status} at score "
                f"{context.validation.score}."
            )
        if context.risk:
            parts.append(
                "Risk checks " + ("passed." if context.risk.approved else "did not pass.")
            )
        parts.append(
            "This is a rules-based interpretation, not a prediction or investment advice. "
            "All execution remains simulated."
        )
        return " ".join(parts)

    async def interpret(self, session: AsyncSession, text: str) -> dict[str, Any]:
        instruments = list(await session.scalars(select(Instrument).where(Instrument.is_active.is_(True))))
        prompt = (
            "Classify the user request. Return JSON only with keys: "
            "intent (market_analysis, portfolio, signals, backtest, settings, general), "
            "symbol (ticker or null), timeframe (1m,5m,15m,30m,1h,4h,1d,1wk or null). "
            "Use only a symbol from this list: "
            + ", ".join(instrument.symbol for instrument in instruments)
            + f"\nRequest: {text[:800]}"
        )
        parsed = None
        try:
            parsed, result = await ollama_client.chat_json(
                [
                    {"role": "system", "content": "You classify requests and output strict JSON."},
                    {"role": "user", "content": prompt},
                ],
                mode="FAST",
                num_predict=96,
                timeout_s=12,
            )
            if result.truncated and not result.content:
                parsed = None
        except Exception as exc:
            logger.warning("Intent classification failed: %s", exc)
        if not isinstance(parsed, dict):
            parsed = self._keyword_intent(text, instruments)
        symbol = parsed.get("symbol")
        if symbol and symbol not in {instrument.symbol for instrument in instruments}:
            parsed["symbol"] = None
        if not parsed.get("symbol"):
            for instrument in instruments:
                if re.search(rf"\b{re.escape(instrument.symbol)}\b", text.upper()):
                    parsed["symbol"] = instrument.symbol
                    break
        if not parsed.get("timeframe"):
            parsed["timeframe"] = "1d"
        return parsed

    def _keyword_intent(self, text: str, instruments: list[Instrument]) -> dict[str, Any]:
        lowered = text.lower()
        if any(word in lowered for word in ("portfolio", "position", "p&l", "pnl", "balance")):
            intent = "portfolio"
        elif any(word in lowered for word in ("backtest", "historical test")):
            intent = "backtest"
        elif any(word in lowered for word in ("signal", "validate", "setup")):
            intent = "signals"
        elif any(word in lowered for word in ("analyse", "analyze", "analysis", "trend", "risk", "chart")):
            intent = "market_analysis"
        elif any(word in lowered for word in ("setting", "config")):
            intent = "settings"
        else:
            intent = "general"
        symbol = None
        for instrument in instruments:
            if re.search(rf"\b{re.escape(instrument.symbol)}\b", text.upper()):
                symbol = instrument.symbol
                break
        timeframe = "1d"
        for candidate in ("1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"):
            if re.search(rf"\b{candidate}\b", lowered):
                timeframe = candidate
                break
        return {"intent": intent, "symbol": symbol, "timeframe": timeframe}

    async def analyze(
        self,
        session: AsyncSession,
        symbol: str,
        timeframe: str = "1d",
        quote: bool = True,
        deep: bool = True,
    ) -> dict[str, Any]:
        instrument = await session.scalar(select(Instrument).where(Instrument.symbol == symbol.upper()))
        if instrument is None:
            raise ValueError(f"Unknown instrument: {symbol}")
        if timeframe not in {"1m", "5m", "15m", "30m", "1h", "4h", "1d", "1wk"}:
            timeframe = "1d"
        frame = await market_data.candles(instrument, timeframe=timeframe, limit=400)
        quote_obj = await market_data.quote(instrument) if quote else None
        context = AnalysisContext(
            session=session,
            instrument=instrument,
            timeframe=timeframe,
            frame=frame,
            quote=quote_obj,
            deep=deep,
        )
        return await runtime.run(session, self, "market_analysis", context)

    async def ask(self, session: AsyncSession, text: str) -> dict[str, Any]:
        interpretation = await self.interpret(session, text)
        intent = interpretation.get("intent", "general")
        symbol = interpretation.get("symbol")
        timeframe = interpretation.get("timeframe", "1d")
        if intent == "market_analysis" and symbol:
            report = await self.analyze(session, symbol, timeframe)
            return {
                "intent": intent,
                "symbol": symbol,
                "answer": report.get("explanation"),
                "report": report,
                "interpretation": interpretation,
            }
        if intent == "portfolio":
            portfolio = await session.scalar(select(Portfolio).order_by(Portfolio.id).limit(1))
            if portfolio is None:
                answer = "No paper portfolio is configured."
            else:
                answer = (
                    f"Paper portfolio equity is {portfolio.equity:,.2f} with "
                    f"{portfolio.cash:,.2f} cash, realised P&L of {portfolio.realized_pnl:,.2f}, "
                    f"and unrealised P&L of {portfolio.unrealized_pnl:,.2f}. "
                    f"Trading is {'halted' if portfolio.halted else 'active'}."
                )
            return {"intent": intent, "answer": answer, "interpretation": interpretation}
        if intent == "backtest":
            return {
                "intent": intent,
                "answer": (
                    "Open the Backtesting page and choose a strategy, instrument and period. "
                    "Backtests run against stored candles with next-bar execution and explicit fees."
                ),
                "interpretation": interpretation,
            }
        if symbol and intent in {"signals"}:
            report = await self.analyze(session, symbol, timeframe)
            return {
                "intent": intent,
                "symbol": symbol,
                "answer": report.get("explanation"),
                "report": report,
                "interpretation": interpretation,
            }
        try:
            result = await ollama_client.chat(
                [
                    {
                        "role": "system",
                        "content": (
                            "You are NEXTRADE AI. Answer briefly and factually about markets, "
                            "the local paper-trading app, or how to use the dashboard. "
                            "Never claim live trading, guaranteed returns, or invented prices. "
                            "If you do not know, say so."
                        ),
                    },
                    {"role": "user", "content": text[:1500]},
                ],
                mode="FAST",
                num_predict=160,
                temperature=0.2,
                timeout_s=15,
            )
            answer = result.content or "The local model returned no final content."
        except Exception as exc:
            answer = f"The local model is unavailable: {exc}"
        return {"intent": intent, "answer": answer, "interpretation": interpretation}


supervisor = SupervisorAgent()
