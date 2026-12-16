from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.database.session import SessionLocal
from app.models.entities import InferenceLog

logger = get_logger(__name__)

FAST_PROFILE = {
    "think": False,
    "num_predict": 128,
    "temperature": 0.1,
    "timeout_s": settings.ollama_fast_timeout_s,
}
DEEP_PROFILE = {
    "think": True,
    "num_predict": 1024,
    "temperature": 1.0,
    "timeout_s": settings.ollama_deep_timeout_s,
}
DEEP_MIN_TOKENS = 512
DEEP_MAX_TOKENS = 1536


class OllamaError(RuntimeError):
    """Raised when the local model cannot produce a usable response."""


@dataclass(slots=True)
class InferenceResult:
    mode: str
    model: str
    content: str
    thinking: str
    done_reason: str
    eval_count: int
    prompt_eval_count: int
    duration_ms: int
    ttft_ms: int | None
    truncated: bool
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def tokens_per_second(self) -> float:
        if self.duration_ms <= 0 or self.eval_count <= 0:
            return 0.0
        return round(self.eval_count / (self.duration_ms / 1000), 2)

    def as_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "model": self.model,
            "content": self.content,
            "thinking": self.thinking,
            "done_reason": self.done_reason,
            "eval_count": self.eval_count,
            "prompt_eval_count": self.prompt_eval_count,
            "duration_ms": self.duration_ms,
            "ttft_ms": self.ttft_ms,
            "truncated": self.truncated,
            "tokens_per_second": self.tokens_per_second,
        }


def _strip_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _parse_json(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


class OllamaClient:
    """Single shared inference client with a strict serial queue.

    The local runner has effectively one parallel slot on a 16 GB machine, so
    every call is serialised. FAST is the default; DEEP is reserved for
    multi-step reasoning and is given a larger token budget.
    """

    def __init__(self) -> None:
        self.base_url = settings.ollama_url.rstrip("/")
        self.model = settings.ollama_model
        self.fast = dict(FAST_PROFILE)
        self.deep = dict(DEEP_PROFILE)
        self._client: httpx.AsyncClient | None = None
        # An httpx client is bound to the event loop that created it.
        self._client_loop: asyncio.AbstractEventLoop | None = None
        self._queue = asyncio.Semaphore(1)
        self._pending = 0
        self._metrics: dict[str, Any] = {
            "fast_requests": 0,
            "deep_requests": 0,
            "errors": 0,
            "truncated": 0,
            "fast_total_ms": 0,
            "deep_total_ms": 0,
            "last_success": None,
            "last_error": None,
        }

    async def client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if self._client is None or self._client.is_closed or self._client_loop is not loop:
            self._client_loop = loop
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=httpx.Timeout(
                    max(self.deep["timeout_s"], self.fast["timeout_s"]) + 10,
                    connect=5.0,
                ),
                headers={"Content-Type": "application/json"},
            )
        return self._client

    async def close(self) -> None:
        client, loop = self._client, self._client_loop
        self._client = None
        self._client_loop = None
        if client is None or client.is_closed:
            return
        if loop is asyncio.get_running_loop():
            await client.aclose()
        # A client from another (finished) loop cannot be closed here; its
        # connections died with that loop, so dropping the reference is enough.

    def configure(self, fast: dict[str, Any] | None = None, deep: dict[str, Any] | None = None) -> None:
        for profile, update in ((self.fast, fast), (self.deep, deep)):
            for key in ("num_predict", "temperature", "timeout_s"):
                value = (update or {}).get(key)
                # Values saved by older versions were not validated; a bad one
                # must not stop the app from starting.
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    profile[key] = value
        self.fast["num_predict"] = int(max(16, min(int(self.fast["num_predict"]), 512)))
        self.deep["num_predict"] = int(
            max(DEEP_MIN_TOKENS, min(int(self.deep["num_predict"]), DEEP_MAX_TOKENS))
        )
        self.fast["think"] = False
        self.deep["think"] = True

    async def use(self, base_url: Any = None, model: Any = None) -> None:
        """Switch endpoint or model; the next request uses the new values."""
        if isinstance(model, str) and model.strip():
            self.model = model.strip()
        if isinstance(base_url, str) and base_url.startswith(("http://", "https://")):
            base_url = base_url.rstrip("/")
            if base_url != self.base_url:
                self.base_url = base_url
                await self.close()  # the HTTP client is bound to the old URL

    async def health(self) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            http = await self.client()
            response = await http.get("/api/tags", timeout=5.0)
            response.raise_for_status()
            payload = response.json()
            models = [item.get("name") for item in payload.get("models", [])]
            available = self.model in models
            version = None
            try:
                version_response = await http.get("/api/version", timeout=5.0)
                version = version_response.json().get("version")
            except Exception:
                version = None
            latency = round((time.perf_counter() - started) * 1000)
            return {
                "connected": True,
                "model": self.model,
                "available": available,
                "models": models,
                "version": version,
                "latency_ms": latency,
                "base_url": self.base_url,
            }
        except Exception as exc:
            return {
                "connected": False,
                "model": self.model,
                "available": False,
                "models": [],
                "version": None,
                "latency_ms": round((time.perf_counter() - started) * 1000),
                "base_url": self.base_url,
                "error": str(exc),
            }

    async def warm(self) -> bool:
        try:
            await self.chat(
                [{"role": "user", "content": "Reply with OK."}],
                mode="FAST",
                num_predict=4,
                temperature=0.0,
                log=False,
            )
            return True
        except Exception as exc:
            logger.warning("Warm-up failed: %s", exc)
            return False

    def _options(self, mode: str, num_predict: int | None, temperature: float | None) -> dict[str, Any]:
        profile = self.fast if mode == "FAST" else self.deep
        options: dict[str, Any] = {
            "num_predict": int(num_predict or profile["num_predict"]),
            "num_ctx": settings.ollama_num_ctx,
        }
        temp = profile["temperature"] if temperature is None else temperature
        if temp is not None:
            options["temperature"] = float(temp)
        return options

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        mode: str = "FAST",
        num_predict: int | None = None,
        temperature: float | None = None,
        json_mode: bool = False,
        timeout_s: float | None = None,
        keep_alive: str = "30m",
        log: bool = True,
        allow_deep_retry: bool = False,
    ) -> InferenceResult:
        mode = "DEEP" if str(mode).upper() == "DEEP" else "FAST"
        profile = self.fast if mode == "FAST" else self.deep
        cap = int(num_predict or profile["num_predict"])
        if mode == "DEEP":
            cap = max(DEEP_MIN_TOKENS, min(cap, DEEP_MAX_TOKENS))
        started = time.perf_counter()
        self._pending += 1
        waiting = True
        try:
            async with self._queue:
                waiting = False
                self._pending -= 1
                result = await self._single_call(
                    messages,
                    mode=mode,
                    num_predict=cap,
                    temperature=temperature,
                    json_mode=json_mode,
                    timeout_s=timeout_s or profile["timeout_s"],
                    keep_alive=keep_alive,
                    started=started,
                )
                if (
                    mode == "DEEP"
                    and allow_deep_retry
                    and result.truncated
                    and not result.content
                    and cap < DEEP_MAX_TOKENS
                ):
                    logger.info("DEEP response consumed by thinking; retrying with %s tokens", DEEP_MAX_TOKENS)
                    result = await self._single_call(
                        messages,
                        mode=mode,
                        num_predict=DEEP_MAX_TOKENS,
                        temperature=temperature,
                        json_mode=json_mode,
                        timeout_s=max(float(timeout_s or profile["timeout_s"]), 120.0),
                        keep_alive=keep_alive,
                        started=time.perf_counter(),
                    )
        except Exception:
            self._metrics["errors"] += 1
            self._metrics["last_error"] = datetime.now(timezone.utc).isoformat()
            raise
        finally:
            if waiting:  # failed or cancelled before its turn came
                self._pending -= 1

        key = "fast_requests" if mode == "FAST" else "deep_requests"
        self._metrics[key] += 1
        total_key = "fast_total_ms" if mode == "FAST" else "deep_total_ms"
        self._metrics[total_key] += result.duration_ms
        if result.truncated:
            self._metrics["truncated"] += 1
        self._metrics["last_success"] = datetime.now(timezone.utc).isoformat()
        if log:
            await self._log_inference(result)
        return result

    async def _single_call(
        self,
        messages: list[dict[str, str]],
        *,
        mode: str,
        num_predict: int,
        temperature: float | None,
        json_mode: bool,
        timeout_s: float,
        keep_alive: str,
        started: float,
    ) -> InferenceResult:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "think": bool(self.fast["think"] if mode == "FAST" else self.deep["think"]),
            "stream": False,
            "keep_alive": keep_alive,
            "options": self._options(mode, num_predict, temperature),
        }
        if json_mode:
            payload["format"] = "json"
        http = await self.client()
        response = await http.post("/api/chat", json=payload, timeout=timeout_s)
        if response.status_code >= 400:
            raise OllamaError(f"Ollama returned {response.status_code}: {response.text[:300]}")
        body = response.json()
        message = body.get("message") or {}
        content = _strip_text(message.get("content"))
        thinking = _strip_text(message.get("thinking"))
        done_reason = str(body.get("done_reason") or "")
        eval_count = int(body.get("eval_count") or 0)
        duration_ms = int((time.perf_counter() - started) * 1000)
        truncated = done_reason == "length" or (eval_count >= num_predict and not content)
        if not content and truncated and mode == "FAST":
            content = ""
        return InferenceResult(
            mode=mode,
            model=self.model,
            content=content,
            thinking=thinking,
            done_reason=done_reason,
            eval_count=eval_count,
            prompt_eval_count=int(body.get("prompt_eval_count") or 0),
            duration_ms=duration_ms,
            ttft_ms=None,
            truncated=truncated,
            raw=body,
        )

    async def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        mode: str = "FAST",
        num_predict: int | None = None,
        timeout_s: float | None = None,
        log: bool = True,
    ) -> tuple[dict[str, Any] | None, InferenceResult]:
        result = await self.chat(
            messages,
            mode=mode,
            num_predict=num_predict,
            json_mode=True,
            timeout_s=timeout_s,
            log=log,
        )
        parsed = _parse_json(result.content)
        if parsed is None and result.truncated and mode == "FAST":
            result = await self.chat(
                messages,
                mode=mode,
                num_predict=256,
                json_mode=True,
                timeout_s=timeout_s,
                log=log,
            )
            parsed = _parse_json(result.content)
        return parsed, result

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        mode: str = "DEEP",
        num_predict: int | None = None,
        temperature: float | None = None,
        timeout_s: float | None = None,
        keep_alive: str = "30m",
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield normalised streaming chunks, then a final summary chunk."""
        mode = "DEEP" if str(mode).upper() == "DEEP" else "FAST"
        profile = self.deep if mode == "DEEP" else self.fast
        cap = int(num_predict or profile["num_predict"])
        if mode == "DEEP":
            cap = max(DEEP_MIN_TOKENS, min(cap, DEEP_MAX_TOKENS))
        payload = {
            "model": self.model,
            "messages": messages,
            "think": bool(profile["think"]),
            "stream": True,
            "keep_alive": keep_alive,
            "options": self._options(mode, cap, temperature),
        }
        started = time.perf_counter()
        first_token_at: float | None = None
        content_parts: list[str] = []
        thinking_parts: list[str] = []
        eval_count = 0
        done_reason = ""
        self._pending += 1
        waiting = True
        try:
            async with self._queue:
                waiting = False
                self._pending -= 1
                http = await self.client()
                async with http.stream(
                    "POST", "/api/chat", json=payload, timeout=timeout_s or profile["timeout_s"]
                ) as response:
                    if response.status_code >= 400:
                        text = await response.aread()
                        raise OllamaError(f"Ollama stream failed {response.status_code}: {text[:200]}")
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        chunk = json.loads(line)
                        message = chunk.get("message") or {}
                        delta = _strip_text(message.get("content"))
                        thinking_delta = _strip_text(message.get("thinking"))
                        if first_token_at is None and (delta or thinking_delta):
                            first_token_at = time.perf_counter()
                        if delta:
                            content_parts.append(delta)
                        if thinking_delta:
                            thinking_parts.append(thinking_delta)
                        if chunk.get("done"):
                            eval_count = int(chunk.get("eval_count") or 0)
                            done_reason = str(chunk.get("done_reason") or "")
                        yield {
                            "type": "delta",
                            "content": delta,
                            "thinking": thinking_delta,
                            "done": bool(chunk.get("done")),
                        }
        finally:
            if waiting:  # failed or cancelled before its turn came
                self._pending -= 1

        ttft_ms = int((first_token_at - started) * 1000) if first_token_at else None
        result = InferenceResult(
            mode=mode,
            model=self.model,
            content="".join(content_parts).strip(),
            thinking="".join(thinking_parts).strip(),
            done_reason=done_reason,
            eval_count=eval_count,
            prompt_eval_count=0,
            duration_ms=int((time.perf_counter() - started) * 1000),
            ttft_ms=ttft_ms,
            truncated=done_reason == "length",
        )
        key = "fast_requests" if mode == "FAST" else "deep_requests"
        self._metrics[key] += 1
        if result.truncated:
            self._metrics["truncated"] += 1
        self._metrics["last_success"] = datetime.now(timezone.utc).isoformat()
        await self._log_inference(result)
        yield {"type": "done", "result": result.as_dict()}

    async def _log_inference(self, result: InferenceResult) -> None:
        try:
            async with SessionLocal() as session:
                session.add(
                    InferenceLog(
                        mode=result.mode,
                        model=result.model,
                        prompt_tokens=result.prompt_eval_count,
                        output_tokens=result.eval_count,
                        thinking_chars=len(result.thinking),
                        content_chars=len(result.content),
                        duration_ms=result.duration_ms,
                        ttft_ms=result.ttft_ms,
                        status="TRUNCATED" if result.truncated else "OK",
                        done_reason=result.done_reason,
                    )
                )
                await session.commit()
        except Exception as exc:  # telemetry must never break inference
            logger.debug("Inference log write failed: %s", exc)

    def snapshot(self) -> dict[str, Any]:
        fast_count = self._metrics["fast_requests"]
        deep_count = self._metrics["deep_requests"]
        fast_avg = (
            round(self._metrics["fast_total_ms"] / fast_count) if fast_count else 0
        )
        deep_avg = (
            round(self._metrics["deep_total_ms"] / deep_count) if deep_count else 0
        )
        return {
            "base_url": self.base_url,
            "model": self.model,
            "queue_depth": self._pending,
            "fast_requests": fast_count,
            "deep_requests": deep_count,
            "errors": self._metrics["errors"],
            "truncated": self._metrics["truncated"],
            "avg_fast_ms": fast_avg,
            "avg_deep_ms": deep_avg,
            "last_success": self._metrics["last_success"],
            "last_error": self._metrics["last_error"],
            "fast_profile": dict(self.fast),
            "deep_profile": dict(self.deep),
            "serial_queue": True,
        }


ollama_client = OllamaClient()
