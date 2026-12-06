# Architecture

NEXTRADE AI is a single-user local application. The backend owns all facts, state, risk decisions and persistence; the frontend is a typed client that renders what the backend actually observed.

```
┌──────────────────────────────────────────────────────────────────┐
│ React 19 + Vite + Tailwind v4 (21 routes)                        │
│  AppState: API cache, WebSocket notifications, toasts            │
└───────────────┬───────────────────────────────┬──────────────────┘
                │ REST /api/v1                  │ WS /ws/{channel}
┌───────────────▼───────────────────────────────▼──────────────────┐
│ FastAPI                                                          │
│  routers: core | market | ai | agent | trading | ws              │
│  services: events bus, monitoring, settings, audit               │
├──────────────────────────────────────────────────────────────────┤
│ Supervisor (A01)                                                 │
│  └─ sequential specialist pipeline A02..A20                      │
│      deterministic analysis → strategy candidates → validation  │
│      → risk → persistence → written explanation                 │
├──────────────────────────────────────────────────────────────────┤
│ Deterministic engines                                            │
│  indicators | patterns | strategies | signals | risk             │
│  portfolio | execution simulator | analytics | backtesting       │
├──────────────────────────────────────────────────────────────────┤
│ Data                                                             │
│  Yahoo Finance adapter (cached, demo fallback)                   │
│  SQLAlchemy async → SQLite (WAL)                                 │
├──────────────────────────────────────────────────────────────────┤
│ Ollama client: one qwen3.5:9b, serialized lock, 4096 ctx         │
│  FAST: think=false, num_predict 128–280                          │
│  DEEP: think=true, num_predict 1024, FAST synthesis fallback     │
└──────────────────────────────────────────────────────────────────┘
```

## Backend layout

```
backend/app/
  main.py                 app factory, lifespan, CORS, SPA serving
  api/                    REST routers + serializers
  agents/                 runtime, context, specialists A02–A20, supervisor A01
  ai/                     Ollama client, queue lock, health/warm-up
  analytics/              trade statistics, performance metrics
  backtesting/            event-driven long-only engine
  core/                   config, logging
  database/               async session, models init, seed
  execution/              pre-trade check + simulated order fill
  indicators/             SMA/EMA/RSI/MACD/Bollinger/ATR/ADX/Stoch/VWAP/volume
  market_data/            Yahoo provider, quotes, candles, news
  models/                 SQLAlchemy entities
  monitoring/             runtime status, logs, alerts
  patterns/               candlestick and chart pattern detection
  portfolio/              mark-to-market and position lifecycle
  risk/                   deterministic pre-trade risk engine
  schemas/                Pydantic request models
  services/               event bus, settings, audit
  signals/                independent signal validator
  strategies/             nine rule-based strategies and aggregation
```

## Analysis request flow

1. Resolve instrument and timeframe; fetch candles (400 bars) and a quote.
2. Run A02–A08 deterministic context: quote sanity, indicators, price action, candlestick patterns, chart patterns, volume, trend.
3. Run A09 news retrieval/summary and A10 sentiment.
4. A11 evaluates all nine strategies against the frame and produces candidates with entry/stop/target/confidence.
5. A12 independently validates the best candidate against trend, RSI, MACD histogram, relative volume, pattern bias, sentiment and strategy agreement. The validator can only downgrade or reject.
6. A13 sizes and checks the trade with the risk engine using live portfolio values. Approval is deterministic.
7. A16 builds the exit plan; A14/A20 snapshot portfolio and data health.
8. A01 persists the signal and writes the explanation (DEEP by default; FAST when `deep=false`). If DEEP yields only reasoning, a FAST editorial pass produces the answer.
9. REST returns the full report; the event bus publishes `analysis_complete` and `signal_update`.

No LLM output is parsed as an executable action. The only bridge from a signal to execution is the user pressing the paper-trade button, which re-runs risk checks and requires `confirm_simulation`.

## Persistence model

Key tables:

- `instruments`, `watchlists` — tradable universe and user list.
- `agents`, `agent_tasks`, `agent_logs` — real task telemetry, durations and errors.
- `strategies`, `strategy_versions` — versioned rule configuration.
- `signals` — persisted direction, levels, confidence, validation and status.
- `portfolios`, `positions`, `orders`, `trades` — paper account and ledger.
- `settings`, `audit_records`, `backtest_runs`, `inference_logs` — configuration, immutable-ish audit trail, research output, model telemetry.

SQLite runs with `foreign_keys=ON`, WAL journaling and `synchronous=NORMAL`. The runtime commits a task row before running an agent so long inference cannot hold the SQLite write lock.

## Execution simulator

- Takes the latest quote price, applies slippage, applies fees.
- Long-only: BUY requires enough cash; SELL requires an existing open long and is capped at held quantity.
- Rejects demo quotes (HTTP 503) so synthetic data never produces a plausible-looking fill.
- Position close marks realized P&L, releases cash, writes an order, trade and audit record, and publishes events.

## Risk engine

`evaluate_trade` is pure and deterministic. It checks, in order: halt flag, price validity, stop-loss presence and side, equity/cash, daily loss, drawdown, open-position capacity, per-trade risk budget and requested quantity, notional vs cash, projected total exposure, symbol concentration, leverage, realized risk percentage, and reward/risk ratio. Every check is returned in `checks` with human-readable rejection reasons.

The module is covered by unit tests for approval, stop validation, oversizing, daily loss, drawdown, exposure, concentration, halt, position capacity, reward/risk, custom limits and zero equity.

## Backtest engine

Decision at the close of bar *i*; entry fills at the open of bar *i+1* with slippage. While a position is open, each bar checks the stop and target intrabar, then max holding bars, then a strategy exit. Fees are charged on entry and exit. The result contains completed round trips, equity curve, drawdown curve and summary metrics.

## Frontend

- `App.tsx` maps all 21 routes; pages fetch via `src/services/api.ts`.
- `state/AppState.tsx` holds a single WebSocket connection, reconnects with a 5 s backoff, converts events into notices/toasts and exposes unread counts.
- `useApi` provides polling and abort handling; charts use `lightweight-charts` for price and Recharts for analytics.
- The visual system is hand-written CSS with tokens (`src/index.css`), plus Tailwind v4 available.
- All mutations use explicit confirmation dialogs and display server errors verbatim.

## Security and safety posture

- Local-only bind by default (`127.0.0.1`).
- No secrets are required; provider settings are masked on read.
- Risk limits are server-side and cannot be bypassed by the model or the client.
- Demo data is labelled and blocks simulated execution.
- Audit records capture actor, action, entity, details and timestamp.
- The app has no authentication; do not expose it to an untrusted network without adding auth and TLS.
