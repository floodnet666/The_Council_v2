import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple, Type, TypeVar
import httpx
from dotenv import load_dotenv
from pydantic import BaseModel

from utils.logging_config import logger

load_dotenv()

T = TypeVar("T", bound=BaseModel)

LLAMA_BASE_URL = os.getenv("LLAMA_BASE_URL", "http://127.0.0.1:8089").rstrip("/")
LLAMA_MODEL = os.getenv("LLAMA_MODEL", os.getenv("OLLAMA_MODEL", "local-model"))
LLAMA_TIMEOUT_S = float(os.getenv("LLAMA_TIMEOUT_S", "90.0"))

_THINK_BLOCK_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


@dataclass
class LLMTextResponse:
    """Lightweight message wrapper compatible with `.content` callers."""

    content: str
    reasoning: Optional[str] = None
    decode_tps: Optional[float] = None
    elapsed_s: float = 0.0


@dataclass
class StructuredLLMResult:
    """Result container for schema/grammar-constrained LLM generation."""

    parsed: Optional[Any] = None
    raw_text: str = ""
    reasoning: Optional[str] = None
    error: Optional[str] = None
    decode_tps: Optional[float] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    elapsed_s: float = 0.0


def _strip_thinking_and_extract_json(text: str) -> Tuple[str, Optional[str]]:
    """Strip <think>...</think> blocks and markdown code fences before JSON validation."""
    reasoning_parts = [m.strip() for m in _THINK_BLOCK_RE.findall(text or "") if m.strip()]
    cleaned = _THINK_BLOCK_RE.sub("", text or "").strip()
    # Handle unclosed <think> if max_tokens truncated mid-reasoning
    if "<think>" in cleaned and "</think>" not in cleaned:
        cleaned = cleaned.split("<think>", 1)[0].strip()

    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    if cleaned and not cleaned.startswith("{"):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]

    reasoning = "\n".join(reasoning_parts) if reasoning_parts else None
    return cleaned, reasoning


class LlamaCppClient:
    """Async OpenAI-compatible HTTP client for llama-server.exe with GBNF and JSON Schema support."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout_s: float = LLAMA_TIMEOUT_S,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.base_url = (base_url or os.getenv("LLAMA_BASE_URL", LLAMA_BASE_URL)).rstrip("/")
        self.model = model or os.getenv("LLAMA_MODEL", LLAMA_MODEL)
        self.timeout_s = timeout_s
        self._transport = transport

    def _make_client(self) -> httpx.AsyncClient:
        kwargs: Dict[str, Any] = {"timeout": httpx.Timeout(self.timeout_s, connect=10.0)}
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def health_check(self) -> bool:
        try:
            async with self._make_client() as client:
                resp = await client.get(f"{self.base_url}/health")
                return resp.status_code == 200
        except Exception:
            return False

    async def ainvoke(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.1,
        max_tokens: int = 1024,
        enable_thinking: Optional[bool] = None,
    ) -> LLMTextResponse:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if enable_thinking is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}

        t0 = time.perf_counter()
        async with self._make_client() as client:
            resp = await client.post(f"{self.base_url}/v1/chat/completions", json=payload)
        elapsed = time.perf_counter() - t0
        if resp.status_code != 200:
            raise RuntimeError(f"llama-server HTTP {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        raw_content = msg.get("content") or ""
        reasoning = msg.get("reasoning_content")
        cleaned, think_text = _strip_thinking_and_extract_json(raw_content) if "<think>" in raw_content else (raw_content.strip(), None)
        if not reasoning:
            reasoning = think_text
        timings = data.get("timings") or {}
        return LLMTextResponse(
            content=cleaned,
            reasoning=reasoning,
            decode_tps=timings.get("predicted_per_second"),
            elapsed_s=elapsed,
        )

    async def generate_structured(
        self,
        prompt: str,
        schema_cls: Type[T],
        system_prompt: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        grammar: Optional[str] = None,
        enable_thinking: Optional[bool] = None,
        temperature: float = 0.0,
        max_tokens: int = 1536,
    ) -> StructuredLLMResult:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if enable_thinking is not None:
            payload["chat_template_kwargs"] = {"enable_thinking": enable_thinking}

        if grammar is not None:
            payload["grammar"] = grammar
        elif json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema_cls.__name__,
                    "strict": True,
                    "schema": json_schema,
                },
            }

        t0 = time.perf_counter()
        try:
            async with self._make_client() as client:
                resp = await client.post(f"{self.base_url}/v1/chat/completions", json=payload)
        except httpx.TimeoutException as exc:
            elapsed = time.perf_counter() - t0
            logger.error(f"[LlamaCppClient] Timeout error: {exc}")
            return StructuredLLMResult(parsed=None, error=f"TIMEOUT: {exc}", elapsed_s=elapsed)
        except (httpx.ConnectError, httpx.NetworkError) as exc:
            elapsed = time.perf_counter() - t0
            logger.error(f"[LlamaCppClient] Connection error: {exc}")
            return StructuredLLMResult(parsed=None, error=f"CONNECTION_ERROR: {exc}", elapsed_s=elapsed)
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            logger.error(f"[LlamaCppClient] Request error: {exc}")
            return StructuredLLMResult(parsed=None, error=str(exc), elapsed_s=elapsed)

        elapsed = time.perf_counter() - t0
        if resp.status_code != 200:
            err = f"llama-server HTTP {resp.status_code}: {resp.text[:300]}"
            logger.error(f"[LlamaCppClient] {err}")
            return StructuredLLMResult(parsed=None, error=err, elapsed_s=elapsed)

        try:
            data = resp.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            raw_content = msg.get("content") or ""
            reasoning_content = msg.get("reasoning_content")
            json_str, think_text = _strip_thinking_and_extract_json(raw_content)
            reasoning = reasoning_content or think_text

            timings = data.get("timings") or {}
            usage = data.get("usage") or {}

            if not json_str:
                return StructuredLLMResult(
                    parsed=None,
                    raw_text=raw_content,
                    reasoning=reasoning,
                    error="Empty JSON output from model.",
                    decode_tps=timings.get("predicted_per_second"),
                    prompt_tokens=usage.get("prompt_tokens"),
                    completion_tokens=usage.get("completion_tokens"),
                    elapsed_s=elapsed,
                )

            obj = json.loads(json_str)
            parsed = schema_cls.model_validate(obj)
            return StructuredLLMResult(
                parsed=parsed,
                raw_text=json_str,
                reasoning=reasoning,
                error=None,
                decode_tps=timings.get("predicted_per_second"),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                elapsed_s=elapsed,
            )
        except Exception as exc:
            return StructuredLLMResult(
                parsed=None,
                raw_text=locals().get("raw_content", ""),
                reasoning=locals().get("reasoning"),
                error=f"Structured parse error: {exc}",
                elapsed_s=elapsed,
            )


class LLMEngine:
    def __init__(self):
        self.llm = LlamaCppClient()

    def get_llm(self) -> LlamaCppClient:
        return self.llm


llm_engine = LLMEngine()
