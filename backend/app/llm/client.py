"""Minimal LLM client for Anthropic and OpenAI-compatible APIs."""

import http.client
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

Model = TypeVar("Model", bound=BaseModel)


class LLMError(Exception):
    pass


# Longest wait honoured from a 429/5xx response's Retry-After header.
MAX_RETRY_WAIT = 60.0


def retry_wait(headers: Any, default: float) -> float:
    """Seconds to wait before retrying: Retry-After if usable, else the default."""

    value = headers.get("Retry-After") if headers is not None else None

    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return default

    return min(max(seconds, 0.0), MAX_RETRY_WAIT)


@dataclass
class Completion:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLM(Protocol):
    def complete(self, system: str, prompt: str) -> Completion: ...


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    def add(self, completion: Completion) -> None:
        self.calls += 1
        self.input_tokens += completion.input_tokens
        self.output_tokens += completion.output_tokens

    def cost(self) -> float | None:
        """Estimated USD, or None unless prices per million tokens are configured."""

        input_price = os.getenv("LLM_INPUT_COST_PER_MTOK")
        output_price = os.getenv("LLM_OUTPUT_COST_PER_MTOK")

        if not input_price or not output_price:
            return None

        return (
            self.input_tokens * float(input_price)
            + self.output_tokens * float(output_price)
        ) / 1_000_000


class HTTPClient:
    DEFAULT_BASE_URLS = {
        "anthropic": "https://api.anthropic.com/v1",
        "openai": "https://api.openai.com/v1",
    }

    def __init__(
        self,
        provider: str,
        model: str,
        api_key: str,
        base_url: str | None = None,
        max_tokens: int = 8000,
        timeout: int = 300,
        retries: int = 6,
    ):
        if provider not in self.DEFAULT_BASE_URLS:
            raise LLMError("LLM_PROVIDER must be 'anthropic' or 'openai'.")

        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.base_url = (base_url or self.DEFAULT_BASE_URLS[provider]).rstrip("/")
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.retries = retries

    @classmethod
    def from_env(cls) -> "HTTPClient":
        provider = os.getenv("LLM_PROVIDER", "anthropic")
        model = os.getenv("LLM_MODEL")
        api_key = os.getenv("LLM_API_KEY")

        if not model or not api_key:
            raise LLMError("Set LLM_MODEL and LLM_API_KEY (see .env.example).")

        return cls(
            provider,
            model,
            api_key,
            os.getenv("LLM_BASE_URL") or None,
            int(os.getenv("LLM_MAX_TOKENS") or 8000),
        )

    def complete(self, system: str, prompt: str) -> Completion:
        user = {"role": "user", "content": prompt}

        if self.provider == "anthropic":
            data = self._post(
                "/messages",
                {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                {
                    "model": self.model,
                    "max_tokens": self.max_tokens,
                    "system": system,
                    "messages": [user],
                },
            )
            text = "".join(
                block.get("text", "")
                for block in data.get("content", [])
                if block.get("type") == "text"
            )
            truncated = data.get("stop_reason") == "max_tokens"
            usage = data.get("usage") or {}
            tokens = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
        else:
            limit = (
                "max_completion_tokens"
                if "api.openai.com" in self.base_url
                else "max_tokens"
            )
            data = self._post(
                "/chat/completions",
                {"Authorization": f"Bearer {self.api_key}"},
                {
                    "model": self.model,
                    limit: self.max_tokens,
                    "messages": [{"role": "system", "content": system}, user],
                },
            )

            try:
                choice = data["choices"][0]
                text = choice["message"]["content"] or ""
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMError("Unexpected response from the LLM API.") from exc

            truncated = choice.get("finish_reason") == "length"
            usage = data.get("usage") or {}
            tokens = (
                usage.get("prompt_tokens", 0),
                usage.get("completion_tokens", 0),
            )

        if truncated:
            raise LLMError("The model hit its output limit; raise LLM_MAX_TOKENS.")

        return Completion(text, *tokens)

    def _post(
        self, path: str, headers: dict[str, str], body: dict[str, Any]
    ) -> dict[str, Any]:
        request = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(body).encode(),
            # Some providers (Groq, behind Cloudflare) reject urllib's default
            # User-Agent with "403 error code: 1010".
            headers={
                "Content-Type": "application/json",
                "User-Agent": "DevResearch/1.0",
                **headers,
            },
            method="POST",
        )

        for attempt in range(self.retries):
            wait = float(2**attempt)

            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode(errors="replace")[:500]
                error = LLMError(f"LLM API returned {exc.code}: {detail}")

                if exc.code != 429 and exc.code < 500:
                    raise error from exc

                # Rate-limited free tiers (e.g. Groq) say how long to wait.
                wait = retry_wait(exc.headers, wait)
            except (OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
                error = LLMError(f"LLM API request failed: {exc}")

            if attempt + 1 < self.retries:
                time.sleep(wait)

        raise error


def extract_json(text: str) -> Any:
    """Find the first JSON object in a model reply (with or without fences)."""

    decoder = json.JSONDecoder()
    start = text.find("{")

    while start != -1:
        try:
            return decoder.raw_decode(text, start)[0]
        except json.JSONDecodeError:
            start = text.find("{", start + 1)

    raise ValueError("No JSON object found in the reply.")


def ask_json(
    llm: LLM,
    usage: Usage,
    system: str,
    prompt: str,
    schema: type[Model],
    attempts: int = 2,
) -> Model:
    """Request a reply matching `schema`, giving the model one chance to repair it."""

    system = (
        f"{system}\n\nReply with one JSON object matching this JSON Schema, "
        f"and nothing else:\n{json.dumps(schema.model_json_schema())}"
    )
    request = prompt
    error: Exception | None = None

    for _ in range(attempts):
        completion = llm.complete(system, request)
        usage.add(completion)

        try:
            return schema.model_validate(extract_json(completion.text))
        except (ValueError, ValidationError) as exc:
            error = exc
            request = (
                f"{prompt}\n\nYour previous reply was invalid: {str(exc)[:800]}\n"
                "Send corrected JSON only."
            )

    raise LLMError(f"Model did not return a valid {schema.__name__}: {error}")
