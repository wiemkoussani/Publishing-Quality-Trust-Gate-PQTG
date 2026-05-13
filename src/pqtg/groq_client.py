from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

import requests


class GroqError(RuntimeError):
    pass


@dataclass(frozen=True)
class GroqConfig:
    enabled: bool
    base_url: str
    model: str
    timeout_seconds: int
    max_retries: int


class GroqClient:
    """
    Minimal OpenAI-compatible chat client for Groq.
    Endpoint: POST {base_url}/chat/completions
    """

    def __init__(self, api_key: str, cfg: GroqConfig):
        self._api_key = api_key
        self._cfg = cfg

    def chat_json(self, *, system: str, user: str, response_json_schema_hint: str | None = None) -> dict[str, Any]:
        if not self._cfg.enabled:
            raise GroqError("Groq is disabled in config.")
        if not self._api_key:
            raise GroqError("Missing GROQ_API_KEY.")

        url = self._cfg.base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

        # We keep this compatible with OpenAI-style APIs; Groq supports this shape.
        payload: dict[str, Any] = {
            "model": self._cfg.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }

        last_err: Exception | None = None
        for attempt in range(self._cfg.max_retries + 1):
            try:
                r = requests.post(url, headers=headers, data=json.dumps(payload), timeout=self._cfg.timeout_seconds)
                if r.status_code >= 400:
                    raise GroqError(f"Groq HTTP {r.status_code}: {r.text[:500]}")
                data = r.json()
                content = data["choices"][0]["message"]["content"]

                # Expect the assistant to output JSON only. Be forgiving about surrounding text.
                parsed = _extract_first_json_object(content)
                if not isinstance(parsed, dict):
                    raise GroqError("Groq response JSON was not an object.")
                return parsed
            except Exception as e:
                last_err = e
                if attempt >= self._cfg.max_retries:
                    break
                time.sleep(0.4 * (attempt + 1))

        raise GroqError(str(last_err) if last_err else "Groq request failed.")


def _extract_first_json_object(text: str) -> Any:
    text = text.strip()
    if text.startswith("{") and text.endswith("}"):
        return json.loads(text)

    start = text.find("{")
    if start == -1:
        raise GroqError("No JSON object found in response.")

    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                candidate = text[start : i + 1]
                return json.loads(candidate)

    raise GroqError("Unclosed JSON object in response.")

