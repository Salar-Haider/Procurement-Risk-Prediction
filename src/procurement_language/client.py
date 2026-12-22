"""Bounded, local-only Ollama adapter. No prompt logging, tools or cloud endpoints."""
import json
import os
import re
import threading
import time
from dataclasses import dataclass
import httpx
from pydantic import ValidationError

MODELS = ("llama3.2:1b", "llama3.2:3b", "qwen2.5:1.5b", "qwen2.5:3b", "mistral:7b")
BASE = "http://127.0.0.1:11434"
MAX_BODY = 256 * 1024


def strict_json(value):
    def pairs(items):
        result = {}
        for key, val in items:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = val
        return result
    def reject(_):
        raise ValueError("Non-finite JSON")
    return json.loads(value, object_pairs_hook=pairs, parse_constant=reject)


@dataclass
class Reply:
    status: str
    data: object = None
    seconds: float = 0.
    digest: str | None = None
    eval_count: int | None = None
    eval_duration: int | None = None


class Ollama:
    def __init__(self, model="llama3.2:3b", *, enabled=True, transport=None, timeout=90):
        if model not in MODELS:
            raise ValueError("Choose an approved local model tag")
        self.model, self.enabled = model, enabled
        self.transport, self.timeout = transport, timeout
        self.gate = threading.BoundedSemaphore(1)

    def _get_json(self, method, path, payload=None):
        with httpx.Client(base_url="http://ollama:11434" if os.environ.get("PRP_OLLAMA_CONTAINER")=="1" else BASE, trust_env=False, follow_redirects=False,
                          timeout=httpx.Timeout(self.timeout, connect=3), transport=self.transport) as client:
            with client.stream(method, path, json=payload) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_BODY:
                        raise ValueError("Response too large")
        return strict_json(data)

    def inventory(self):
        try:
            rows = self._get_json("GET", "/api/tags")["models"]
            return {row["name"]: {"digest": row["digest"], "bytes": row["size"]}
                    for row in rows if isinstance(row, dict)
                    and row.get("name") in MODELS
                    and not row.get("remote_host") and not row.get("remote_model")
                    and re.fullmatch(r"[a-f0-9]{64}", str(row.get("digest", "")))
                    and type(row.get("size")) is int and row["size"] > 0}
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            return {}

    def ask(self, schema, system, payload):
        started = time.monotonic()
        if not self.enabled:
            return Reply("disabled")
        if not self.gate.acquire(blocking=False):
            return Reply("busy")
        digest = None
        status = "unavailable"
        try:
            info = self.inventory().get(self.model)
            if not info:
                return Reply("model_unavailable", seconds=time.monotonic()-started)
            digest = info["digest"]
            raw = self._get_json("POST", "/api/chat", {
                "model": self.model, "stream": False, "format": schema.model_json_schema(),
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
                "options": {"temperature": 0, "seed": 42, "num_ctx": 8192,
                            "num_predict": 1800, "num_thread": 4},
                "keep_alive": "2m",
            })
            status = "invalid_response"
            if raw.get("done") is not True or raw.get("done_reason") not in (None, "stop"):
                raise ValueError("Incomplete response")
            message = raw["message"]
            if message.get("tool_calls"):
                raise ValueError("Tool calls not permitted")
            value = schema.model_validate(strict_json(message["content"]), strict=True)
            return Reply("ok", value, time.monotonic()-started, digest,
                         raw.get("eval_count"), raw.get("eval_duration"))
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, ValidationError, RecursionError):
            return Reply(status, seconds=time.monotonic()-started, digest=digest)
        finally:
            self.gate.release()
