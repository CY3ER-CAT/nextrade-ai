"""Claude as the Judge model (through the local claude CLI).

The CLI client is exercised against a fake ``claude`` executable so the real
subprocess, argument and JSON handling run without network or usage.
"""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from app.ai.claude_cli import ClaudeCliClient, ClaudeCliError
from app.models.entities import JudgeStrategyHealth, Setting
from app.services.judge_service import (
    JUDGE_AI_SETTING,
    JUDGE_OUTPUT_SCHEMA,
    MasterTradeJudge,
    judge_model_choice,
)

VALID = {
    "decision": "WAITING",
    "reason": "Agents disagree; wait.",
    "confidence": 0.6,
    "supporting_evidence": ["RSI neutral"],
    "contradicting_evidence": ["13 of 15 agents HOLD"],
    "historical_failure_match": False,
}


def _fake_cli(tmp_path: Path, body: str) -> str:
    """Write an executable that records its argv/stdin and runs ``body``."""
    script = tmp_path / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys, time\n"
        f"open({str(tmp_path / 'argv.json')!r}, 'w').write(json.dumps(sys.argv[1:]))\n"
        f"open({str(tmp_path / 'stdin.txt')!r}, 'w').write(sys.stdin.read())\n"
        + body
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _ok_body(output: dict) -> str:
    payload = {
        "type": "result",
        "is_error": False,
        "structured_output": output,
        "usage": {"input_tokens": 12, "output_tokens": 34},
        "modelUsage": {"claude-opus-5-5": {}},
    }
    return f"print(json.dumps({payload!r}))\n"


# ── the CLI client ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_cli_client_sends_a_locked_down_request(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CLAUDE_CLI_PATH", _fake_cli(tmp_path, _ok_body(VALID)))

    result = await ClaudeCliClient().structured(
        system="SYSTEM", prompt="FACTS", schema=JUDGE_OUTPUT_SCHEMA, model="opus"
    )

    assert result.output == VALID
    assert result.model == "claude-opus-5-5"
    assert result.output_tokens == 34
    argv = json.loads((tmp_path / "argv.json").read_text())
    assert argv[:1] == ["-p"]
    assert argv[argv.index("--model") + 1] == "opus"
    assert argv[argv.index("--tools") + 1] == ""  # no tools at all
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert "--strict-mcp-config" in argv and "--no-session-persistence" in argv
    assert json.loads(argv[argv.index("--json-schema") + 1]) == JUDGE_OUTPUT_SCHEMA
    assert (tmp_path / "stdin.txt").read_text() == "FACTS"  # prompt via stdin, not argv


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("print(json.dumps({'is_error': True, 'result': 'usage limit reached'}))\n", "usage limit"),
        ("print('not json')\n", "non-JSON"),
        ("print(json.dumps({'is_error': False, 'result': 'text only'}))\n", "no structured output"),
        ("sys.stderr.write('auth failed'); sys.exit(2)\n", "exited with 2"),
    ],
)
async def test_cli_client_errors_are_raised(tmp_path, monkeypatch, body, message) -> None:
    monkeypatch.setenv("CLAUDE_CLI_PATH", _fake_cli(tmp_path, body))

    with pytest.raises(ClaudeCliError, match=message):
        await ClaudeCliClient().structured(system="S", prompt="P", schema={}, model="sonnet")


@pytest.mark.asyncio
async def test_cli_client_times_out_and_kills_the_process(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("CLAUDE_CLI_PATH", _fake_cli(tmp_path, "time.sleep(30)\n"))

    with pytest.raises(ClaudeCliError, match="did not answer"):
        await ClaudeCliClient().structured(
            system="S", prompt="P", schema={}, model="sonnet", timeout_s=0.5
        )


@pytest.mark.asyncio
async def test_cli_client_rejects_unknown_models() -> None:
    with pytest.raises(ClaudeCliError, match="Unsupported"):
        await ClaudeCliClient().structured(system="S", prompt="P", schema={}, model="gpt")


# ── provider selection and Judge behaviour ─────────────────────────────────────


@pytest.mark.asyncio
async def test_default_provider_is_ollama_without_a_setting(db_session) -> None:
    assert await judge_model_choice(db_session) == ("ollama", "sonnet")


@pytest.mark.asyncio
async def test_invalid_setting_values_fall_back_safely(db_session) -> None:
    db_session.add(Setting(key=JUDGE_AI_SETTING, value={"provider": "x", "claude_model": "y"}))
    await db_session.flush()
    assert await judge_model_choice(db_session) == ("ollama", "sonnet")


async def _decide(db_session, *, stop_loss: float):
    return await MasterTradeJudge(db_session)._generate_decision(
        direction="BUY",
        entry_price=100.0,
        stop_loss=stop_loss,
        take_profit=110.0,
        strategy_slug="ema-crossover",
        candidate=None,
        agent_summary={},
        market_comparison={},
        indicators_analysis={},
        trend_volume={"trend": "sideways"},
        news_analysis={},
        conflicts={"conflicts": [], "agreements": [], "direction_agreement": True},
        strategy_health=JudgeStrategyHealth(strategy_slug="ema-crossover"),
        strategy_stats={"total_trades": 0, "win_rate": 0.0},
    )


@pytest.mark.asyncio
async def test_judge_uses_claude_when_selected(db_session, monkeypatch) -> None:
    from app.ai import claude_cli as cli_module
    from app.ai.claude_cli import ClaudeResult

    db_session.add(Setting(key=JUDGE_AI_SETTING, value={"provider": "claude", "claude_model": "opus"}))
    await db_session.flush()
    calls: list[dict] = []

    async def fake_structured(**kwargs):
        calls.append(kwargs)
        return ClaudeResult(output=VALID, model="claude-opus-5-5", duration_ms=5, output_tokens=1, input_tokens=1)

    monkeypatch.setattr(cli_module.claude_cli, "structured", fake_structured)

    decision = await _decide(db_session, stop_loss=95.0)

    assert calls and calls[0]["model"] == "opus"
    assert calls[0]["schema"] is JUDGE_OUTPUT_SCHEMA
    assert "DETERMINISTIC VERDICT: APPROVED" in calls[0]["prompt"]
    # Claude made the verdict more cautious: APPROVED -> WAITING.
    assert decision.decision == "WAITING"
    assert decision.reason == "Agents disagree; wait."


@pytest.mark.asyncio
async def test_claude_cannot_upgrade_a_rejection(db_session, monkeypatch) -> None:
    from app.ai import claude_cli as cli_module
    from app.ai.claude_cli import ClaudeResult

    db_session.add(Setting(key=JUDGE_AI_SETTING, value={"provider": "claude", "claude_model": "opus"}))
    await db_session.flush()

    async def approve(**_kwargs):
        return ClaudeResult(
            output={**VALID, "decision": "APPROVED", "confidence": 0.99},
            model="claude-opus-5-5", duration_ms=5, output_tokens=1, input_tokens=1,
        )

    monkeypatch.setattr(cli_module.claude_cli, "structured", approve)

    decision = await _decide(db_session, stop_loss=150.0)  # invalid long stop

    assert decision.decision == "REJECTED"


@pytest.mark.asyncio
async def test_claude_failure_falls_back_to_deterministic_rules(db_session, monkeypatch) -> None:
    from app.ai import claude_cli as cli_module

    db_session.add(Setting(key=JUDGE_AI_SETTING, value={"provider": "claude", "claude_model": "opus"}))
    await db_session.flush()

    async def broken(**_kwargs):
        raise ClaudeCliError("usage limit reached")

    monkeypatch.setattr(cli_module.claude_cli, "structured", broken)

    decision = await _decide(db_session, stop_loss=150.0)

    assert decision.decision == "REJECTED"
    assert "Stop-loss must be below" in decision.reason


def test_judge_model_api_round_trip(client) -> None:
    from app.core.config import settings

    base = f"{settings.api_prefix}/ai/judge-model"
    response = client.put(base, json={"provider": "claude", "claude_model": "haiku"})
    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "claude" and body["claude_model"] == "haiku"
    assert "available" in body["claude"]
    assert client.put(base, json={"provider": "gpt"}).status_code == 422
    client.put(base, json={"provider": "ollama", "claude_model": "opus"})
    assert client.get(base).json()["provider"] == "ollama"
