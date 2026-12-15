import { describe, expect, it } from "vitest";
import { clamp, duration, money, pct, pnlClass, price, signed, titleCase, truncate } from "./format";

describe("format helpers", () => {
  it("formats money and shows a dash for missing values", () => {
    expect(money(1234.5)).toBe("$1,234.50");
    expect(money(-2.583)).toBe("-$2.58");
    expect(money(null)).toBe("—");
    expect(money(Number.NaN)).toBe("—");
  });

  it("signs percentages and deltas", () => {
    expect(pct(1.5)).toBe("+1.50%");
    expect(pct(-1.7658)).toBe("-1.77%");
    expect(pct(0)).toBe("+0.00%");
    expect(signed(-5.98)).toBe("-5.98");
    expect(price(332.666)).toBe("332.67");
  });

  it("colours profit and loss", () => {
    expect(pnlClass(10)).toBe("text-green");
    expect(pnlClass(-10)).toBe("text-red");
    expect(pnlClass(0)).toBe("muted");
    expect(pnlClass(undefined)).toBe("muted");
  });

  it("handles durations, clamping and text", () => {
    expect(duration(450)).toBe("450ms");
    expect(duration(48164)).toBe("48.2s");
    expect(duration(120000)).toBe("2.0m");
    expect(clamp(150)).toBe(100);
    expect(clamp(-3)).toBe(0);
    expect(titleCase("blocked_by_risk")).toBe("Blocked By Risk");
    expect(truncate("abcdef", 4)).toBe("abc…");
  });
});
