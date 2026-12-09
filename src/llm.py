"""Gemini (free tier) wrapper that always returns parsed JSON."""
from __future__ import annotations

import base64
import json
import re
import time

import requests

from .common import env, log

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _parse(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            return json.loads(m.group(0))
        raise


def ask_json(prompt: str, cfg: dict, temperature: float = 0.9, images: list[bytes] | None = None,
             search: bool = False):
    """images: optional JPEG frames sent with the prompt (for the quality check).
    search: let Gemini use Google Search (grounding) for current information, e.g. trends."""
    key = env("GEMINI_API_KEY")
    parts = [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(i).decode()}}
             for i in (images or [])] + [{"text": prompt}]
    models = [cfg["llm"]["model"]] + list(cfg["llm"].get("fallback_models", []))
    last_err = ""
    # Two rounds over all models: free-tier Gemini often returns 503 "high demand" for a few
    # minutes, so after a full round of busy models wait a minute and try them all once more.
    gone: set[str] = set()       # models that answered 4xx (retired/renamed): not worth a retry
    for rnd, model in enumerate(models + models):
        if rnd == len(models):
            if all(m in gone for m in models):
                break
            log("All Gemini models busy; waiting 60s for one more round")
            time.sleep(60)
        if model in gone:
            continue
        for attempt in range(4):
            try:
                r = requests.post(
                    API.format(model=model),
                    headers={"x-goog-api-key": key},
                    json=({
                        "contents": [{"role": "user", "parts": parts}],
                        "tools": [{"google_search": {}}],           # JSON mode can't be combined with tools
                        "generationConfig": {"temperature": temperature},
                    } if search else {
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {
                            "temperature": temperature,
                            "responseMimeType": "application/json",
                        },
                    }),
                    timeout=180,
                )
            except requests.RequestException as e:
                last_err = str(e)
                time.sleep(10)
                continue
            if r.status_code >= 500 and attempt >= 1:
                last_err = f"{model}: HTTP {r.status_code} {r.text[:300]}"
                break  # model overloaded: move on to the next model quickly
            if r.status_code == 429 or r.status_code >= 500:
                last_err = f"{model}: HTTP {r.status_code} {r.text[:300]}"
                wait = 15 * (attempt + 1)
                log(f"Gemini busy/rate-limited, retrying in {wait}s")
                time.sleep(wait)
                continue
            if r.status_code != 200:
                last_err = f"{model}: HTTP {r.status_code} {r.text[:300]}"
                gone.add(model)
                break  # try the next model name
            try:
                data = r.json()
                text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                return _parse(text)
            except Exception as e:  # malformed answer: retry
                last_err = f"{model}: bad response {e}"
                time.sleep(3)
        log(f"Model {model} unavailable, trying next. Last error: {last_err}")
    raise RuntimeError(f"Gemini failed on all models. Last error: {last_err}")
