"""One client for any OpenAI-compatible endpoint, local by default.

The zero-cost rule means the default endpoint is a model running on the same
machine: llama-server or ollama, both of which expose /v1/chat/completions.
Nothing in this file contacts a paid service, and no API key is required when
the endpoint is local.

    llama-server -m models/gemma-4-e2b-q4.gguf -c 8192 -t 2 --port 8080
    export TRUELINE_LLM_URL=http://127.0.0.1:8080/v1
"""
from __future__ import annotations

import json
import os
import time
import urllib.parse
import urllib.request

BASE_URL = os.environ.get("TRUELINE_LLM_URL", "http://127.0.0.1:8080/v1")
MODEL = os.environ.get("TRUELINE_LLM_MODEL", "local")
TIMEOUT = int(os.environ.get("TRUELINE_LLM_TIMEOUT", "300"))


class LLMError(RuntimeError):
    pass


class Usage:
    """What this process spent on model calls, counted where the call is made.

    A record that prints `metered_calls: 0` as a constant is a claim about the code that no
    run can contradict: add a model call to the gate path tomorrow and every record still
    says zero, and every test that asserts the constant still passes. So the count lives
    here, at the one place a call can happen, and a record reads it instead of asserting it.

    `metered_calls` counts only calls to an endpoint that is not on this machine. A local
    llama-server is a call and not a metered one, and a record that blurred the two would be
    right about the money and wrong about the work.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.calls = 0
        self.metered_calls = 0
        self.tokens_in = 0
        self.tokens_out = 0

    def as_dict(self) -> dict:
        return {"calls": self.calls, "metered_calls": self.metered_calls,
                "tokens_in": self.tokens_in, "tokens_out": self.tokens_out}


usage = Usage()

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def is_metered(base_url: str) -> bool:
    """Whether this endpoint is somewhere other than the machine the run is on."""
    host = urllib.parse.urlparse(base_url).hostname or ""
    return host not in LOCAL_HOSTS


def chat(messages: list[dict], temperature: float = 0.0, max_tokens: int = 400,
         retries: int = 2) -> str:
    body = json.dumps({
        "model": MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }).encode()
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            f"{BASE_URL}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.loads(r.read().decode())
            # Counted here, at the only place a call can happen, so a record can read the
            # count rather than assert it.
            usage.calls += 1
            if is_metered(BASE_URL):
                usage.metered_calls += 1
            u = data.get("usage") or {}
            usage.tokens_in += int(u.get("prompt_tokens") or 0)
            usage.tokens_out += int(u.get("completion_tokens") or 0)
            return data["choices"][0]["message"]["content"]
        except (TimeoutError, KeyError, json.JSONDecodeError, OSError) as exc:
            last = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise LLMError(f"local model unreachable at {BASE_URL}: {last}. "
                   "Start llama-server or ollama, or set TRUELINE_LLM_URL.")


def available() -> bool:
    try:
        req = urllib.request.Request(f"{BASE_URL}/models", method="GET")
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False
