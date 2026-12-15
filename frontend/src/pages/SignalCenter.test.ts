import { describe, expect, it } from "vitest";
import { formatCountdown, secondsUntil } from "./SignalCenter";

describe("Signal Center countdown", () => {
  it("counts down to expiry and never goes negative", () => {
    const now = Date.parse("2026-12-15T10:00:00Z");
    expect(secondsUntil("2026-12-15T10:04:05Z", now)).toBe(245);
    expect(secondsUntil("2026-12-15T09:59:00Z", now)).toBe(0);
  });

  it("formats minutes and seconds", () => {
    expect(formatCountdown(245)).toBe("4:05");
    expect(formatCountdown(0)).toBe("0:00");
  });
});
