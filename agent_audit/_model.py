"""Small, stateless Chat Completions client for explicit model workflows."""

import json
import os
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

_ROOT = Path(__file__).resolve().parents[1]
_PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "ollama": ("http://127.0.0.1:11434/v1", None),
}


class ModelError(Exception):
    """CLI-safe failure. Never include a key, prompt or provider response."""


class ConsentRequired(ModelError):
    """A real input would leave the host without explicit permission."""


def _settings() -> tuple[str, str, str]:
    # Only read this source checkout. Never search the working directory or parents.
    local = {}
    if (_ROOT / "pyproject.toml").is_file():
        try:
            for line in (_ROOT / ".env").read_text(encoding="utf-8-sig").splitlines():
                name, sep, value = line.partition("=")
                if sep and name.strip().isidentifier():
                    local[name.strip()] = value.strip()
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError):
            raise ModelError("Cannot read the project .env file.") from None

    names = ("AI_MODEL", "DEMO_MODEL")
    source = os.environ if any(n in os.environ for n in names) else local
    prefix = "AI_" if "AI_MODEL" in source else "DEMO_"
    provider, _, model = source.get(prefix + "MODEL", "").partition("/")
    if not model or not model.isprintable() or model.strip() != model:
        raise ModelError("Set AI_MODEL=provider/model-id (or DEMO_MODEL) in .env or the shell.")
    if provider == "custom":
        # Load the destination and its credential as a pair, never across sources.
        base = source.get(prefix + "BASE_URL", "")
        key = source.get(prefix + "API_KEY", "")
    elif provider in _PROVIDERS:
        base, name = _PROVIDERS[provider]
        key = os.environ.get(name, local.get(name, "")) if name else ""
        if name and not key:
            raise ModelError(f"Set {name} in .env or the shell.")
    else:
        raise ModelError("Choose gemini/, openai/, ollama/ or custom/ for your model.")
    if key and (not key.isascii() or not key.isprintable() or " " in key):
        raise ModelError("Invalid API key format.")
    return model, base, key


def complete(prompt: str, *, allow_hosted: bool = False) -> str:
    """One prompt, no shared history, automatic retries or redirects."""
    model, base, key = _settings()
    try:
        url = urlsplit(base)
        local = url.hostname in ("localhost", "127.0.0.1", "::1")
        if (
            not url.hostname
            or url.port == 0
            or url.username is not None
            or any(c in base for c in "?#\\")
            or not base.isprintable()
            or " " in base
            or not (url.scheme == "https" or (local and url.scheme == "http"))
        ):
            raise ModelError("Use an HTTPS API base or HTTP on loopback only.")
        if not local and allow_hosted is not True:
            raise ConsentRequired("Hosted model disabled. Explicitly allow hosted processing.")
        if len(prompt.encode("utf-8")) > 131_072:
            raise ModelError("Model input exceeds 128 KiB.")
        transport = HTTPSConnection if url.scheme == "https" else HTTPConnection
        path = url.path.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        body = {"model": model, "messages": [{"role": "user", "content": prompt}]}
        with closing(
            transport(url.hostname, url.port or transport.default_port, timeout=45)
        ) as conn:
            conn.request("POST", path, json.dumps(body), headers)
            response = conn.getresponse()
            if response.status == 429:
                raise ModelError("HTTP 429. Model rate or quota limit reached. Try later.")
            if response.status != 200:
                raise ModelError(f"Model request failed (HTTP {response.status}).")
            raw = response.read(1_048_577)
    except (HTTPException, OSError, ValueError):
        raise ModelError("Check the API base, TLS and network connection.") from None

    try:
        if len(raw) > 1_048_576:
            raise ValueError
        data = json.loads(raw)
        choice = data["choices"][0]
        message = choice["message"]
        text = message["content"].strip()
        if (
            data.get("error")
            or choice.get("finish_reason") != "stop"
            or message.get("role") != "assistant"
            or message.get("refusal")
            or message.get("tool_calls")
            or not text
            or not text.replace("\n", "").isprintable()
            or (key and key in text)
        ):
            raise ValueError
        return text
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        raise ModelError("Expected a complete, safe text reply from the model.") from None
