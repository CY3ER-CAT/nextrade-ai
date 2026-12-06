# API reference (local)

Base URL: `http://127.0.0.1:8000/api/v1`

Interactive schema: `http://127.0.0.1:8000/docs`

All examples below were exercised against the running app. Responses are trimmed for readability.

## Health and dashboard

```bash
curl -s http://127.0.0.1:8000/api/v1/health
curl -s http://127.0.0.1:8000/api/v1/dashboard
curl -s http://127.0.0.1:8000/api/v1/model/status
```

`GET /health` returns `status`, `service`, `version`, `environment`, `timestamp`.

## Markets and instruments

```bash
curl -s http://127.0.0.1:8000/api/v1/markets
curl -s http://127.0.0.1:8000/api/v1/instruments
curl -s http://127.0.0.1:8000/api/v1/instruments/AAPL/quote
curl -s "http://127.0.0.1:8000/api/v1/charts/AAPL?timeframe=1d&limit=200"
curl -s "http://127.0.0.1:8000/api/v1/indicators/AAPL?timeframe=1d"
curl -s "http://127.0.0.1:8000/api/v1/patterns/AAPL?timeframe=1d"
```

Timeframes: `1m, 5m, 15m, 30m, 1h, 4h, 1d, 1wk`.

Unknown symbols return `404`. Demo fallback candles carry `is_demo: true` and a `source` that says so.

## Analysis

```bash
# FAST: quick scan (~10 s warm)
curl -s -X POST http://127.0.0.1:8000/api/v1/agents/analyze \
  -H 'Content-Type: application/json' \
  -d '{"symbol":"AAPL","timeframe":"1d","deep":false}'

# DEEP: full written synthesis (~40–90 s)
curl -s -X POST http://127.0.0.1:8000/api/v1/agents/analyze \
  -H 'Content-Type: application/json' \
  -d '{"symbol":"AAPL","timeframe":"1d","deep":true}'
```

Important response keys:

```
symbol, name, asset_class, timeframe, as_of, data_source, is_demo, quote,
trend, indicators, patterns, price_action, volume, news, sentiment,
strategies, validation, risk, exit_plan, monitoring, signal, explanation,
agent_outputs, disclaimer
```

`signal.status` is one of `approved`, `inconclusive`, `rejected`, `executed`. `validation` and `risk` are `null` when there is no candidate to validate.

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/agents/ask \
  -H 'Content-Type: application/json' \
  -d '{"message":"What is my paper portfolio doing?"}'
```

## Signals and strategies

```bash
curl -s "http://127.0.0.1:8000/api/v1/signals?limit=20"
curl -s http://127.0.0.1:8000/api/v1/signals/1
curl -s http://127.0.0.1:8000/api/v1/strategies
curl -s http://127.0.0.1:8000/api/v1/strategies/ema-crossover
curl -s "http://127.0.0.1:8000/api/v1/strategies/ema-crossover/evaluate?symbol=AAPL&timeframe=1d"
```

Execute an approved signal (risk checks run again; long-only; requires confirmation):

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/signals/1/paper-trade \
  -H 'Content-Type: application/json' \
  -d '{"confirm_simulation":true}'
```

Reject a signal:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/signals/1/reject
```

Register a new strategy or bump an existing one (same slug creates a new version):

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/strategies \
  -H 'Content-Type: application/json' \
  -d '{"name":"EMA Crossover","slug":"ema-crossover","parameters":{"fast":20,"slow":50}}'
```

## Paper trading

```bash
curl -s http://127.0.0.1:8000/api/v1/portfolio
curl -s http://127.0.0.1:8000/api/v1/positions
curl -s "http://127.0.0.1:8000/api/v1/orders?limit=20"
curl -s "http://127.0.0.1:8000/api/v1/trades?limit=20"
curl -s http://127.0.0.1:8000/api/v1/portfolio/history
```

Market buy:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/orders \
  -H 'Content-Type: application/json' \
  -d '{"symbol":"AAPL","side":"BUY","quantity":1,"order_type":"MARKET","stop_loss":300,"take_profit":420,"confirm_simulation":true}'
```

Close all or part of a long:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/orders \
  -H 'Content-Type: application/json' \
  -d '{"symbol":"AAPL","side":"SELL","quantity":1,"order_type":"MARKET","confirm_simulation":true}'
```

Close by position id:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/positions/1/close \
  -H 'Content-Type: application/json' \
  -d '{}'
```

Error semantics:

| Status | Meaning |
| --- | --- |
| `400` | Missing `confirm_simulation` confirmation |
| `404` | Unknown symbol/signal/position |
| `409` | SELL exceeds held quantity (shorting disabled) |
| `422` | Schema validation failure |
| `503` | Quote is demo fallback data; simulated fills blocked |

## Risk

```bash
curl -s http://127.0.0.1:8000/api/v1/risk/status

curl -s -X PUT http://127.0.0.1:8000/api/v1/risk/limits \
  -H 'Content-Type: application/json' \
  -d '{"max_risk_per_trade_pct":0.5,"max_open_positions":3}'
```

Limit keys: `max_risk_per_trade_pct`, `max_daily_loss_pct`, `max_drawdown_pct`, `max_open_positions`, `max_exposure_pct`, `max_concentration_pct`, `max_leverage`.

Emergency halt/resume paper entries:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/paper-trading/halt \
  -H 'Content-Type: application/json' \
  -d '{"halted":true,"reason":"manual risk review"}'
```

## Backtesting

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/backtesting/run \
  -H 'Content-Type: application/json' \
  -d '{
    "strategy_slug":"ema-crossover",
    "symbol":"AAPL",
    "timeframe":"1d",
    "initial_capital":100000,
    "fees_bps":5,
    "slippage_bps":2,
    "risk_per_trade_pct":1,
    "stop_atr_mult":1.5,
    "risk_reward":2,
    "max_holding_bars":60,
    "min_confidence":0.5
  }'

curl -s "http://127.0.0.1:8000/api/v1/backtesting/runs?limit=10"
curl -s http://127.0.0.1:8000/api/v1/backtesting/runs/1
```

Metrics: `total_return_pct`, `annualized_return_pct`, `win_rate_pct`, `profit_factor`, `max_drawdown_pct`, `sharpe_ratio`, `sortino_ratio`, `expectancy`, `equity_curve`, `drawdown_curve`.

## News and sentiment

```bash
curl -s "http://127.0.0.1:8000/api/v1/news?symbol=AAPL&limit=10"
curl -s -X POST "http://127.0.0.1:8000/api/v1/news/refresh?symbols=AAPL"
curl -s -X POST "http://127.0.0.1:8000/api/v1/sentiment/refresh?symbol=AAPL"
curl -s "http://127.0.0.1:8000/api/v1/sentiment?symbol=AAPL"
```

Headlines come from Yahoo Finance. There is no fabricated news source.

## Settings

```bash
curl -s http://127.0.0.1:8000/api/v1/settings

curl -s -X PUT http://127.0.0.1:8000/api/v1/settings \
  -H 'Content-Type: application/json' \
  -d '{"default_timeframe":"1h","notifications":{"orders":true}}'
```

Provider secrets can be sent under `provider_api_keys`, but they are never returned; reads are masked. No provider key is required for the default configuration.

## Audit, monitoring, operations

```bash
curl -s "http://127.0.0.1:8000/api/v1/audit?limit=50"
curl -s http://127.0.0.1:8000/api/v1/monitoring/status
curl -s http://127.0.0.1:8000/api/v1/monitoring/logs
curl -s http://127.0.0.1:8000/api/v1/monitoring/alerts
curl -s http://127.0.0.1:8000/api/v1/ai/inference-logs
curl -s -X POST http://127.0.0.1:8000/api/v1/model/warm
```

Audit record shape: `id, actor, action, entity, entity_id, details, created_at`.

## WebSocket

Connect to `ws://127.0.0.1:8000/ws/{channel}`. Use `*` for every channel, or one of `agents`, `signals`, `orders`, `portfolio`, `risk`, `system`.

```json
{"type":"connected","channel":"*","timestamp":"..."}
{"type":"heartbeat","channel":"system","timestamp":"..."}
```

Event examples:

```json
{"type":"analysis_complete","symbol":"AAPL","signal":{...},"timestamp":"..."}
{"type":"signal_update","symbol":"AAPL","signal":{...},"timestamp":"..."}
{"type":"order","symbol":"AAPL","status":"FILLED","timestamp":"..."}
{"type":"position_closed","symbol":"AAPL","timestamp":"..."}
{"type":"paper_halt_changed","halted":false,"timestamp":"..."}
```

The dashboard's notification feed is driven only by these events.
