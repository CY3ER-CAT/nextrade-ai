"""Live CALL/PUT signal engine (signal-only: it never places trades).

Every tick (30 s) it:
1. resolves signals whose expiry has passed, using the close of the 1-minute
   bar that ends at the expiry time (VOID if no such bar within 30 minutes);
2. for each asset and timeframe, evaluates each newly completed candle once,
   with the same rules the backtester uses, when no signal is open for it;
3. records CALL/PUT signals. A signal becomes *shadow* (recorded and
   measured, not shown as actionable, not alerted) when its strategy is
   suspended or the AI reviewer says NO_TRADE. The AI can only veto.

Entry and exit prices both come from completed 1-minute bars of the same
feed, so outcomes are measured consistently. Quotes come from Yahoo Finance
and may differ slightly from any broker's prices.
"""
from __future__ import annotations

import asyncio
import contextlib
import re
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.binary.learning import bucket_status
from app.binary.strategies import Evaluation, completed_bars, evaluate, indicator_frame
from app.core.logging import get_logger
from app.models.entities import AuditRecord, BinarySignal, Setting

logger = get_logger(__name__)

SETTING_KEY = "binary"
TICK_SECONDS = 30
TIMEFRAME_MINUTES = {"1m": 1, "5m": 5, "15m": 15}
DEFAULT_SYMBOLS = ["EURUSD=X", "GBPUSD=X", "USDJPY=X", "AUDUSD=X", "BTC-USD", "ETH-USD"]
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9^.=\-]{1,20}$")
RESOLVE_GRACE = timedelta(seconds=70)  # let the expiry bar complete first
VOID_AFTER = timedelta(minutes=30)
MAX_ENTRY_LAG = timedelta(minutes=3)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    """SQLite returns naive datetimes; they are stored as UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


@dataclass(slots=True)
class BinaryConfig:
    enabled: bool = False
    symbols: list[str] = field(default_factory=lambda: list(DEFAULT_SYMBOLS))
    timeframes: list[str] = field(default_factory=lambda: ["5m"])
    expiry_candles: int = 1
    payout_pct: float = 85.0
    ai_review: bool = True
    ai_max_per_hour: int = 10
    alerts: bool = True

    @classmethod
    def from_dict(cls, value: Any) -> "BinaryConfig":
        data = value if isinstance(value, dict) else {}
        default = cls()
        symbols = [
            str(s).strip().upper()
            for s in (data.get("symbols") if isinstance(data.get("symbols"), list) else default.symbols)
            if SYMBOL_PATTERN.match(str(s).strip().upper())
        ][:12] or default.symbols
        stored = data.get("timeframes")
        timeframes = [t for t in (stored if isinstance(stored, list) else []) if t in TIMEFRAME_MINUTES] or default.timeframes

        def bounded(name: str, low: float, high: float, cast) -> Any:
            try:
                return cast(min(high, max(low, cast(data.get(name, getattr(default, name))))))
            except (TypeError, ValueError):
                return getattr(default, name)

        return cls(
            enabled=bool(data.get("enabled", default.enabled)),
            symbols=list(dict.fromkeys(symbols)),
            timeframes=list(dict.fromkeys(timeframes)),
            expiry_candles=bounded("expiry_candles", 1, 5, int),
            payout_pct=bounded("payout_pct", 50, 100, float),
            ai_review=bool(data.get("ai_review", default.ai_review)),
            ai_max_per_hour=bounded("ai_max_per_hour", 0, 60, int),
            alerts=bool(data.get("alerts", default.alerts)),
        )


async def load_config(session: AsyncSession) -> BinaryConfig:
    row = await session.scalar(select(Setting).where(Setting.key == SETTING_KEY))
    return BinaryConfig.from_dict(row.value if row else None)


async def save_config(session: AsyncSession, config: BinaryConfig) -> None:
    row = await session.scalar(select(Setting).where(Setting.key == SETTING_KEY))
    if row is None:
        session.add(Setting(key=SETTING_KEY, value=asdict(config)))
    else:
        row.value = asdict(config)
    await session.commit()


# ── AI review (veto only) ─────────────────────────────────────────────────────

AI_SYSTEM_PROMPT = (
    "You review short-expiry CALL/PUT signals for a cautious signal service. "
    "Answer TAKE only if the facts clearly support the direction over the expiry; "
    "otherwise answer NO_TRADE. Indicators are not predictions; prefer NO_TRADE "
    "when evidence is mixed. Respond only with JSON matching the schema."
)
AI_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["TAKE", "NO_TRADE"]},
        "reason": {"type": "string"},
    },
    "required": ["decision", "reason"],
    "additionalProperties": False,
}


async def ai_review(session: AsyncSession, symbol: str, timeframe: str, expiry_minutes: int, evaluation: Evaluation, track: str) -> tuple[str, str]:
    """Return (decision, reason). Raises on failure; the caller keeps the rule decision."""
    import json

    from app.services.judge_service import _log_claude_call, judge_model_choice

    prompt = (
        f"Signal: {evaluation.direction} {symbol}, {timeframe} candles, expires in {expiry_minutes} minutes.\n"
        f"Market regime: {evaluation.regime}. Rules fired: {evaluation.reason}.\n"
        f"Indicators: {json.dumps(evaluation.features)}.\n"
        f"Rule confidence: {evaluation.confidence:.2f}. Strategy track record: {track}."
    )
    provider, claude_model = await judge_model_choice(session)
    if provider == "claude":
        from app.ai.claude_cli import claude_cli

        started = _now()
        try:
            result = await claude_cli.structured(
                system=AI_SYSTEM_PROMPT, prompt=prompt, schema=AI_SCHEMA, model=claude_model, timeout_s=90
            )
        except Exception as exc:
            await _log_claude_call(claude_model, started, error=str(exc))
            raise
        await _log_claude_call(result.model, started, duration_ms=result.duration_ms, output_tokens=result.output_tokens, input_tokens=result.input_tokens)
        output = result.output
    else:
        from app.ai.ollama import ollama_client

        reply = await ollama_client.chat(
            [{"role": "system", "content": AI_SYSTEM_PROMPT + f" Schema: {json.dumps(AI_SCHEMA)}"}, {"role": "user", "content": prompt}],
            mode="FAST",
            json_mode=True,
            num_predict=256,
            timeout_s=60,
        )
        output = json.loads(reply.content or "{}")
    decision = output.get("decision")
    if decision not in {"TAKE", "NO_TRADE"}:
        raise ValueError(f"invalid AI decision {decision!r}")
    return decision, str(output.get("reason", ""))[:500]


# ── engine ────────────────────────────────────────────────────────────────────


class BinaryEngine:
    def __init__(self) -> None:
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self._last_bar: dict[tuple[str, str], pd.Timestamp] = {}
        self._ai_calls: deque[float] = deque()
        self.log: deque[dict[str, Any]] = deque(maxlen=200)
        self.ticks = 0
        self.last_tick_at: datetime | None = None

    # lifecycle (same pattern as the autopilot)
    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if not self.running:
            self._task = asyncio.create_task(self._loop(), name="binary-engine")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def wake(self) -> None:
        self._wake.set()

    async def _loop(self) -> None:
        from app.database.session import SessionLocal

        while True:
            try:
                async with SessionLocal() as session:
                    config = await load_config(session)
                    if not config.enabled:
                        return
                    await self.tick(session, config)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Binary engine tick failed")
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=TICK_SECONDS)

    def _note(self, kind: str, **details: Any) -> None:
        self.log.append({"time": _now().isoformat(), "kind": kind, **details})

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    async def tick(self, session: AsyncSession, config: BinaryConfig) -> dict[str, Any]:
        async with self._lock:
            resolved = await self.resolve_due(session)
            created: list[int] = []
            for symbol in config.symbols:
                for timeframe in config.timeframes:
                    try:
                        signal = await self._scan(session, config, symbol, timeframe)
                        if signal is not None:
                            created.append(signal.id)
                    except Exception as exc:
                        await session.rollback()
                        logger.warning("Binary scan %s %s failed: %s", symbol, timeframe, exc)
                        self._note("error", symbol=symbol, timeframe=timeframe, message=str(exc)[:200])
            self.ticks += 1
            self.last_tick_at = _now()
            return {"resolved": resolved, "created": created}

    # ── scanning ──────────────────────────────────────────────────────────────

    async def _candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame | None:
        from app.market_data.service import market_data

        frame = await market_data.provider.fetch_candles(symbol, timeframe=timeframe, limit=limit)
        if frame.is_demo or frame.dataframe.empty:
            return None  # never signal on simulated data
        return frame.dataframe

    def _ai_budget_ok(self, config: BinaryConfig) -> bool:
        cutoff = time.monotonic() - 3600
        while self._ai_calls and self._ai_calls[0] < cutoff:
            self._ai_calls.popleft()
        return len(self._ai_calls) < config.ai_max_per_hour

    async def _scan(self, session: AsyncSession, config: BinaryConfig, symbol: str, timeframe: str) -> BinarySignal | None:
        minutes = TIMEFRAME_MINUTES[timeframe]
        now = pd.Timestamp(_now())
        candles = await self._candles(symbol, timeframe, 300)
        if candles is None:
            self._note("skip", symbol=symbol, timeframe=timeframe, why="no live data")
            return None
        bars = completed_bars(candles, minutes, now)
        if bars.empty:
            return None
        last_bar = bars["timestamp"].iloc[-1]
        key = (symbol, timeframe)
        if self._last_bar.get(key) == last_bar:
            return None  # this candle was already evaluated
        self._last_bar[key] = last_bar
        if now - (last_bar + pd.Timedelta(minutes=minutes)) > pd.Timedelta(minutes=2 * minutes + 2):
            self._note("skip", symbol=symbol, timeframe=timeframe, why="market closed or data delayed")
            return None
        # One running signal per asset/timeframe, as in the backtest: a signal
        # stops blocking at its expiry, even before its result is recorded.
        running = await session.scalar(
            select(BinarySignal.id).where(
                BinarySignal.symbol == symbol,
                BinarySignal.timeframe == timeframe,
                BinarySignal.expiry_at > _now(),
            )
        )
        if running is not None:
            return None

        evaluation = evaluate(indicator_frame(bars))
        if evaluation.direction == "NO_TRADE":
            self._note("no_trade", symbol=symbol, timeframe=timeframe, why=evaluation.reason, regime=evaluation.regime)
            return None

        status = await bucket_status(session, symbol, timeframe, evaluation.strategy, config.payout_pct)
        shadow, shadow_reason = False, ""
        if status.status == "SUSPENDED":
            shadow, shadow_reason = True, f"strategy suspended ({status.describe()})"

        expiry_minutes = minutes * config.expiry_candles
        ai_decision, ai_reason = "", ""
        if not shadow and config.ai_review:
            if self._ai_budget_ok(config):
                self._ai_calls.append(time.monotonic())
                try:
                    ai_decision, ai_reason = await ai_review(session, symbol, timeframe, expiry_minutes, evaluation, status.describe())
                except Exception as exc:
                    ai_decision, ai_reason = "ERROR", f"AI review failed, rules decision kept: {exc}"[:500]
                if ai_decision == "NO_TRADE":
                    shadow, shadow_reason = True, "AI reviewer said no trade"
            else:
                ai_decision, ai_reason = "SKIPPED", "hourly AI review limit reached"

        # Entry: the latest completed 1-minute bar, taken after any AI delay.
        one_minute = await self._candles(symbol, "1m", 30)
        if one_minute is None:
            return None
        one_minute = completed_bars(one_minute, 1, pd.Timestamp(_now()))
        if one_minute.empty:
            return None
        entry_time = (one_minute["timestamp"].iloc[-1] + pd.Timedelta(minutes=1)).to_pydatetime()
        if _now() - entry_time > MAX_ENTRY_LAG:
            self._note("skip", symbol=symbol, timeframe=timeframe, why="1-minute data delayed")
            return None

        signal = BinarySignal(
            symbol=symbol,
            timeframe=timeframe,
            expiry_minutes=expiry_minutes,
            direction=evaluation.direction,
            strategy=evaluation.strategy,
            confidence=evaluation.confidence,
            regime=evaluation.regime,
            entry_price=float(one_minute["close"].iloc[-1]),
            entry_time=entry_time,
            expiry_at=entry_time + timedelta(minutes=expiry_minutes),
            shadow=shadow,
            shadow_reason=shadow_reason,
            ai_decision=ai_decision,
            ai_reason=ai_reason,
            payout_pct=config.payout_pct,
            features={
                **evaluation.features,
                "reason": evaluation.reason,
                "votes": [vote.strategy for vote in evaluation.votes],
                "track_record": status.describe(),
            },
        )
        session.add(signal)
        await session.flush()
        session.add(
            AuditRecord(
                actor="binary-engine",
                action="binary.signal",
                entity="binary_signal",
                entity_id=signal.id,
                details={"symbol": symbol, "direction": signal.direction, "shadow": shadow, "strategy": signal.strategy},
            )
        )
        await session.commit()
        self._note(
            "signal",
            id=signal.id,
            symbol=symbol,
            timeframe=timeframe,
            direction=signal.direction,
            shadow=shadow,
            why=shadow_reason or evaluation.reason,
        )
        await self._publish({"type": "binary_signal", **signal_dict(signal)})
        if not shadow and config.alerts:
            await self._alert(session, signal, status.describe())
        return signal

    async def _alert(self, session: AsyncSession, signal: BinarySignal, track: str) -> None:
        from app.services.notifier import notifier

        await notifier.notify(
            f"NEXTRADE signal: {signal.direction} {signal.symbol}",
            f"{signal.expiry_minutes} min expiry. Entry {signal.entry_price:g} at {signal.entry_time:%H:%M} UTC, "
            f"expires {signal.expiry_at:%H:%M} UTC. {signal.strategy}, confidence {signal.confidence:.0%}. "
            f"Track record: {track}. Signal only; you decide.",
            session=session,
        )

    async def _publish(self, payload: dict[str, Any]) -> None:
        from app.services.events import events

        with contextlib.suppress(Exception):
            await events.publish("binary", payload)

    # ── resolution ────────────────────────────────────────────────────────────

    async def resolve_due(self, session: AsyncSession) -> list[int]:
        now = _now()
        due = list(
            await session.scalars(
                select(BinarySignal).where(BinarySignal.status == "OPEN", BinarySignal.expiry_at <= now - RESOLVE_GRACE)
            )
        )
        resolved: list[int] = []
        by_symbol: dict[str, list[BinarySignal]] = {}
        for signal in due:
            by_symbol.setdefault(signal.symbol, []).append(signal)
        for symbol, signals in by_symbol.items():
            try:
                bars = await self._candles(symbol, "1m", 500)
            except Exception as exc:
                logger.warning("Binary resolve %s failed: %s", symbol, exc)
                bars = None
            closes: dict[pd.Timestamp, float] = {}
            if bars is not None:
                closes = {pd.Timestamp(ts): float(close) for ts, close in zip(bars["timestamp"], bars["close"])}
            for signal in signals:
                expiry = _aware(signal.expiry_at)
                exit_price = closes.get(pd.Timestamp(expiry - timedelta(minutes=1)))
                if exit_price is None:
                    if now - expiry > VOID_AFTER:
                        signal.status, signal.resolved_at = "VOID", now
                        resolved.append(signal.id)
                    continue
                signal.exit_price = exit_price
                signal.resolved_at = now
                if exit_price == signal.entry_price:
                    signal.status = "TIE"
                elif (exit_price > signal.entry_price) == (signal.direction == "CALL"):
                    signal.status = "WIN"
                else:
                    signal.status = "LOSS"
                resolved.append(signal.id)
        if resolved:
            await session.commit()
            for signal in due:
                if signal.id in resolved:
                    self._note("result", id=signal.id, symbol=signal.symbol, status=signal.status, shadow=signal.shadow)
                    await self._publish({"type": "binary_result", **signal_dict(signal)})
        return resolved


def signal_dict(signal: BinarySignal) -> dict[str, Any]:
    def iso(value: datetime | None) -> str | None:
        return _aware(value).isoformat() if value else None

    return {
        "id": signal.id,
        "symbol": signal.symbol,
        "timeframe": signal.timeframe,
        "expiry_minutes": signal.expiry_minutes,
        "direction": signal.direction,
        "strategy": signal.strategy,
        "confidence": signal.confidence,
        "regime": signal.regime,
        "entry_price": signal.entry_price,
        "entry_time": iso(signal.entry_time),
        "expiry_at": iso(signal.expiry_at),
        "status": signal.status,
        "exit_price": signal.exit_price,
        "resolved_at": iso(signal.resolved_at),
        "shadow": signal.shadow,
        "shadow_reason": signal.shadow_reason,
        "ai_decision": signal.ai_decision,
        "ai_reason": signal.ai_reason,
        "payout_pct": signal.payout_pct,
        "features": signal.features,
    }


binary_engine = BinaryEngine()
