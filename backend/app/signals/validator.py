from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ValidationOutcome:
    status: str
    score: float
    reasons: list[str] = field(default_factory=list)
    agreements: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "score": self.score,
            "reasons": self.reasons,
            "agreements": self.agreements,
            "conflicts": self.conflicts,
            "checks": self.checks,
        }


def validate_signal(
    *,
    direction: str,
    confidence: float,
    indicators: dict[str, Any],
    trend: dict[str, Any] | None,
    patterns: dict[str, Any] | None,
    sentiment: dict[str, Any] | None,
    strategy_count: int = 1,
) -> ValidationOutcome:
    """Cross-check a strategy signal against independent evidence.

    The score is an evidence score, not a probability of profit. A signal is
    only approved when the evidence is coherent and no hard conflict exists.
    """
    score = 0.20 + min(0.25, confidence * 0.3)
    agreements: list[str] = []
    conflicts: list[str] = []
    checks: dict[str, Any] = {}
    expected = "bullish" if direction == "BUY" else "bearish"
    opposite = "bearish" if direction == "BUY" else "bullish"

    trend_direction = (trend or {}).get("direction", "sideways")
    checks["trend"] = trend_direction
    if trend_direction == expected:
        score += 0.16
        agreements.append(f"Trend is {trend_direction}")
    elif trend_direction == opposite:
        score -= 0.10
        conflicts.append(f"Trend is {trend_direction}, opposite to the signal")
    else:
        agreements.append("Trend is neutral")

    rsi_value = indicators.get("rsi")
    checks["rsi"] = rsi_value
    if rsi_value is not None:
        if direction == "BUY" and rsi_value < 35:
            score += 0.06
            agreements.append(f"RSI {round(float(rsi_value), 2)} supports a recovery setup")
        elif direction == "BUY" and rsi_value > 78:
            score -= 0.08
            conflicts.append(f"RSI {round(float(rsi_value), 2)} is overbought for a long entry")
        elif direction == "SELL" and rsi_value > 65:
            score += 0.06
            agreements.append(f"RSI {round(float(rsi_value), 2)} supports a rejection setup")
        elif direction == "SELL" and rsi_value < 22:
            score -= 0.08
            conflicts.append(f"RSI {round(float(rsi_value), 2)} is oversold for a short entry")

    hist = indicators.get("macd_histogram")
    checks["macd_histogram"] = hist
    if hist is not None:
        if (direction == "BUY" and hist > 0) or (direction == "SELL" and hist < 0):
            score += 0.08
            agreements.append("MACD histogram agrees")
        else:
            conflicts.append("MACD histogram disagrees")

    rvol = indicators.get("relative_volume")
    checks["relative_volume"] = rvol
    if rvol is not None and float(rvol) >= 1.2:
        score += 0.06
        agreements.append(f"Relative volume {rvol}x confirms participation")
    elif rvol is not None and float(rvol) < 0.7:
        conflicts.append("Volume is well below average")

    bias = (patterns or {}).get("bias", "neutral")
    checks["pattern_bias"] = bias
    if bias == expected:
        score += 0.08
        agreements.append(f"Pattern bias is {bias}")
    elif bias == opposite:
        score -= 0.05
        conflicts.append(f"Pattern bias is {bias}")

    sentiment_label = (sentiment or {}).get("label", "neutral")
    checks["sentiment"] = sentiment_label
    if sentiment_label == expected:
        score += 0.04
        agreements.append(f"News sentiment is {sentiment_label}")
    elif sentiment_label == opposite:
        conflicts.append(f"News sentiment is {sentiment_label}")

    if strategy_count >= 2:
        score += min(0.10, 0.03 * (strategy_count - 1))
        agreements.append(f"{strategy_count} strategies produced compatible signals")

    score = round(max(0.0, min(0.97, score)), 3)
    if len(conflicts) >= 3 or score < 0.38:
        status = "rejected"
    elif score >= 0.62 and len(conflicts) <= 1:
        status = "approved"
    else:
        status = "inconclusive"

    reasons = []
    if status == "approved":
        reasons.append("Independent checks agree with the signal direction.")
    elif status == "rejected":
        reasons.append("Conflicting evidence outweighs the signal case.")
    else:
        reasons.append("Evidence is mixed; signal is not approved for execution.")
    if conflicts:
        reasons.append("Conflicts: " + "; ".join(conflicts))
    if agreements:
        reasons.append("Agreements: " + "; ".join(agreements))

    return ValidationOutcome(
        status=status,
        score=score,
        reasons=reasons,
        agreements=agreements,
        conflicts=conflicts,
        checks=checks,
    )
