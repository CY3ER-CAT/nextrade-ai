# NEXTRADE AI — Roadmap

Decided 2026-12-15. Paper money only until results prove an edge.

## Ground rules

- **No Quotex automation.** Quotex publishes no official API; the available
  tools are reverse-engineered and break its terms. Quotex is also on the RBI
  Alert List of unauthorised forex trading platforms. NEXTRADE shows a clearly
  labelled *Quotex: not connected* state and works signal-only.
- The AI (Ollama or Claude) can only add caution; it can never approve a trade.
  The deterministic risk engine keeps final authority.
- No martingale or loss-chasing. Risk never increases to recover losses.
- No fabricated prices, profits or connections. Simulated results are always
  labelled as simulated.

## Track B — Stock/crypto autopilot (paper)

| # | Item | Status |
|---|------|--------|
| B1 | Autopilot: automatic entries/exits, risk-sized, audit-logged | Done |
| B2 | Claude as Judge model via the local `claude` CLI (Pro plan), Opus default, Ollama fallback; Settings switch + connection test | Done |
| B3 | Live screen: buy price, current price/value, P&L, auto-sell stop/target and distance; closed trades (bought at / sold at / why); account summary | Done |
| B4 | Alerts on every buy/sell: dashboard, Mac notification, Telegram | Done |
| B5 | Performance scorecard: win rate, profit after fees, max drawdown, per strategy/asset; real-money readiness checks (30+ trades, 14+ days, net profit, profit factor ≥ 1.2, drawdown ≤ 10%) | Done |
| B6 | Run 2–4 weeks on paper; review scorecard | Planned |
| B7 | Only if B6 is positive: regulated broker (Zerodha in India, Alpaca in US) with a separate live-mode switch | Later |

Risk per trade: 1% (max daily loss 2%, max 5 positions).

## Track A — Binary signal engine (signal-only)

| # | Item | Status |
|---|------|--------|
| A1 | Assets: forex pairs and crypto from a legitimate data feed; 1m/5m/15m candles | Done |
| A2 | CALL / PUT / NO TRADE signals with expiry from a 4-strategy rule ensemble, reviewed (veto only) by Claude Opus | Done |
| A3 | Outcome tracking: check the real price at expiry, record WIN/LOSS | Done |
| A4 | Self-learning: accuracy by asset/timeframe/strategy/regime; auto-suspend strategies below break-even; drift detection | Done |
| A5 | Backtest with payout maths (e.g. 85%) and out-of-sample / walk-forward validation | Done |
| A6 | Signal Center page + Telegram/Mac alerts; you decide and trade manually | Done |

Break-even for binary options: with payout *p*, the required win rate is
`1 / (1 + p)` — 54.1% at 85%. A strategy is only shown as "tradeable" when its
measured out-of-sample win rate clears that bar with enough samples.
