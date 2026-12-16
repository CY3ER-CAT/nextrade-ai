"""Autopilot: fully automatic paper trading.

Every cycle the autopilot:

1. Manages exits. Each open position is sold when the live price touches its
   stop-loss or take-profit.
2. Looks for entries. Each watchlist symbol without an open position runs
   through the full 20-agent analysis. An approved BUY signal is then judged by
   the Master Trade Judge (with the local AI model writing its reasoning) and
   by the risk engine. Only if both approve is a simulated order placed.

Safety properties (identical to the manual paths):

- Paper trading only. Nothing here can reach a broker or real money.
- The AI can never approve a trade; it can only add caution. The risk engine
  keeps final authority (position size, daily loss, open positions, exposure).
- Demo data or stale quotes never produce a fill.
- A halted portfolio stops all autopilot activity.
- Every action is written to the audit log.
"""
from __future__ import annotations

import asyncio
import contextlib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.entities import (
    AuditRecord,
    Instrument,
    Position,
    Setting,
    Signal,
    Strategy,
    StrategyVersion,
    Watchlist,
)

logger = get_logger(__name__)

SETTINGS_KEY = "autopilot"
VALID_TIMEFRAMES = ("15m", "30m", "1h", "4h", "1d")
MAX_LOG_ENTRIES = 200


@dataclass(slots=True)
class AutopilotConfig:
    enabled: bool = False
    interval_minutes: int = 15
    timeframe: str = "1d"
    use_ai_judge: bool = True
    # Quotes older than this are treated as stale (e.g. the market is closed)
    # and never produce a fill.
    max_quote_age_minutes: int = 30

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "AutopilotConfig":
        data = dict(data or {})
        config = cls()
        if isinstance(data.get("enabled"), bool):
            config.enabled = data["enabled"]
        if isinstance(data.get("use_ai_judge"), bool):
            config.use_ai_judge = data["use_ai_judge"]
        try:
            config.interval_minutes = max(1, min(int(data.get("interval_minutes", 15)), 1440))
        except (TypeError, ValueError):
            pass
        try:
            config.max_quote_age_minutes = max(
                1, min(int(data.get("max_quote_age_minutes", 30)), 1440)
            )
        except (TypeError, ValueError):
            pass
        if data.get("timeframe") in VALID_TIMEFRAMES:
            config.timeframe = data["timeframe"]
        return config

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CycleReport:
    started_at: str
    finished_at: str | None = None
    skipped: str | None = None
    exits: list[dict[str, Any]] = field(default_factory=list)
    entries: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


async def load_config(session: AsyncSession) -> AutopilotConfig:
    row = await session.scalar(select(Setting).where(Setting.key == SETTINGS_KEY))
    return AutopilotConfig.from_dict(row.value if row else None)


async def save_config(session: AsyncSession, config: AutopilotConfig) -> None:
    row = await session.scalar(select(Setting).where(Setting.key == SETTINGS_KEY))
    if row is None:
        session.add(Setting(key=SETTINGS_KEY, value=config.as_dict()))
    else:
        row.value = config.as_dict()
    await session.commit()


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _strategy_slug(session: AsyncSession, signal: Signal) -> str:
    if signal.strategy_version_id is not None:
        slug = await session.scalar(
            select(Strategy.slug)
            .join(StrategyVersion, StrategyVersion.strategy_id == Strategy.id)
            .where(StrategyVersion.id == signal.strategy_version_id)
        )
        if slug:
            return slug
    return "autopilot"


class Autopilot:
    """Background loop plus a single-cycle entry point (used by tests and the API)."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self.cycles = 0
        self.last_report: dict[str, Any] | None = None
        self.last_error: str | None = None
        self.log: list[dict[str, Any]] = []

    # ── lifecycle ──────────────────────────────────────────────────────────────

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def start(self) -> None:
        if self.running:
            return
        self._wake = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="nextrade-autopilot")
        logger.info("Autopilot started")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        logger.info("Autopilot stopped")

    def wake(self) -> None:
        """Run the next cycle now instead of waiting for the interval."""
        self._wake.set()

    async def _loop(self) -> None:
        from app.database.session import SessionLocal

        while True:
            interval = 15
            try:
                async with SessionLocal() as session:
                    config = await load_config(session)
                    interval = config.interval_minutes
                    if not config.enabled:
                        return
                    await self.run_cycle(session, config)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # never let one bad cycle kill the loop
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.exception("Autopilot cycle failed")
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=interval * 60)

    def status(self, config: AutopilotConfig) -> dict[str, Any]:
        return {
            "config": config.as_dict(),
            "running": self.running,
            "cycles": self.cycles,
            "last_report": self.last_report,
            "last_error": self.last_error,
            "log": self.log[-50:],
            "paper_only": True,
        }

    def _record(self, kind: str, **details: Any) -> None:
        entry = {"time": _now().isoformat(), "kind": kind, **details}
        self.log.append(entry)
        if len(self.log) > MAX_LOG_ENTRIES:
            del self.log[: len(self.log) - MAX_LOG_ENTRIES]

    # ── one cycle ──────────────────────────────────────────────────────────────

    async def run_cycle(
        self, session: AsyncSession, config: AutopilotConfig | None = None
    ) -> dict[str, Any]:
        async with self._lock:
            config = config or await load_config(session)
            report = CycleReport(started_at=_now().isoformat())
            try:
                await self._cycle(session, config, report)
            finally:
                report.finished_at = _now().isoformat()
                self.cycles += 1
                self.last_report = report.as_dict()
            self._record(
                "cycle",
                exits=len(report.exits),
                entries=len(report.entries),
                skipped=report.skipped,
                errors=len(report.errors),
            )
            return report.as_dict()

    async def _cycle(
        self, session: AsyncSession, config: AutopilotConfig, report: CycleReport
    ) -> None:
        from app.api.core_routes import default_portfolio

        portfolio = await default_portfolio(session)
        if portfolio.halted:
            report.skipped = "Paper trading is halted."
            return
        await self._manage_exits(session, portfolio, config, report)
        await self._find_entries(session, portfolio, config, report)

    def _fresh(self, quote: Any, config: AutopilotConfig) -> str | None:
        """Return why a quote cannot be traded on, or None if it can."""
        if quote is None:
            return "no quote"
        if getattr(quote, "is_demo", True):
            return "demo data"
        age = getattr(quote, "freshness_seconds", None)
        if age is not None and age > config.max_quote_age_minutes * 60:
            return f"quote is {int(age // 60)} min old (market likely closed)"
        price = getattr(quote, "price", None)
        if not price or price <= 0:
            return "no valid price"
        return None

    async def _manage_exits(
        self, session: AsyncSession, portfolio: Any, config: AutopilotConfig, report: CycleReport
    ) -> None:
        from app.execution.simulator import mark_to_market

        position_ids = list(
            await session.scalars(
                select(Position.id).where(
                    Position.portfolio_id == portfolio.id, Position.status == "OPEN"
                )
            )
        )
        prices: dict[int, float] = {}
        for position_id in position_ids:
            symbol = f"position {position_id}"
            try:
                # Loaded inside the loop: a rollback below expires every object.
                position = await session.get(Position, position_id)
                instrument = await session.get(Instrument, position.instrument_id)
                symbol = instrument.symbol
                await self._check_exit(session, portfolio, position, instrument, config, report, prices)
            except Exception as exc:
                # One bad position must not stop the others' stop-loss checks.
                await session.rollback()
                await session.refresh(portfolio)
                report.errors.append(f"{symbol}: exit check failed ({type(exc).__name__}: {exc})")
                logger.exception("Autopilot exit check failed for %s", symbol)

        if prices:
            await mark_to_market(session, portfolio, prices)

    async def _check_exit(
        self,
        session: AsyncSession,
        portfolio: Any,
        position: Position,
        instrument: Instrument,
        config: AutopilotConfig,
        report: CycleReport,
        prices: dict[int, float],
    ) -> None:
        from app.execution.simulator import submit_order
        from app.market_data.service import market_data

        quote = await market_data.quote(instrument)
        problem = self._fresh(quote, config)
        if problem:
            report.decisions.append(
                {"symbol": instrument.symbol, "action": "HOLD", "why": problem}
            )
            return
        price = float(quote.price)
        prices[position.instrument_id] = price

        reason = None
        if position.stop_loss is not None and price <= position.stop_loss:
            reason = f"stop-loss hit ({price:.4f} <= {position.stop_loss:.4f})"
        elif position.take_profit is not None and price >= position.take_profit:
            reason = f"take-profit hit ({price:.4f} >= {position.take_profit:.4f})"
        if reason is None:
            return

        # Read before the sell: the simulator updates/closes the position.
        bought_at = position.avg_entry
        quantity = position.quantity
        order = await submit_order(
            session,
            portfolio=portfolio,
            instrument=instrument,
            side="SELL",
            quantity=position.quantity,
            order_type="MARKET",
            market_price=price,
            reason=f"autopilot exit: {reason}",
        )
        exit_info = {
            "symbol": instrument.symbol,
            "order_id": order.id,
            "status": order.status,
            "price": order.fill_price,
            "bought_at": bought_at,
            "quantity": quantity,
            # Gross result before fees; the closed trade records the exact P&L.
            "pnl": round((order.fill_price - bought_at) * quantity, 2) if order.fill_price else None,
            "reason": reason,
        }
        report.exits.append(exit_info)
        session.add(
            AuditRecord(
                actor="autopilot",
                action="autopilot.exit",
                entity="order",
                entity_id=order.id,
                details=exit_info,
            )
        )
        await session.commit()
        self._record("exit", **exit_info)
        await self._publish({"type": "autopilot_exit", **exit_info})
        await self._alert_exit(session, exit_info)

    async def _find_entries(
        self, session: AsyncSession, portfolio: Any, config: AutopilotConfig, report: CycleReport
    ) -> None:
        open_ids = set(
            await session.scalars(
                select(Position.instrument_id).where(
                    Position.portfolio_id == portfolio.id, Position.status == "OPEN"
                )
            )
        )
        instruments = list(
            await session.execute(
                select(Instrument.id, Instrument.symbol)
                .join(Watchlist, Watchlist.instrument_id == Instrument.id)
                .where(Watchlist.user_id == portfolio.user_id)
                .order_by(Instrument.symbol)
            )
        )
        for instrument_id, symbol in instruments:
            if instrument_id in open_ids:
                continue
            try:
                # Loaded inside the loop: a rollback below expires every object.
                instrument = await session.get(Instrument, instrument_id)
                await self._consider_entry(session, portfolio, instrument, config, report)
            except Exception as exc:
                await session.rollback()
                report.errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
                logger.exception("Autopilot entry check failed for %s", symbol)
            # Halting (e.g. daily loss limit) may happen mid-cycle.
            await session.refresh(portfolio)
            if portfolio.halted:
                report.skipped = "Paper trading halted during the cycle."
                return

    async def _consider_entry(
        self,
        session: AsyncSession,
        portfolio: Any,
        instrument: Instrument,
        config: AutopilotConfig,
        report: CycleReport,
    ) -> None:
        from app.agents.supervisor import SupervisorAgent
        from app.execution.simulator import pre_trade_check, submit_order
        from app.market_data.service import market_data
        from app.services.judge_service import MasterTradeJudge, judge_inputs_from_report

        symbol = instrument.symbol

        def skip(why: str, **extra: Any) -> None:
            report.decisions.append({"symbol": symbol, "action": "SKIP", "why": why, **extra})

        analysis = await SupervisorAgent().analyze(
            session, symbol, config.timeframe, quote=True, deep=False
        )
        if analysis.get("is_demo"):
            return skip("demo data")
        signal_info = analysis.get("signal") or {}
        signal_id = signal_info.get("id")
        if not signal_id:
            return skip("no strategy signal")
        signal = await session.get(Signal, signal_id)
        if signal is None:
            return skip("signal not stored")
        if signal.direction != "BUY":
            return skip(f"signal is {signal.direction} (long-only)", signal_id=signal.id)
        if signal.status != "approved":
            return skip(f"signal is {signal.status}", signal_id=signal.id)

        quote = await market_data.quote(instrument)
        problem = self._fresh(quote, config)
        if problem:
            return skip(problem, signal_id=signal.id)
        price = float(quote.price)
        strategy_slug = await _strategy_slug(session, signal)
        judge = MasterTradeJudge(session)

        if config.use_ai_judge:
            market_inputs, news_inputs = judge_inputs_from_report(analysis)
            decision = await judge.receive_signal(
                symbol=symbol,
                timeframe=signal.timeframe,
                direction="BUY",
                entry_price=price,
                stop_loss=signal.stop_loss,
                take_profit=signal.take_profit,
                strategy_slug=strategy_slug,
                candidate=None,
                agent_outputs=analysis.get("agent_outputs") or {},
                market_data=market_inputs,
                news_sentiment=news_inputs,
            )
        else:
            decision = await judge.evaluate_order(
                instrument=instrument,
                direction="BUY",
                entry_price=price,
                quantity=None,
                stop_loss=signal.stop_loss,
                take_profit=signal.take_profit,
                strategy_slug=strategy_slug,
                agent_outputs=analysis.get("agent_outputs") or {},
                signal_id=signal.id,
                timeframe=signal.timeframe,
            )
        decision.signal_id = signal.id
        await session.commit()

        if decision.decision != "APPROVED" or not decision.risk_approved:
            signal.status = "rejected"
            await session.commit()
            return skip(
                f"judge: {decision.decision}",
                signal_id=signal.id,
                reason=decision.reason,
                risk_reasons=decision.risk_reasons,
            )

        risk = await pre_trade_check(
            session,
            portfolio,
            instrument,
            direction="BUY",
            quantity=None,
            price=price,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
        )
        if not risk.approved or not risk.suggested_quantity:
            return skip("risk engine refused", signal_id=signal.id, risk_reasons=risk.reasons)

        order = await submit_order(
            session,
            portfolio=portfolio,
            instrument=instrument,
            side="BUY",
            quantity=risk.suggested_quantity,
            order_type="MARKET",
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            market_price=price,
            risk_decision=risk,
            reason=strategy_slug,
            timeframe=signal.timeframe,
        )
        entry_info = {
            "symbol": symbol,
            "order_id": order.id,
            "status": order.status,
            "quantity": order.quantity,
            "price": order.fill_price,
            "stop_loss": signal.stop_loss,
            "take_profit": signal.take_profit,
            "strategy": strategy_slug,
            "signal_id": signal.id,
            "judge_reason": decision.reason,
        }
        if order.status == "FILLED":
            signal.status = "executed"
        session.add(
            AuditRecord(
                actor="autopilot",
                action="autopilot.entry",
                entity="order",
                entity_id=order.id,
                details=entry_info,
            )
        )
        await session.commit()
        report.entries.append(entry_info)
        self._record("entry", **entry_info)
        await self._publish({"type": "autopilot_entry", **entry_info})
        await self._alert_entry(session, entry_info)

    async def _alert_entry(self, session: AsyncSession, info: dict[str, Any]) -> None:
        from app.services.notifier import notifier

        if info["status"] != "FILLED":
            return
        stop = f"${info['stop_loss']:,.2f}" if info.get("stop_loss") else "none"
        target = f"${info['take_profit']:,.2f}" if info.get("take_profit") else "none"
        await notifier.notify(
            f"NEXTRADE bought {info['symbol']}",
            f"{info['quantity']:g} at ${info['price']:,.2f} (paper). "
            f"Auto-sell at stop {stop} or target {target}. Strategy: {info['strategy']}.",
            session=session,
        )

    async def _alert_exit(self, session: AsyncSession, info: dict[str, Any]) -> None:
        from app.services.notifier import notifier

        if info["status"] != "FILLED":
            return
        pnl = info.get("pnl")
        result = f" Result: {'+' if pnl >= 0 else '-'}${abs(pnl):,.2f} before fees." if pnl is not None else ""
        await notifier.notify(
            f"NEXTRADE sold {info['symbol']}",
            f"{info['quantity']:g} at ${info['price']:,.2f} (paper), bought at ${info['bought_at']:,.2f}. "
            f"Why: {info['reason']}.{result}",
            session=session,
        )

    async def _publish(self, payload: dict[str, Any]) -> None:
        from app.services.events import events

        with contextlib.suppress(Exception):
            await events.publish("paper", {**payload, "timestamp": _now().isoformat()})


autopilot = Autopilot()
