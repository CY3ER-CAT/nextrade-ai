import { describe, expect, it } from "vitest";
import { distance, exitLabel, rangePosition } from "./Live";
import type { Position } from "../types";

const position = (overrides: Partial<Position> = {}): Position => ({
  id: 1, symbol: "AAPL", name: "Apple", side: "LONG", quantity: 10,
  avg_entry: 100, current_price: 100, market_value: 1000, unrealized_pnl: 0, unrealized_pct: 0,
  stop_loss: 95, take_profit: 110, status: "OPEN", opened_at: null,
  ...overrides,
});

describe("Live helpers", () => {
  it("measures the move from the current price to a level", () => {
    expect(distance(95, 100)).toBeCloseTo(-5);
    expect(distance(110, 100)).toBeCloseTo(10);
    expect(distance(null, 100)).toBeNull();
  });

  it("places the price between stop (0%) and target (100%), clamped", () => {
    expect(rangePosition(position({ current_price: 95 }))).toBe(0);
    expect(rangePosition(position({ current_price: 102.5 }))).toBeCloseTo(50);
    expect(rangePosition(position({ current_price: 120 }))).toBe(100);
    expect(rangePosition(position({ current_price: 80 }))).toBe(0);
    expect(rangePosition(position({ stop_loss: null }))).toBeNull();
    expect(rangePosition(position({ stop_loss: 120 }))).toBeNull();
  });

  it("labels why a trade closed", () => {
    expect(exitLabel("autopilot exit: stop-loss hit at 94.10")).toBe("stop-loss hit at 94.10");
    expect(exitLabel("Simulated paper trade")).toBe("manual");
    expect(exitLabel("")).toBe("manual");
  });
});
