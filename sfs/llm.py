"""Online LLM client (Anthropic Messages API) using only the standard library + certifi (for Android SSL)."""
import json
import ssl
import urllib.error
import urllib.request

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-sonnet-5-5"


class LLMError(Exception):
    pass


def _context():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def chat(api_key, messages, system="", model=DEFAULT_MODEL, max_tokens=1500, timeout=90, opener=None):
    """Send a conversation and return the reply text. `opener` is injectable for tests."""
    if not (api_key or "").strip():
        raise LLMError("no_key")
    body = dict(model=model or DEFAULT_MODEL, max_tokens=max_tokens, messages=messages)
    if system:
        body["system"] = system
    req = urllib.request.Request(
        API_URL, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"content-type": "application/json", "x-api-key": api_key.strip(),
                 "anthropic-version": API_VERSION})
    try:
        if opener:
            raw = opener(req)
        else:
            with urllib.request.urlopen(req, timeout=timeout, context=_context()) as r:
                raw = r.read()
        data = json.loads(raw)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except Exception:
            msg = ""
        raise LLMError(f"HTTP {e.code}: {msg}".strip())
    except (urllib.error.URLError, OSError) as e:
        raise LLMError(f"network: {e}")
    except ValueError:
        raise LLMError("bad response")
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    if not text:
        raise LLMError("empty response")
    return text
