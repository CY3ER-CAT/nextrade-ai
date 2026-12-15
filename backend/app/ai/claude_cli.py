"""Claude as the Judge model, through the local Claude Code CLI.

This uses the ``claude`` command already signed in on this machine, so a
Claude Pro/Max subscription works without an API key. Each call is a single
headless request (``claude -p``) with:

- no tools, no MCP servers, no project or user settings, no saved session;
- a JSON schema, so the answer is structured output, never free text;
- a hard timeout, after which the process is killed.

Calls count against the subscription's usage limits. On any failure the
caller falls back to the deterministic Judge (fail closed).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.logging import get_logger

logger = get_logger(__name__)

CLAUDE_MODELS = ("sonnet", "opus", "haiku")
DEFAULT_TIMEOUT_S = 120.0


class ClaudeCliError(RuntimeError):
    pass


@dataclass(slots=True)
class ClaudeResult:
    output: dict[str, Any]
    model: str
    duration_ms: int
    output_tokens: int
    input_tokens: int


def _find_cli() -> str | None:
    configured = os.getenv("CLAUDE_CLI_PATH")
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("claude")
    if found:
        return found
    # Background services (e.g. started by scripts/start.sh) may lack ~/.local/bin on PATH.
    fallback = Path.home() / ".local" / "bin" / "claude"
    return str(fallback) if fallback.is_file() else None


class ClaudeCliClient:
    def __init__(self) -> None:
        # One request at a time keeps usage predictable.
        self._lock = asyncio.Lock()

    def cli_path(self) -> str | None:
        return _find_cli()

    async def status(self) -> dict[str, Any]:
        path = self.cli_path()
        if path is None:
            return {"available": False, "reason": "The claude command was not found."}
        try:
            process = await asyncio.create_subprocess_exec(
                path, "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(process.communicate(), timeout=15)
        except Exception as exc:
            return {"available": False, "path": path, "reason": str(exc)}
        return {
            "available": process.returncode == 0,
            "path": path,
            "version": stdout.decode(errors="replace").strip(),
        }

    async def structured(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str = "sonnet",
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> ClaudeResult:
        if model not in CLAUDE_MODELS:
            raise ClaudeCliError(f"Unsupported Claude model {model!r}")
        path = self.cli_path()
        if path is None:
            raise ClaudeCliError("The claude command was not found.")
        args = [
            path,
            "-p",
            "--output-format", "json",
            "--model", model,
            "--tools", "",
            "--strict-mcp-config",
            "--setting-sources", "",
            "--no-session-persistence",
            "--system-prompt", system,
            "--json-schema", json.dumps(schema),
        ]
        async with self._lock:
            started = time.perf_counter()
            process = await asyncio.create_subprocess_exec(
                *args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # A neutral directory: never pick up a project's CLAUDE.md.
                cwd=tempfile.gettempdir(),
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(prompt.encode()), timeout=timeout_s
                )
            except asyncio.TimeoutError as exc:
                process.kill()
                await process.wait()
                raise ClaudeCliError(f"Claude did not answer within {timeout_s:.0f}s") from exc
            duration_ms = int((time.perf_counter() - started) * 1000)

        if process.returncode != 0:
            detail = (stderr or stdout).decode(errors="replace").strip()[:300]
            raise ClaudeCliError(f"claude exited with {process.returncode}: {detail}")
        try:
            body = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise ClaudeCliError("claude returned non-JSON output") from exc
        if body.get("is_error"):
            raise ClaudeCliError(str(body.get("result") or body.get("subtype") or "error")[:300])
        output = body.get("structured_output")
        if not isinstance(output, dict):
            raise ClaudeCliError("claude returned no structured output")

        usage = body.get("usage") or {}
        return ClaudeResult(
            output=output,
            model=next(iter(body.get("modelUsage") or {}), model),
            duration_ms=duration_ms,
            output_tokens=int(usage.get("output_tokens") or 0),
            input_tokens=int(usage.get("input_tokens") or 0),
        )


claude_cli = ClaudeCliClient()
