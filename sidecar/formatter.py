"""Hybrid AI text formatter: Groq primary (~150ms) with Ollama local fallback."""

import asyncio
import json
import os
import re
import socket
import subprocess
from pathlib import Path
import httpx

from prompts import AppProfile, build_system_prompt
from storage import LocalFlowStorage

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
OLLAMA_API_URL = "http://127.0.0.1:11434/api/chat"

_FILLER_OR_EDIT_RE = re.compile(
    r"\b(um+|uh+|er+|ah+|you know|basically|actually|no wait|i mean|scratch that|sorry)\b",
    re.IGNORECASE,
)
_LIST_CUE_RE = re.compile(
    r"\b(first|second|third|fourth|bullet|numbered|number one|point one|list)\b",
    re.IGNORECASE,
)


_EDIT_CUE_RE = re.compile(
    r"\b(actually|no wait|i mean|scratch that|sorry)\b",
    re.IGNORECASE,
)


_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_HESITATION_ONLY_RE = re.compile(
    r"\b(um+|uh+|er+|ah+|you know|like)\b",
    re.IGNORECASE,
)


def _strip_think_tags(text: str) -> str:
    """Remove any model reasoning tags like <think>...</think> if emitted."""
    return _THINK_BLOCK_RE.sub("", text).strip()


def _guard_no_over_deletion(pre: str, formatted: str) -> str:
    """Reject LLM output if it silently deleted >45% of substantive words without an explicit self-correction cue."""
    if not formatted:
        return pre
    substantive_in = _HESITATION_ONLY_RE.sub("", pre)
    in_words = len(substantive_in.split())
    out_words = len(formatted.split())
    if in_words >= 8 and out_words < in_words * 0.50 and not _EDIT_CUE_RE.search(pre):
        return pre
    return formatted


def _is_already_clean(text: str, app_profile: AppProfile) -> bool:
    """Fast-path: skip LLM when short default dictation already has clean punctuation and no fillers/lists."""
    if app_profile != "default":
        return False
    words = text.split()
    if len(words) > 20:
        return False
    if _FILLER_OR_EDIT_RE.search(text) or _LIST_CUE_RE.search(text):
        return False
    return text[0].isupper() and text[-1] in ".!?"


def _ollama_ready() -> bool:
    with socket.create_connection(("127.0.0.1", 11434), timeout=0.1):
        return True


class TextFormatter:
    """Applies dictionary/snippet rules and tone/list LLM formatting."""

    def __init__(
        self,
        storage: LocalFlowStorage,
        groq_api_key: str | None = None,
        groq_api_key_2: str | None = None,
        groq_model: str = "qwen/qwen3.8-27b",
        ollama_model: str = "qwen2.5:1.5b",
        ollama_url: str = OLLAMA_API_URL,
    ) -> None:
        self.storage = storage
        cfg = self._load_config()
        self.groq_api_key = (
            groq_api_key
            if groq_api_key is not None
            else (cfg.get("groq_api_key") or os.environ.get("GROQ_API_KEY", ""))
        )
        self.groq_api_key_2 = (
            groq_api_key_2
            if groq_api_key_2 is not None
            else (cfg.get("groq_api_key_2") or os.environ.get("GROQ_API_KEY_2", ""))
        )
        self.groq_model = groq_model
        self.ollama_model = ollama_model
        self.ollama_url = ollama_url
        self._groq_client = httpx.AsyncClient(timeout=httpx.Timeout(1.5, connect=0.5))
        self._ollama_client = httpx.AsyncClient(timeout=httpx.Timeout(3.0, connect=0.12))

    def _config_path(self) -> Path:
        return self.storage.db_path.parent / "config.json"

    def _load_config(self) -> dict:
        p = self._config_path()
        if not p.exists():
            return {}
        data = json.loads(p.read_text(encoding="utf-8"))
        from secrets_win import reveal
        migrated = False
        for key in ("groq_api_key", "groq_api_key_2"):
            if key + "_protected" in data:
                data[key] = reveal(data.pop(key + "_protected"))
            elif data.get(key):
                migrated = True
        if migrated:
            self._store_config(data)
        return data

    def _store_config(self, data: dict) -> None:
        from secrets_win import protect
        import tempfile
        p = self._config_path()
        secured = data.copy()
        for key in ("groq_api_key", "groq_api_key_2"):
            value = secured.pop(key, "")
            if value:
                secured[key + "_protected"] = protect(value)
        with tempfile.NamedTemporaryFile(dir=p.parent, mode="w", encoding="utf8", delete=False) as f:
            json.dump(secured, f)
        os.replace(f.name, p)

    def save_keys(self, key1: str, key2: str) -> None:
        data = self._load_config()
        for key, value in (("groq_api_key", key1), ("groq_api_key_2", key2)):
            if value.strip():
                data[key] = value.strip()
        self._store_config(data)
        self.groq_api_key = data.get("groq_api_key", self.groq_api_key)
        self.groq_api_key_2 = data.get("groq_api_key_2", self.groq_api_key_2)

    async def prewarm(self) -> None:
        """Pre-warm TCP/TLS connection to Groq while user is still speaking."""
        if not self.groq_api_key:
            return
        try:
            await self._groq_client.head("https://api.groq.com/openai/v1/models", timeout=1.0)
        except Exception:
            pass

    async def format_text(
        self,
        raw_text: str,
        app_profile: AppProfile = "default",
        raw_mode: bool = False,
        prefer_local: bool = False,
    ) -> tuple[str, str]:
        """Return (formatted_text, formatter_used)."""
        pre = self.storage.apply_deterministic_rules(raw_text, app_profile=app_profile)
        if not pre:
            return "", "empty"
        if raw_mode:
            return pre, "raw"

        vocab_hints = [
            d["written_form"]
            for d in self.storage.list_dictionary()
            if d.get("app_profile", "all") in ("all", app_profile)
        ]
        system_prompt = build_system_prompt(app_profile, vocab_hints=vocab_hints)

        if not prefer_local:
            for idx, key in enumerate((self.groq_api_key, self.groq_api_key_2), start=1):
                if not key:
                    continue
                try:
                    formatted = await self._call_groq(system_prompt, pre, api_key=key)
                    if formatted:
                        suffix = "" if idx == 1 else "#2"
                        return _guard_no_over_deletion(pre, formatted), f"groq{suffix}:{self.groq_model}"
                except Exception:
                    pass

        try:
            if await asyncio.to_thread(_ollama_ready):
                formatted = await self._call_ollama(system_prompt, pre)
                if formatted:
                    return _guard_no_over_deletion(pre, formatted), f"ollama:{self.ollama_model}"
        except Exception:
            pass

        return pre, "deterministic_fallback"

    async def _call_groq(self, system_prompt: str, text: str, api_key: str | None = None) -> str:
        key = api_key or self.groq_api_key
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.groq_model,
            "temperature": 0.0,
            "max_tokens": 350,
            "reasoning_effort": "none",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
        }
        resp = await self._groq_client.post(GROQ_API_URL, headers=headers, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return _strip_think_tags(data["choices"][0]["message"]["content"])

    async def _call_ollama(self, system_prompt: str, text: str) -> str:
        try:
            with socket.create_connection(("127.0.0.1", 11434), timeout=0.15):
                pass
        except OSError:
            try:
                flags = 0x08000000 if os.name == "nt" else 0
                subprocess.Popen(
                    ["ollama", "serve"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                )
            except Exception:
                pass
        payload = {
            "model": self.ollama_model,
            "stream": False,
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": text},
            ],
        }
        resp = await self._ollama_client.post(self.ollama_url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        return _strip_think_tags(data["message"]["content"])
