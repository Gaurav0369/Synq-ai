"""LLM client — dual provider: Groq (primary, qwen/qwen3.8-27b) + OpenCode Zen (fallback).

Groq speaks OpenAI chat/completions at https://api.groq.com/openai/v1.
Zen speaks OpenAI Responses at https://opencode.ai/zen/v1/responses.

Every response is cached on disk keyed by sha256(model + params + exact prompt),
which makes re-runs byte-identical. MERIDIAN_LLM_DISABLED=1 short-circuits.
Secrets never enter any log message.

Amendment 5: Groq is primary, Zen is fallback. Provider order is:
  auto (default): try Groq if GROQ_API_KEY/GROQ_KEY present, then Zen if MERIDIAN_LLM_KEY present.
  MERIDIAN_LLM_PROVIDER=groq|zen forces a single provider.
Cache is per-model, so switching providers never collides.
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

GROQ_DEFAULTS = {
    "base_url": "https://api.groq.com/openai/v1",
    "model": "qwen/qwen3.8-27b",
    "temperature": 0,
    "seed": 7,
    "max_tokens": 256,
}


class LLMDisabledError(RuntimeError):
    """Raised when MERIDIAN_LLM_DISABLED=1 — callers must use their fallback."""


class LLMError(RuntimeError):
    """Any provider/transport failure — callers must use their fallback."""


def _load_dotenv(path=Path(".env")):
    """Minimal .env loader (stdlib-only, no python-dotenv). Populates os.environ if missing."""
    if not path.exists():
        return
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


def config(environ=None):
    # auto-load .env into os.environ (stdlib-only, ignored if already exported)
    if environ is None:
        _load_dotenv()
        env = os.environ
    else:
        env = environ
    # Groq key: support both GROQ_API_KEY (official) and legacy GROQ_KEY (.env)
    groq_key = env.get("GROQ_API_KEY", "") or env.get("GROQ_KEY", "")
    zen_key = env.get("MERIDIAN_LLM_KEY", "")
    # allow palette: GROQ_MODEL / GROQ_BASE_URL override
    groq_model = env.get("GROQ_MODEL", GROQ_DEFAULTS["model"])
    groq_base = env.get("GROQ_BASE_URL", GROQ_DEFAULTS["base_url"])
    zen_model = env.get("MERIDIAN_LLM_MODEL", DEFAULTS["model"])
    zen_base = env.get("MERIDIAN_LLM_BASE_URL", DEFAULTS["base_url"])
    provider = env.get("MERIDIAN_LLM_PROVIDER", "auto").lower().strip() or "auto"
    if provider not in ("auto", "groq", "zen"):
        provider = "auto"
    return {
        # legacy aliases (tests & old callers use these)
        "base_url": zen_base,
        "model": zen_model,
        "key": zen_key,
        # new explicit fields
        "zen_base_url": zen_base,
        "zen_model": zen_model,
        "zen_key": zen_key,
        "groq_base_url": groq_base,
        "groq_model": groq_model,
        "groq_key": groq_key,
        "provider": provider,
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


def build_request_groq(params, prompt):
    """OpenAI chat/completions body (the format Groq serves)."""
    return {
        "model": params["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": params.get("temperature", 0),
        "max_tokens": params.get("max_tokens", 256),
        "seed": params.get("seed", 7),
    }


def _http_transport_zen(request_body, params):
    """Real network call (OpenCode Zen /responses). Raise LLMError on failure."""
    url = params["base_url"].rstrip("/") + "/responses"
    body = json.dumps(request_body).encode("utf-8")
    headers = {"Authorization": f"Bearer {params['key']}",
               "Content-Type": "application/json",
               "User-Agent": "meridian/1.0"}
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


def _http_transport_groq(request_body, params):
    """Real network call (Groq /chat/completions). Raise LLMError on failure."""
    # params carries groq base_url under "base_url"
    url = params["base_url"].rstrip("/") + "/chat/completions"
    body = json.dumps(request_body).encode("utf-8")
    headers = {"Authorization": f"Bearer {params['key']}",
               "Content-Type": "application/json",
               "User-Agent": "meridian/1.0"}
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


def _http_transport(request_body, params):
    """Legacy alias — Zen transport. Kept for tests that inject via transport."""
    return _http_transport_zen(request_body, params)


def parse_text(response):
    # Try Zen Responses shape first
    for item in response.get("output") or []:
        if item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") in ("output_text", "text") and c.get("text"):
                    return c["text"]
    # Try Groq / OpenAI chat/completions shape
    choices = response.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") or {}
        text = msg.get("content")
        if isinstance(text, str) and text:
            return text
        # some providers nest content as list
        if isinstance(text, list):
            for part in text:
                if isinstance(part, dict) and part.get("text"):
                    return part["text"]
                if isinstance(part, str) and part:
                    return part
    raise LLMError("no output text in provider response")


def _providers_from_cfg(cfg):
    """Ordered provider descriptors for complete()."""
    # Detect legacy fake_config used in tests: has base_url/model/key but no groq_*/zen_*
    has_explicit = "groq_key" in cfg or "zen_key" in cfg
    if not has_explicit and cfg.get("key") and not cfg.get("groq_key"):
        # treat legacy single-provider test config as a Zen-like provider
        return [{
            "name": "zen",
            "base_url": cfg.get("base_url", DEFAULTS["base_url"]),
            "model": cfg.get("model", DEFAULTS["model"]),
            "key": cfg.get("key", ""),
            "build": build_request,
            "transport": _http_transport_zen,
        }]

    groq = {
        "name": "groq",
        "base_url": cfg.get("groq_base_url", GROQ_DEFAULTS["base_url"]),
        "model": cfg.get("groq_model", GROQ_DEFAULTS["model"]),
        "key": cfg.get("groq_key", ""),
        "build": build_request_groq,
        "transport": _http_transport_groq,
    }
    zen = {
        "name": "zen",
        "base_url": cfg.get("zen_base_url", DEFAULTS["base_url"]),
        "model": cfg.get("zen_model", DEFAULTS["model"]),
        "key": cfg.get("zen_key", ""),
        "build": build_request,
        "transport": _http_transport_zen,
    }
    provider = cfg.get("provider", "auto")
    if provider == "groq":
        return [groq]
    if provider == "zen":
        return [zen]
    # auto: prefer Groq if it has a key, otherwise Zen; if both have keys, try Groq then Zen
    ordered = []
    if groq["key"]:
        ordered.append(groq)
    if zen["key"]:
        ordered.append(zen)
    # if neither has a key, still return the order so the caller gets a clear "not set" error
    if not ordered:
        ordered = [groq, zen]
    return ordered


def complete(prompt, *, params=None, transport=None, cfg=None):
    """Return (merged_params, text, cache_hit) or raise LLMDisabledError/LLMError.

    transport is injected for tests (default = real HTTP per provider).
    Tries providers in order (Groq → Zen in auto mode); cache is checked per
    provider before any network call. Falls back to next provider on LLMError.
    """
    cfg = (cfg or config())
    providers = _providers_from_cfg(cfg)

    # 1) Check cache for ANY provider first — cache hits win even when disabled
    for prov in providers:
        merged = {**DEFAULTS, "model": prov["model"], "base_url": prov["base_url"],
                  "key": prov["key"]}
        # overlay groq defaults model if groq
        if prov["name"] == "groq":
            merged = {**GROQ_DEFAULTS, "model": prov["model"],
                      "base_url": prov["base_url"], "key": prov["key"]}
        if params:
            merged.update(params)
        sig = signature(merged["model"], merged, prompt)
        cached = cache_get(sig)
        if cached is not None:
            return merged, cached, True

    if cfg["disabled"]:
        raise LLMDisabledError("MERIDIAN_LLM_DISABLED=1 — using offline fallback")

    last_err = None
    for prov in providers:
        merged = {**GROQ_DEFAULTS, "model": prov["model"],
                  "base_url": prov["base_url"], "key": prov["key"]} if prov["name"] == "groq" else \
                 {**DEFAULTS, "model": prov["model"], "base_url": prov["base_url"], "key": prov["key"]}
        if params:
            merged.update(params)
        if not merged.get("key"):
            last_err = LLMError(f"{prov['name']} key not set")
            continue
        sig = signature(merged["model"], merged, prompt)
        # transport injection: tests pass a single lambda; reuse it for whichever provider is active
        tx = transport or (lambda body, _p=prov, _m=merged: _p["transport"](body, _m))
        # if caller injected transport, it expects (body) → response; wrap to ignore provider distinction
        if transport is not None:
            # transport is the injected fake; call it directly with the provider's request body
            try:
                response = transport(prov["build"](merged, prompt))
            except LLMError as e:
                last_err = e
                continue
            except Exception as e:
                last_err = LLMError(str(e))
                continue
        else:
            try:
                response = prov["transport"](prov["build"](merged, prompt), merged)
            except LLMError as e:
                last_err = e
                continue
        try:
            text = parse_text(response)
        except LLMError as e:
            last_err = e
            continue
        cache_put(sig, merged["model"], text)
        return merged, text, False

    # no provider succeeded
    if last_err is not None:
        raise last_err
    raise LLMError("no LLM provider configured (set GROQ_API_KEY or MERIDIAN_LLM_KEY, or MERIDIAN_LLM_DISABLED=1)")
