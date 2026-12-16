# NEXTRADE AI

A local, full-stack multi-agent trading intelligence and paper-trading platform. It runs entirely on your machine: FastAPI backend, SQLite database, a React dashboard, and one shared local Ollama model (`qwen3.5:9b`). No cloud account, paid API key, or live brokerage connection is required.

> **This is not a live trading system.** All orders are simulated against public delayed quotes. Outputs are research tooling, not investment advice.

---

## What is actually real

| Area | Behaviour |
| --- | --- |
| Market data | Public Yahoo Finance chart endpoints, delayed quotes, no API key. |
| Fallback data | If Yahoo is unreachable, deterministic synthetic candles may be used. They are explicitly marked `DEMO DATA`, and simulated execution is blocked while the quote is demo. |
| News | Yahoo Finance headlines only. No synthetic headlines. If none are available, the UI reports that. |
| AI agents | 20 specialist agents; the model is called only where useful (news summary and the written analysis). |
| Model | One `qwen3.5:9b` instance, serialized inference queue, context 4096. |
| Signals | Deterministic strategies + independent validator. The LLM cannot approve, size, or execute a trade. |
| Risk | Hard server-side limits. Changing them requires the risk settings endpoint and is audit-logged. |
| Paper trading | Long-only, simulated fills from the latest observed quote, fees and slippage applied, no shorting. |
| Backtests | Long-only, next-bar open fills, intrabar stop/target checks, explicit fees/slippage. |
| Audit | Every settings change, order, close, analysis and backtest is recorded. |

---

## Requirements

- macOS (tested on Apple silicon), Linux should work
- Python 3.12+ (tested on 3.14)
- Node.js 20+ and npm
- [Ollama](https://ollama.com) with the model already pulled:

```bash
ollama pull qwen3.5:9b
ollama serve          # usually the desktop app already does this
```

Recommended hardware for the default profile: Apple M-series with 16 GB unified memory. The app uses one model instance and serializes inference; it never launches 20 copies.

---

## Quick start

```bash
cd nextrade-ai
./scripts/setup.sh     # creates .venv, installs backend + frontend deps
./scripts/start.sh     # starts Ollama if needed, backend and Vite
```

Open **http://127.0.0.1:5173/**.

Useful URLs:

- Dashboard: `http://127.0.0.1:5173/`
- API docs (OpenAPI): `http://127.0.0.1:8000/docs`
- Health: `http://127.0.0.1:8000/api/v1/health`
- Logs: `logs/uvicorn.out`, `logs/vite.out`, `logs/nextrade.log`

Stop everything:

```bash
./scripts/stop.sh
```

### Manual run

```bash
# terminal 1
cd backend
PYTHONPATH=. ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# terminal 2
cd frontend
npm run dev -- --host 127.0.0.1
```

### Production-style single origin

The backend serves the built SPA when `frontend/dist` exists:

```bash
cd frontend && npm run build
cd ../backend && PYTHONPATH=. ../.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open **http://127.0.0.1:8000/**. API routes remain under `/api/v1`, WebSocket at `/ws/{channel}`.

---

## Orders, limits and daily loss

- **Limit orders** that cannot fill yet rest as `OPEN`. They are checked every 30
  seconds (and whenever the portfolio is opened), pass the risk engine again before
  filling, and can be cancelled on the Orders page or with
  `POST /api/v1/orders/{id}/cancel`.
- **Risk limits** saved on the Risk page apply to every later check and take
  precedence over the `RISK_*` environment values.
- **Daily loss** is measured from the equity at the first activity of each UTC day.
  **Drawdown** is measured from the highest equity ever recorded.
- **Halt** blocks new buys and the autopilot. You can still close open positions.
- DEMO prices never value real holdings; the last live price is kept instead.

## Autopilot (automatic paper trading)

Open **Autopilot** in the sidebar (`/autopilot`) and press **Start**. Every cycle
(default 15 minutes) it:

1. **Sells automatically** any open position whose live price has reached its
   stop-loss or take-profit.
2. **Scans the watchlist.** Each symbol without an open position runs through the
   full 20-agent analysis. An approved **BUY** signal goes to the Master Trade Judge
   (an AI model explains the decision and may only add caution) and then
   to the risk engine, which sizes the position. A simulated order is placed only if
   both approve.

Safeguards: simulated money only; long-only (SELL signals are skipped, never
shorted); demo or stale quotes (default older than 30 minutes, e.g. market closed)
never fill; the risk engine's daily-loss, position-size and open-position limits
apply; **Halt** on the Risk page stops all autopilot activity; every action is
written to the audit log. The on/off state is saved and resumes after a restart.

API: `GET/PUT /api/v1/autopilot`, `POST /api/v1/autopilot/start`, `/stop`, `/run-once`.

### Judge AI model: Ollama or Claude

The Judge can ask either the local Ollama model (free, default) or **Claude**.
Claude runs through the `claude` command already signed in on this Mac, so a
Claude Pro/Max plan works without an API key; each check counts toward the
plan's usage limit. Choose the provider and model (Opus, Sonnet, Haiku) in the
**Judge AI model** card on the Autopilot page and press **Test connection**.

Each call is one locked-down request: no tools, no MCP servers, no settings
files, no saved session, a JSON schema for the answer, and a 120-second
timeout. If Claude fails or the limit is reached, the Judge falls back to its
deterministic rules. Calls appear in the inference log as mode `CLAUDE`.
Set `CLAUDE_CLI_PATH` if `claude` is not on the backend's `PATH`.

API: `GET/PUT /api/v1/ai/judge-model`, `POST /api/v1/ai/judge-model/test`.

### Alerts

Every filled autopilot buy and sell sends an alert: a dashboard toast (always),
a Mac notification (on by default), and optionally a Telegram message. Set them
up in the **Alerts** card on the Autopilot page and press **Send test alert**.

Telegram: message **@BotFather**, send `/newbot`, paste the bot token in the
card and save, send your bot any message, then press **Find** to fill the chat
id. The token is stored as a secret and is never returned by the API.
Alerts never block or interrupt trading; a failing channel is only logged.

API: `GET/PUT /api/v1/alerts`, `POST /api/v1/alerts/test`,
`POST /api/v1/alerts/telegram/find-chat`.

### Scorecard and real-money readiness

The **Performance** page shows results per strategy and per asset (profit after
both buy and sell fees) and a **Ready for real money?** panel. Every check must
pass on paper before connecting a real broker is even considered: at least 30
closed trades over at least 14 days, net profit above zero, profit factor of at
least 1.2, and a worst drop (max drawdown) of at most 10%. The thresholds are
fixed in `backend/app/analytics/scorecard.py` and never adjust themselves.

## Signal Center (CALL/PUT signals, signal-only)

**Signal Center** in the sidebar (`/signal-center`) produces CALL / PUT signals
with an expiry on forex pairs and crypto (default: EURUSD, GBPUSD, USDJPY,
AUDUSD, BTC, ETH on 5-minute candles, 5-minute expiry). It never places trades:
Quotex publishes no official API, so NEXTRADE shows a clearly labelled
*Quotex: not connected* state and you decide every trade yourself. Note that
Quotex is on the Reserve Bank of India's Alert List of unauthorised forex
trading platforms.

How it works:

- **Rules** (`backend/app/binary/strategies.py`): four textbook strategies
  (trend pullback, RSI reversal, Bollinger reversion, momentum breakout), each
  allowed only in the market regime it suits. Strategies that disagree, or
  abnormal volatility, mean NO TRADE. Most candles are NO TRADE by design.
  Parameters are fixed defaults, never fitted to data.
- **Measurement:** every signal records its entry from the latest completed
  1-minute bar and is resolved against the 1-minute bar that closes at expiry:
  WIN, LOSS, TIE (equal price) or VOID (no price within 30 minutes).
- **Self-learning** (`backend/app/binary/learning.py`): win rates by asset,
  timeframe, strategy, market regime and confidence band. Each strategy per
  asset/timeframe is LEARNING, PROVEN (95% lower bound above break-even) or
  SUSPENDED (last 30 signals below break-even). Suspended strategies keep
  producing *shadow* signals that are measured but not shown as advice, so they
  return automatically when their record recovers. Drift is flagged when the
  recent record drops sharply.
- **AI review:** the Judge AI model (Claude or Ollama) reviews each candidate
  and can only veto. Vetoed signals are still measured, so the page shows
  whether the AI's vetoes actually help. A per-hour cap protects your Claude
  plan limit; if the AI fails, the rule decision stands.
- **Break-even:** with payout *p*, you need a win rate of `1 / (1 + p)`: 54.05%
  at 85%. Set your broker's payout in the settings.
- **Backtest lab:** replays the same rules on real past candles (no simulated
  data) with payout maths, an in-sample/out-of-sample split, five walk-forward
  periods and a verdict that only reports an edge when the out-of-sample win
  rate is above break-even with 95% confidence.
- **Alerts:** active (non-shadow) signals use the same alert channels as the
  autopilot.

API: `GET/PUT /api/v1/binary`, `POST /api/v1/binary/start`, `/stop`,
`/scan-once`, `GET /api/v1/binary/signals`, `/stats`, `/quotex`,
`POST /api/v1/binary/backtest`.

### Live screen

**Live** in the sidebar (`/live`) shows every open position with its buy price,
current price and value, profit/loss, and the two automatic sell prices
(stop-loss and target) with how far away each is. It refreshes every 5 seconds;
quotes are delayed and refreshed about every 20 seconds. Closed trades show the
buy price, sell price, result and why the position was sold.

> The autopilot does not make a strategy profitable. Let it run on paper for
> weeks and judge it by win rate, profit after fees and worst drawdown before
> considering anything else.

---

## The 20 agents

| ID | Agent | Profile |
| --- | --- | --- |
| A01 | Central Supervisor | DEEP |
| A02 | Market Intelligence | FAST |
| A03 | Technical Indicators | FAST |
| A04 | Price Action | FAST |
| A05 | Candlestick Patterns | FAST |
| A06 | Chart Patterns | FAST |
| A07 | Volume Analysis | FAST |
| A08 | Trend Analysis | FAST |
| A09 | News Analysis | FAST |
| A10 | Market Sentiment | FAST |
| A11 | Strategy Research | DEEP |
| A12 | Signal Validation | FAST |
| A13 | Risk Management | FAST |
| A14 | Portfolio Management | FAST |
| A15 | Execution Simulator | FAST |
| A16 | Exit Strategy | FAST |
| A17 | Backtesting | DEEP |
| A18 | Performance Evaluation | FAST |
| A19 | Learning and Optimization | DEEP |
| A20 | Monitoring and Anomaly Detection | FAST |

The analysis pipeline is sequential by design so telemetry, the database, and the single model are never stampeded. Most agents are deterministic and finish in milliseconds; only the news brief and final written explanation call the model.

### FAST vs DEEP

Both profiles use the same model and the same serialized client.

| | FAST | DEEP |
| --- | --- | --- |
| Thinking | off | on |
| `num_predict` | 128–280 | 1024 (hard max 1536) |
| Timeout | 12–25 s | 90 s |
| Typical full analysis | ~10 s warm | ~45 s |
| Used for | quick scans, news summaries, interactive checks | final written synthesis on the Analysis page |

If DEEP fills its token budget with a reasoning trace and produces no final content, the supervisor runs a FAST editorial pass over the private reasoning so you still get an answer. If the model is unavailable, a deterministic fact-based fallback explanation is used and clearly labelled by absence of model wording — no invented analysis is inserted.

---

## Paper-trading semantics

- **Long only.** A SELL can only close an existing long position; shorting is disabled (HTTP 409 above held quantity).
- Orders fill at the latest observed quote plus configurable slippage (`PAPER_SLIPPAGE_BPS`, default 2 bps) and fees (`PAPER_FEE_BPS`, default 5 bps).
- Starting balance is `PAPER_INITIAL_BALANCE`, default `100000`.
- Orders require `confirm_simulation: true`; the UI always sends it after explicit confirmation.
- Execution is blocked when the quote source is DEMO fallback data.
- Portfolio equity is marked to the latest quote; realized/unrealized P&L, exposure, concentration and open-position counts are computed server-side.

### Server-side risk limits (defaults)

| Limit | Default |
| --- | --- |
| Risk per trade | 1.0% of equity |
| Daily loss | 2.0% |
| Max drawdown | 10.0% |
| Max open positions | 5 |
| Max total exposure | 60% |
| Max single-symbol concentration | 25% |
| Max leverage | 1.0× |

Limits apply to **every** order path, including signal-driven paper trades. The model never receives authority to override a rejection. Limits are editable on the Risk page / `PUT /api/v1/risk/limits` and are persisted.

---

## Strategies

Nine deterministic strategies are seeded:

`ema-crossover`, `macd-momentum`, `rsi-reversal`, `bollinger-mean-reversion`, `breakout-confirmation`, `trend-following`, `volume-breakout`, `pullback-strategy`, `multi-indicator`.

Each produces an entry, stop, target, confidence, evidence score and reasons. The validator then independently checks trend, RSI, MACD histogram, relative volume, pattern bias, sentiment and strategy agreement. Statuses: `approved`, `inconclusive`, `rejected`, `executed`.

Backtesting supports all strategies with configurable capital, fees, slippage, risk per trade, ATR stop multiple, risk/reward, warm-up and max holding bars. The engine decides at bar close and fills at the next bar open; stops are checked intrabar. Metrics include total/annualized return, win rate, profit factor, max drawdown, Sharpe, Sortino, expectancy, equity curve and drawdown curve.

---

## Dashboard routes

21 pages: Dashboard, Markets, Watchlist, AI Analysis, Technical Lab, Signals, Strategies, Agents, Portfolio, Positions, Orders, Paper Desk, Risk Control, Performance, Backtesting, News, Sentiment, AI Runtime, Monitoring, Settings, Audit Log.

Live events are pushed over WebSocket channels (`agents`, `signals`, `orders`, `portfolio`, `risk`, `system`). The notification bell shows real analysis, signal and order events; there is no simulated activity feed.

---

## Database

- Default: SQLite at `data/nextrade.db` (`sqlite+aiosqlite`), WAL mode.
- Override with `NEXTRADE_DATABASE_URL` (any SQLAlchemy async URL, e.g. PostgreSQL + `asyncpg`).
- Redis is optional and only read from `NEXTRADE_REDIS_URL`; the app runs without it.
- Seed data on first start: 18 instruments, 20 agents, 9 strategies, risk settings, watchlist and one paper portfolio.
- Delete `data/nextrade.db*` to reset to a clean seeded state (destructive; stop the backend first).

---

## Configuration

All values have working defaults. Copy the list into `.env` at the project root to override.

```ini
NEXTRADE_ENV=development
NEXTRADE_DATABASE_URL=sqlite+aiosqlite:///./data/nextrade.db
# NEXTRADE_REDIS_URL=redis://127.0.0.1:6379/0

OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3.5:9b
OLLAMA_NUM_CTX=4096
OLLAMA_FAST_TIMEOUT_S=12
OLLAMA_DEEP_TIMEOUT_S=90

PAPER_INITIAL_BALANCE=100000
PAPER_FEE_BPS=5
PAPER_SLIPPAGE_BPS=2

NEXTRADE_AUTO_SCAN=false
NEXTRADE_WARM_ON_STARTUP=true
NEXTRADE_DEMO_FALLBACK=true
NEXTRADE_CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
# NEXTRADE_API_KEY=
```

Runtime settings (model name/endpoint, modes, default market/timeframe, watchlist, theme, notifications, risk, paper account) are editable in **Settings** and stored in the database. Secrets are masked on read and never returned by the API.

---

## API surface

Base path: `/api/v1`. Full schemas in `/docs`.

- Core: `health`, `dashboard`, `settings`, `audit`, `model/status`, `model/warm`, `model/test`
- Market: `markets`, `instruments`, `instruments/{symbol}`, `quote`, `charts/{symbol}`, `indicators/{symbol}`, `patterns/{symbol}`, `news`, `sentiment`, `watchlists`
- AI/agents: `agents`, `agents/{id}`, `agents/tasks`, `agents/analyze`, `agents/ask`, `ai/health`, `ai/inference-logs`
- Signals/strategies: `signals`, `signals/{id}`, `signals/{id}/paper-trade`, `signals/{id}/reject`, `strategies`, `strategies/{slug}`, `strategies/{slug}/evaluate`
- Trading: `portfolio`, `portfolio/history`, `positions`, `positions/{id}/close`, `orders`, `orders/{id}/cancel`, `trades`, `risk/status`, `risk/limits`, `paper-trading/halt`
- Research: `backtesting/run`, `backtesting/runs`, `backtesting/runs/{id}`, `analytics/performance`
- Ops: `monitoring/status`, `monitoring/logs`, `monitoring/alerts`

WebSocket: `ws://127.0.0.1:8000/ws/{channel}`; use `*` for all channels. Heartbeats are sent periodically.

---

## Tests

```bash
./scripts/test.sh
```

or separately:

```bash
cd backend && PYTHONPATH=. ../.venv/bin/python -m pytest -q
cd frontend && npm run build
```

The suite covers indicators, strategies, signal validation, risk enforcement, backtests, API contracts, secret masking and paper-order confirmation. It uses an isolated temporary SQLite database and does not touch `data/nextrade.db`.

Current status: **43 backend tests passing**, frontend production build passing.

---

## Honest limitations

- **No live broker integration.** There is no order routing, no account linking, no real money mode.
- **No paid data provider.** Yahoo Finance public endpoints can rate-limit, change, or return delayed data. Quotes are informational, not exchange-grade.
- **No shorting, options, futures, FX leverage, or margin.** FX pairs are quoted and analysed, but paper execution stays long-only spot-style.
- **DEEP is synchronous.** The request blocks for roughly 40–90 s on the reference machine. The UI shows progress and the run is serialized; it is not token-streamed yet.
- **News coverage depends on Yahoo.** Headlines can be sparse for smaller symbols.
- **The LLM is not a source of truth.** Numerical facts come from deterministic code; the model writes commentary around them.
- **SQLite is single-node.** Fine for local use; switch to PostgreSQL for multi-user or concurrent workloads.
- **Not audited, not hardened, not a product.** Use it as a local research workbench.

No feature above is claimed unless exercised against the running app. See `docs/ARCHITECTURE.md` for implementation details and `docs/API.md` for endpoint examples.

---

## Troubleshooting

- **Model shows offline** — confirm `ollama serve` is running and `ollama list` contains `qwen3.5:9b`. Hit `POST /api/v1/model/warm`.
- **Port already in use** — `./scripts/stop.sh`, or start on different ports and update `vite.config.ts` proxy targets.
- **Quotes show `DEMO DATA`** — Yahoo was unreachable. Analysis still works, but paper fills are intentionally blocked.
- **Analysis is slow on FAST** — first call after model load includes warm-up. Subsequent FAST runs are ~10 s.
- **SQLite "database is locked"** — stop duplicate backend processes; WAL mode handles normal concurrency, not two writers on the same file.
