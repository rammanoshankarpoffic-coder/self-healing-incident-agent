"""Single entry point for all LLM calls.

Switch provider/model through .env only. Tracks token usage (for the usage
declaration) and caches responses on disk during development to save quota.
"""
import hashlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

CACHE_DIR = Path(".cache/llm")


@dataclass
class LLMUsage:
    calls: int = 0
    cache_hits: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    models: set = field(default_factory=set)

    def as_dict(self) -> dict:
        return {
            "llm_calls": self.calls,
            "cache_hits": self.cache_hits,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "models": sorted(self.models),
        }


USAGE = LLMUsage()


def _settings() -> dict:
    return {
        "provider": os.getenv("LLM_PROVIDER", "gemini").lower(),
        "model": os.getenv("LLM_MODEL", "gemini-3.5-flash-lite"),
        "seed": int(os.getenv("LLM_SEED", "42")),
        "ollama_model": os.getenv("OLLAMA_MODEL", "llama3.1:8b"),
    }


def _cache_path(provider, model, system, prompt, json_mode) -> Path:
    raw = json.dumps([provider, model, system, prompt, json_mode], sort_keys=True)
    return CACHE_DIR / (hashlib.sha256(raw.encode()).hexdigest() + ".json")


def _call_gemini(model, seed, system, prompt, json_mode):
    from google import genai
    from google.genai import types

    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY is missing. Add it to your .env file.")
    client = genai.Client(api_key=key)
    config = types.GenerateContentConfig(
        temperature=0,
        seed=seed,
        system_instruction=system or None,
        response_mime_type="application/json" if json_mode else None,
    )
    resp = client.models.generate_content(model=model, contents=prompt, config=config)
    meta = resp.usage_metadata
    tin = getattr(meta, "prompt_token_count", 0) or 0
    tout = getattr(meta, "candidates_token_count", 0) or 0
    return resp.text or "", tin, tout


def _call_ollama(model, seed, system, prompt, json_mode):
    import requests

    payload = {
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "options": {"temperature": 0, "seed": seed},
    }
    if json_mode:
        payload["format"] = "json"
    r = requests.post("http://localhost:11434/api/chat", json=payload, timeout=300)
    r.raise_for_status()
    data = r.json()
    return (
        data["message"]["content"],
        data.get("prompt_eval_count", 0),
        data.get("eval_count", 0),
    )


def generate(prompt: str, system: str = "", json_mode: bool = False,
             use_cache: bool = True, retries: int = 6) -> str:
    """Send one prompt to the configured model and return the text.
    On overload (503/429) it waits longer each time and rotates through
    LLM_FALLBACK_MODELS (comma separated, optional) if you set them."""
    s = _settings()
    provider = s["provider"]
    primary = s["ollama_model"] if provider == "ollama" else s["model"]
    fallbacks = []
    if provider == "gemini":
        fallbacks = [m.strip() for m in os.getenv("LLM_FALLBACK_MODELS", "gemini-3.5-flash,gemini-3.1-flash-lite").split(",") if m.strip()]
    models = [primary] + fallbacks

    path = _cache_path(provider, primary, system, prompt, json_mode)
    if use_cache and path.exists():
        USAGE.cache_hits += 1
        return json.loads(path.read_text(encoding="utf-8"))["text"]

    call = _call_ollama if provider == "ollama" else _call_gemini
    last_err = None
    for attempt in range(retries):
        model = models[attempt % len(models)]
        try:
            text, tin, tout = call(model, s["seed"], system, prompt, json_mode)
            USAGE.calls += 1
            USAGE.input_tokens += tin
            USAGE.output_tokens += tout
            USAGE.models.add(f"{provider}:{model}")
            if use_cache:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"text": text}), encoding="utf-8")
            return text
        except Exception as e:
            last_err = e
            wait = min(60, 5 * 2 ** attempt)
            print(f"  [llm] {model} failed ({str(e)[:80]}...). Retrying in {wait}s")
            time.sleep(wait)
        msg = str(last_err)
    if "404" in msg or "NOT_FOUND" in msg:
        hint = ("The model name was not found. Set LLM_MODEL and LLM_FALLBACK_MODELS in your .env "
                "to models your API key can use (see .env.example).")
    elif "API key" in msg or "401" in msg or "403" in msg or "PERMISSION" in msg:
        hint = "The API key is missing or invalid. Set GEMINI_API_KEY in your .env file."
    else:
        hint = "The model service is busy or unreachable. Wait a few minutes and run again."
    raise RuntimeError(f"All models failed after {retries} attempts. {hint} Last error: {msg[:200]}")