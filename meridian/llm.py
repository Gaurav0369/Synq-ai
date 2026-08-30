"""OpenCode Zen LLM client — Responses style, disk cache, offline fallback (I8b).

Provider (and free model) are locked per DECISIONS.md Amendments 1–2. Every
response is cached on disk keyed by sha256(model + params + exact prompt),
which is what makes re-runs byte-identical: run 1 may call the model, run 2
reads the cache. MERIDIAN_LLM_DISABLED=1 short-circuits (deterministic
fallbacks call the shots). Secrets never enter any log message.
"""
import hashlib
import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULTS = {
    "base_url": "https://opencode.ai/zen/v1",
    "model": "muse-spark-1.2-contributor-free",
    "temperature": 0,
    "seed": 7,
    "max_tokens": 256,
}


class LLMDisabledError(RuntimeError):
    """Raised when MERIDIAN_LLM_DISABLED=1 — callers must use their fallback."""


class LLMError(RuntimeError):
    """Any provider/transport failure — callers must use their fallback."""


def config(environ=None):
    env = environ if environ is not None else os.environ
    return {
        "base_url": env.get("MERIDIAN_LLM_BASE_URL", DEFAULTS["base_url"]),
        "model": env.get("MERIDIAN_LLM_MODEL", DEFAULTS["model"]),
        "key": env.get("MERIDIAN_LLM_KEY", ""),
        "disabled": env.get("MERIDIAN_LLM_DISABLED", "") not in ("", "0"),
    }


def _cache_path():
    return Path("state/llm_cache.sqlite")


def _db():
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE IF NOT EXISTS llm_cache"
                " (prompt_sha TEXT PRIMARY KEY, model TEXT, response TEXT)")
    return con


def flush_cache():
    p = _cache_path()
    if p.exists():
        p.unlink()
    _db().close()
    return True


def cache_get(signature):
    con = _db()
    try:
        row = con.execute("SELECT response FROM llm_cache"
                          " WHERE prompt_sha=?", (signature,)).fetchone()
        return row[0] if row else None
    finally:
        con.close()


def cache_put(signature, model, response):
    con = _db()
    try:
        con.execute("INSERT OR REPLACE INTO llm_cache VALUES (?,?,?)",
                    (signature, model, response))
        con.commit()
    finally:
        con.close()


def signature(model, params, prompt):
    payload = f"{model}|{json.dumps(params, sort_keys=True)}|{prompt}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_request(params, prompt):
    """OpenAI Responses API body (the format OpenCode Zen serves)."""
    return {
        "model": params["model"],
        "max_output_tokens": params["max_tokens"],
        "input": [{"role": "user",
                   "content": [{"type": "input_text", "text": prompt}]}],
    }


def _http_transport(request_body, params):
    """Real network call (OpenCode Zen /responses). Raise LLMError on failure."""
    url = params["base_url"].rstrip("/") + "/responses"
    body = json.dumps(request_body).encode("utf-8")
    headers = {"Authorization": f"Bearer {params['key']}",
               "Content-Type": "application/json"}
    for attempt in (1, 2, 3):
        try:
            req = urllib.request.Request(url, data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 3:
                time.sleep(attempt * 1.0)
                continue
            raise LLMError(f"provider HTTP {e.code}") from e
        except urllib.error.URLError as e:
            if attempt < 3:
                time.sleep(attempt * 1.0)
                continue
            raise LLMError(f"provider unreachable ({e.reason})") from e
    raise LLMError("provider request failed after retries")


def parse_text(response):
    for item in response.get("output") or []:
        if item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") in ("output_text", "text") and c.get("text"):
                    return c["text"]
    raise LLMError("no output text in provider response")


def complete(prompt, *, params=None, transport=None, cfg=None):
    """Return (merged_params, text, cache_hit) or raise LLMDisabledError/LLMError.

    transport is injected for tests (default = real HTTP). Merged params pin
    temperature=0 and a fixed seed — determinism by default.
    """
    cfg = (cfg or config())
    merged = {**DEFAULTS, "model": cfg["model"]}
    if params:
        merged.update(params)
    sig = signature(merged["model"], merged, prompt)
    cached = cache_get(sig)
    if cached is not None:
        return merged, cached, True
    if cfg["disabled"]:
        raise LLMDisabledError("MERIDIAN_LLM_DISABLED=1 — using offline fallback")
    if not cfg["key"]:
        raise LLMError("MERIDIAN_LLM_KEY not set (set it, or MERIDIAN_LLM_DISABLED=1)")
    tx = transport or (lambda body: _http_transport(body, merged))
    response = tx(build_request(merged, prompt))
    text = parse_text(response)
    cache_put(sig, merged["model"], text)
    return merged, text, False