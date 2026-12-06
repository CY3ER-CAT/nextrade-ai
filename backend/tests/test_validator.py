from __future__ import annotations

from app.signals.validator import validate_signal


def test_coherent_bullish_evidence_is_approved() -> None:
    outcome = validate_signal(
        direction="BUY",
        confidence=0.8,
        indicators={"rsi": 42.0, "macd_histogram": 0.8, "relative_volume": 1.4},
        trend={"direction": "bullish"},
        patterns={"bias": "bullish"},
        sentiment={"label": "bullish"},
        strategy_count=3,
    )
    assert outcome.status == "approved"
    assert outcome.score >= 0.62
    assert not outcome.conflicts
    assert outcome.agreements


def test_conflicting_evidence_is_rejected() -> None:
    outcome = validate_signal(
        direction="BUY",
        confidence=0.55,
        indicators={"rsi": 84.0, "macd_histogram": -0.7, "relative_volume": 0.4},
        trend={"direction": "bearish"},
        patterns={"bias": "bearish"},
        sentiment={"label": "bearish"},
    )
    assert outcome.status == "rejected"
    assert len(outcome.conflicts) >= 3
    assert outcome.score < 0.62


def test_mixed_evidence_is_not_approved() -> None:
    outcome = validate_signal(
        direction="BUY",
        confidence=0.4,
        indicators={"rsi": 52.0, "macd_histogram": -0.1, "relative_volume": 0.9},
        trend={"direction": "sideways"},
        patterns={"bias": "neutral"},
        sentiment={"label": "neutral"},
    )
    assert outcome.status in {"inconclusive", "rejected"}
    assert outcome.status != "approved"


def test_checks_are_recorded_for_every_input() -> None:
    outcome = validate_signal(
        direction="SELL",
        confidence=0.5,
        indicators={"rsi": 68.0, "macd_histogram": -0.4, "relative_volume": 1.1},
        trend={"direction": "bearish"},
        patterns={"bias": "neutral"},
        sentiment={"label": "neutral"},
    )
    assert set(outcome.checks) >= {
        "trend",
        "rsi",
        "macd_histogram",
        "relative_volume",
        "pattern_bias",
        "sentiment",
    }
    assert 0.0 <= outcome.score <= 0.97
