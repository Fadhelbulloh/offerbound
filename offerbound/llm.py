import json
import re
import threading
from importlib.resources import files

import requests

from offerbound import config

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_UNTERMINATED_THINK_RE = re.compile(r"<think>.*\Z", re.DOTALL)
_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)
TIMEOUT = 180

class LLMError(RuntimeError):
    pass

class BadOutput(LLMError):
    pass

class TruncatedOutput(LLMError):
    pass


class Cancelled(LLMError):
    pass


_local = threading.local()


def set_cancel(event):
    """Cooperative stop flag for the current thread, checked before every LLM call (not mid-request)."""
    _local.cancel = event


def check_cancel():
    ev = getattr(_local, "cancel", None)
    if ev is not None and ev.is_set():
        raise Cancelled("cancelled")

def strip_think(text) -> str:
    if not text:
        return ""
    return _UNTERMINATED_THINK_RE.sub("", _THINK_RE.sub("", text)).strip()

def extract_json(text) -> dict | None:
    cleaned = _FENCE_RE.sub("", strip_think(text)).strip()
    start = cleaned.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = escaped = False
    for i in range(start, len(cleaned)):
        c = cleaned[i]
        if in_string:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                in_string = False
            continue
        if c == '"':
            in_string = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                try:
                    out = json.loads(cleaned[start : i + 1])
                except json.JSONDecodeError:
                    return None
                return out if isinstance(out, dict) else None
    return None

def prompt(name: str) -> str:
    p = files("offerbound.prompts").joinpath(f"{name}.txt")
    if not p.is_file():
        raise FileNotFoundError(f"prompt not found: {name}")
    return p.read_text()

def _redact(text: str, key: str) -> str:
    return text.replace(key, config.mask(key)) if key else text

def _request(cfg_llm: dict, messages: list, max_tokens: int, temperature: float) -> tuple[str, str | None]:
    key = cfg_llm["api_key"]
    r = requests.post(
        f"{cfg_llm['base_url'].rstrip('/')}/chat/completions",
        json={"model": cfg_llm["model"], "messages": messages, "max_tokens": max_tokens, "temperature": temperature,
              "stream": False},
        headers={"Authorization": f"Bearer {key}"},
        timeout=TIMEOUT,
    )
    if r.status_code == 400 and "max_tokens" in (r.text or "").lower() and max_tokens > 8192:
        return _request(cfg_llm, messages, 8192, temperature)
    if not r.ok:
        raise LLMError(f"{r.status_code} {r.reason}: {_redact(r.text[:200], key)}")
    try:
        choice = r.json()["choices"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        raise BadOutput(f"unexpected response: {_redact(r.text[:200], key)}")
    return choice.get("message", {}).get("content") or "", choice.get("finish_reason")

def _messages(prompt: str, system: str | None) -> list:
    return ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]

def complete(feature: str, prompt: str, system: str | None = None, max_tokens: int = 1024, temperature: float = 0.3) -> str:
    check_cancel()
    cfg_llm = config.llm_for(config.load(), feature)
    text, finish = _request(cfg_llm, _messages(prompt, system), max_tokens, temperature)
    if (finish or "").lower() in ("length", "max_tokens"):
        raise TruncatedOutput(f"model hit max_tokens={max_tokens}")
    return strip_think(text)

def complete_json(feature: str, prompt: str, system: str | None = None, max_tokens: int = 512) -> dict:
    out = extract_json(complete(feature, prompt, system=system, max_tokens=max_tokens, temperature=0.1))
    if out is None:
        raise BadOutput("model output is not a JSON object")
    return out

def _friendly(e: Exception) -> str:
    text = str(e)
    if isinstance(e, requests.ConnectionError):
        return "could not reach the server. Check the base URL and your internet connection."
    if isinstance(e, requests.Timeout):
        return "the server took too long to answer. Try again or use a faster model."
    if isinstance(e, BadOutput):
        return "the server answered, but not in the OpenAI chat format. Check that the base URL ends with /v1."
    if text.startswith(("401", "403")):
        return "the API key was rejected. Check the key."
    if text.startswith("404"):
        return "endpoint or model not found. Check the base URL and model name."
    if text.startswith("429"):
        return "rate limited or out of quota. Try again later."
    return text[:200]

def ping(cfg_llm: dict) -> tuple[bool, str]:
    try:
        _request(cfg_llm, _messages("ping", None), 1, 0)
        return True, "ok"
    except Exception as e:
        return False, _redact(_friendly(e), cfg_llm.get("api_key", ""))
