/**
 * Render the new pages with realistic API data to catch runtime errors that
 * type-checking cannot (bad field access, crashes while drawing).
 */
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const signal = {
  id: 1, symbol: "EURUSD=X", timeframe: "5m", expiry_minutes: 5, direction: "CALL", strategy: "trend_pullback",
  confidence: 0.62, regime: "trending", entry_price: 1.0745, entry_time: "2026-12-15T10:00:00+00:00",
  expiry_at: "2099-12-15T10:05:00+00:00", status: "OPEN", exit_price: null, resolved_at: null, shadow: false,
  shadow_reason: "", ai_decision: "TAKE", ai_reason: "aligned trend", payout_pct: 85, features: { track_record: "learning: no results yet" },
};
const row = { name: "x", signals: 3, decided: 2, wins: 1, win_rate_pct: 50, win_rate_lower_95_pct: 9.5, net_units: -0.15 };
const summary = { signals: 10, wins: 5, losses: 4, ties: 1, win_rate_pct: 55.6, win_rate_lower_95_pct: 26.7, net_units: 0.25, return_per_signal_pct: 2.8, worst_losing_streak: 2 };

vi.mock("../services/api", () => ({
  api: {
    binary: vi.fn(async () => ({
      config: { enabled: true, symbols: ["EURUSD=X"], timeframes: ["5m"], expiry_candles: 1, payout_pct: 85, ai_review: true, ai_max_per_hour: 10, alerts: true },
      running: true, busy: false, ticks: 3, last_tick_at: "2026-12-15T10:00:30+00:00", break_even_pct: 54.05,
      open: [signal, { ...signal, id: 2, shadow: true, shadow_reason: "AI reviewer said no trade" }],
      log: [{ time: "2026-12-15T10:00:30+00:00", kind: "no_trade", symbol: "GBPUSD=X", timeframe: "5m", why: "no strategy has a setup" }],
      strategies: ["trend_pullback"],
      quotex: { connected: false, state: "NOT CONNECTED", reason: "No official API.", regulatory_note: "RBI alert list.", data_source: "Yahoo" },
    })),
    binarySignals: vi.fn(async () => ({ signals: [{ ...signal, id: 3, status: "WIN", exit_price: 1.075 }] })),
    binaryStats: vi.fn(async () => ({
      break_even_pct: 54.05, payout_pct: 85, live: row, all_rules: row,
      buckets: [{ ...row, symbol: "EURUSD=X", timeframe: "5m", strategy: "trend_pullback", status: "LEARNING", recent_win_rate_pct: 50, drift: null }],
      by_symbol: [row], by_timeframe: [row], by_strategy: [row], by_regime: [row], calibration: [row],
      ai_review: { approved: { ...row, name: "take" }, vetoed: { ...row, name: "no trade" } },
    })),
    binaryBacktest: vi.fn(async () => ({
      symbol: "EURUSD=X", timeframe: "5m", bars: 1000, first_bar: null, last_bar: null, payout_pct: 85, break_even_pct: 54.05,
      overall: summary, in_sample: summary, out_of_sample: summary, walk_forward: [{ ...summary, fold: 1, from: "x" }],
      profitable_folds: 1, by_strategy: { trend_pullback: summary }, by_regime: {}, has_edge: false, verdict: "No proven edge.",
    })),
    portfolio: vi.fn(async () => ({
      portfolio: { cash: 90000, equity: 100500, invested_value: 10500, unrealized_pnl: 500, realized_pnl: -2.5, total_return_pct: 0.5, exposure_pct: 10, open_positions: 1, halted: false, positions: [] },
      positions: [{ id: 1, symbol: "AAPL", name: "Apple", side: "LONG", quantity: 10, avg_entry: 100, current_price: 105, market_value: 1050, unrealized_pnl: 50, unrealized_pct: 5, stop_loss: 95, take_profit: 110, status: "OPEN", opened_at: "2026-12-15T09:00:00+00:00" }],
      account: { id: 1, name: "Paper", halted: false, initial_balance: 100000 },
    })),
    trades: vi.fn(async () => ({ trades: [{ id: 1, symbol: "MSFT", side: "LONG", quantity: 5, entry_price: 400, exit_price: 410, pnl: 49.6, fees: 0.4, opened_at: "x", closed_at: "2026-12-15T09:30:00+00:00", strategy: "ema", timeframe: "1d", exit_reason: "autopilot exit: take-profit hit (410 >= 409)", is_simulated: true }] })),
  },
}));

vi.mock("../state/AppState", () => ({ useApp: () => ({ notify: vi.fn() }) }));

import { Live } from "./Live";
import { SignalCenter } from "./SignalCenter";

describe("new pages render with real-shaped data", () => {
  beforeEach(() => vi.clearAllMocks());

  it("Signal Center shows the active signal, Quotex status and track records", async () => {
    render(<MemoryRouter><SignalCenter /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText("Active signals (1)")).toBeInTheDocument());
    expect(screen.getByText(/QUOTEX: NOT CONNECTED/)).toBeInTheDocument();
    expect(screen.getAllByText("▲ CALL").length).toBeGreaterThan(0);
    expect(screen.getByText(/Also measuring 1 shadow signal/)).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("Self-learning: strategy track records")).toBeInTheDocument());
    expect(screen.getByText("WIN")).toBeInTheDocument();
  });

  it("Live shows buy price, price now, auto-sell levels and why a trade sold", async () => {
    render(<MemoryRouter><Live /></MemoryRouter>);
    await waitFor(() => expect(screen.getByText("Open positions (1)")).toBeInTheDocument());
    expect(screen.getByText("AAPL")).toBeInTheDocument();
    expect(screen.getByText("$95.00")).toBeInTheDocument();
    expect(screen.getByText("$110.00")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("take-profit hit (410 >= 409)")).toBeInTheDocument());
  });
});
