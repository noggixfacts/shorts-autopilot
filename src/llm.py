"""AI text helper that always returns parsed JSON, spread across several free providers.

Order: Google Gemini first (best writing, and the only one with Google Search for trends), then
the OpenAI-compatible providers in config.yaml llm.providers:
- GitHub Models (free with the workflow's own GITHUB_TOKEN; needs `models: read` permission),
- Cloudflare Workers AI text models (same account as the pictures),
- Groq / OpenRouter if their key is added as a GitHub secret (optional).
When Gemini's daily quota is used up the run stops asking it and moves straight on.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time

import requests

from .common import log

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_GEMINI_OUT = False          # daily quota used up: skip Gemini for the rest of this run
_DEAD: set[str] = set()      # provider/model pairs that refused (retired, no access) this run


TIMEOUT = 180      # seconds per request; the hourly comment replies lower it and switch model sooner
QUICK = False      # True: a model that times out isn't asked again in this run


def _parse(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()   # reasoning models
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        i = text.find("{")
        if i >= 0:                       # first complete JSON object, ignoring any text after it
            try:
                return json.JSONDecoder().raw_decode(text[i:])[0]
            except json.JSONDecodeError:  # free models drop a comma or quote in long scripts: mend it
                try:
                    from json_repair import repair_json
                except ImportError:
                    raise
                fixed = repair_json(text[i:], return_objects=True)
                if isinstance(fixed, dict) and fixed:
                    return fixed
                raise
        raise


def _gemini(prompt: str, cfg: dict, temperature: float, images, search: bool):
    """One pass over the Gemini models. Returns parsed JSON or raises."""
    global _GEMINI_OUT
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key or _GEMINI_OUT:
        raise RuntimeError("Gemini unavailable")
    parts = [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(i).decode()}}
             for i in (images or [])] + [{"text": prompt}]
    models = [cfg["llm"]["model"]] + list(cfg["llm"].get("fallback_models", []))
    last = ""
    daily = 0
    for model in models:
        if f"gemini/{model}" in _DEAD:
            continue
        for attempt in range(2):
            body = ({"contents": [{"role": "user", "parts": parts}], "tools": [{"google_search": {}}],
                     "generationConfig": {"temperature": temperature}} if search else
                    {"contents": [{"role": "user", "parts": parts}],
                     "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}})
            try:
                r = requests.post(API.format(model=model), headers={"x-goog-api-key": key}, json=body, timeout=TIMEOUT)
            except requests.RequestException as e:
                last = f"{model}: {type(e).__name__}"
                if QUICK:
                    log(f"AI model slow, skipped: {last}")
                    _DEAD.add(f"gemini/{model}")
                    break
                time.sleep(5)
                continue
            if r.status_code == 200:
                try:
                    data = r.json()
                    return _parse("".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"]))
                except Exception as e:  # noqa: BLE001
                    last = f"{model}: bad response {e}"
                    continue
            last = f"{model}: HTTP {r.status_code} {r.text[:200]}"
            if r.status_code == 429:
                if "PerDay" in r.text or "per day" in r.text.lower() or "daily" in r.text.lower():
                    daily += 1
                    break                       # this model's daily quota is gone: next model
                if attempt:                     # refused twice: treat this model as used up for this run
                    _DEAD.add(f"gemini/{model}")
                    daily += 1
                    break
                time.sleep(8)                   # short burst limit: brief wait, one retry
                continue
            if r.status_code >= 500:
                time.sleep(5)
                continue
            _DEAD.add(f"gemini/{model}")        # 4xx: retired or not allowed
            break
    if daily and daily >= len([m for m in models if f"gemini/{m}" not in _DEAD]) or \
            all(f"gemini/{m}" in _DEAD for m in models):
        backup = os.environ.get("GEMINI_PRO_API_KEY", "").strip()
        if backup and backup != key:
            # Hamid's second Google project has its own free daily quota: switch to it (voice and pictures
            # follow, as they read GEMINI_API_KEY) and give every model another chance
            os.environ["GEMINI_API_KEY"] = backup
            for m in models:
                _DEAD.discard(f"gemini/{m}")
            log("Gemini daily quota used up on the first key; switching to the backup key")
            return _gemini(prompt, cfg, temperature, images, search)
        _GEMINI_OUT = True
        log("Gemini daily quota used up; using the other AI providers for the rest of this run")
    raise RuntimeError(f"Gemini: {last}")


def _anthropic(p: dict, prompt: str, temperature: float, images):
    """Claude through Anthropic's Messages API (key from the Claude Console)."""
    key = os.environ.get(p.get("key_env", "ANTHROPIC_API_KEY"), "").strip()
    if not key:
        raise RuntimeError(f"{p['name']}: no key")
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                             "data": base64.b64encode(i).decode()}} for i in (images or [])]
    content.append({"type": "text", "text": prompt + "\n\nReply with valid JSON only."})
    last = ""
    for model in p.get("vision_models" if images else "models", []) or p.get("models", []):
        tag = f"{p['name']}/{model}"
        if tag in _DEAD:
            continue
        for attempt in range(2):
            try:
                r = requests.post("https://api.anthropic.com/v1/messages", timeout=TIMEOUT, json={
                    "model": model, "max_tokens": int(p.get("max_tokens", 4096)), "temperature": min(temperature, 1.0),
                    "messages": [{"role": "user", "content": content}]},
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
            except requests.RequestException as e:
                last = f"{tag}: {type(e).__name__}"
                if QUICK:
                    log(f"AI model slow, skipped: {last}")
                    _DEAD.add(tag)
                    break
                time.sleep(5)
                continue
            if r.status_code == 200:
                try:
                    return _parse("".join(b.get("text", "") for b in r.json().get("content", [])))
                except Exception as e:  # noqa: BLE001
                    last = f"{tag}: bad response {e}"
                    break
            last = f"{tag}: HTTP {r.status_code} {r.text[:200]}"
            if r.status_code in (429, 529) or r.status_code >= 500:
                time.sleep(10 * (attempt + 1))
                continue
            _DEAD.add(tag)
            break
    raise RuntimeError(last or f"{p['name']}: failed")


def _google_open(p: dict, prompt: str, temperature: float, images):
    """Google's open Gemma models through the same free Gemini API key, on their own separate quota."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise RuntimeError(f"{p['name']}: no key")
    parts = [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(i).decode()}}
             for i in (images or [])] + [{"text": prompt + "\n\nReply with valid JSON only, no other text."}]
    last = ""
    for model in p.get("vision_models" if images else "models", []) or p.get("models", []):
        tag = f"{p['name']}/{model}"
        if tag in _DEAD:
            continue
        for attempt in range(2):
            try:
                r = requests.post(API.format(model=model), headers={"x-goog-api-key": key}, timeout=TIMEOUT,
                                  json={"contents": [{"role": "user", "parts": parts}],
                                        "generationConfig": {"temperature": temperature}})
            except requests.RequestException as e:
                last = f"{tag}: {type(e).__name__}"
                if QUICK:
                    log(f"AI model slow, skipped: {last}")
                    _DEAD.add(tag)
                    break
                time.sleep(5)
                continue
            if r.status_code == 200:
                try:
                    data = r.json()
                    return _parse("".join(x.get("text", "") for x in data["candidates"][0]["content"]["parts"]))
                except Exception as e:  # noqa: BLE001
                    last = f"{tag}: bad response {e}"
                    break
            last = f"{tag}: HTTP {r.status_code} {r.text[:200]}"
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(8 * (attempt + 1))
                continue
            _DEAD.add(tag)
            break
    raise RuntimeError(last or f"{p['name']}: failed")


def _provider(p: dict, prompt: str, temperature: float, images):
    if p.get("type") == "google":
        return _google_open(p, prompt, temperature, images)
    if p.get("type") == "anthropic":
        return _anthropic(p, prompt, temperature, images)
    return _openai_compatible(p, prompt, temperature, images)


def _openai_compatible(p: dict, prompt: str, temperature: float, images):
    """One provider from config llm.providers (OpenAI chat-completions format)."""
    key = os.environ.get(p.get("key_env", ""), "").strip()
    if not key:
        raise RuntimeError(f"{p['name']}: no key")
    url = p["url"].format(**{k: os.environ.get(k, "") for k in ("CF_ACCOUNT_ID",)})
    models = p.get("vision_models", []) if images else p.get("models", [])
    if not models:
        raise RuntimeError(f"{p['name']}: no model for this request")
    content: object = prompt
    if images:
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode(),
                                                "detail": "low"}} for i in images]
    last = ""
    for model in models:
        tag = f"{p['name']}/{model}"
        if tag in _DEAD:
            continue
        body = {"model": model, "temperature": temperature,
                "messages": [{"role": "system", "content": "Reply with valid JSON only."},
                             {"role": "user", "content": content}]}
        if p.get("json_mode", True):
            body["response_format"] = {"type": "json_object"}
        for attempt in range(2):
            try:
                r = requests.post(url, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                  json=body, timeout=TIMEOUT)
            except requests.RequestException as e:
                last = f"{tag}: {type(e).__name__}"
                if QUICK:
                    log(f"AI model slow, skipped: {last}")
                    _DEAD.add(tag)
                    break
                time.sleep(5)
                continue
            if r.status_code == 200:
                try:
                    msg = r.json()["choices"][0]["message"]
                    return _parse(msg.get("content") or "")
                except Exception as e:  # noqa: BLE001
                    last = f"{tag}: bad response {e}"
                    break
            last = f"{tag}: HTTP {r.status_code} {r.text[:200]}"
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(10 * (attempt + 1))
                continue
            _DEAD.add(tag)
            break
    raise RuntimeError(last or f"{p['name']}: failed")


def ask_json(prompt: str, cfg: dict, temperature: float = 0.9, images: list[bytes] | None = None,
             search: bool = False, task: str = ""):
    """images: optional JPEG frames sent with the prompt (for the quality check).
    search: needs Google Search (current trends): only Gemini can do it, so no other provider is used.
    task: e.g. "check" for fact-checks; providers listing it under `first_for` are asked before Gemini."""
    errors = []
    if task and not search:
        for p in cfg["llm"].get("providers", []):
            if task in (p.get("first_for") or []):
                try:
                    out = _provider(p, prompt, temperature, images)
                    log(f"AI answer from {p['name']} ({task})")
                    return out
                except Exception as e:  # noqa: BLE001
                    if "no key" not in str(e):
                        errors.append(str(e)[:200])
    if search and _GEMINI_OUT:
        raise RuntimeError("Google Search needs Gemini, whose daily quota is used up")
    for rnd in range(1 if search else 2):          # Google Search only exists on Gemini: no point waiting
        if rnd:
            log("All AI providers busy; waiting 60s for one more round")
            time.sleep(60)
        try:
            return _gemini(prompt, cfg, temperature, images, search)
        except Exception as e:  # noqa: BLE001
            errors.append(str(e)[:200])
        if search:
            continue
        for p in cfg["llm"].get("providers", []):
            try:
                out = _provider(p, prompt, temperature, images)
                log(f"AI answer from {p['name']}")
                return out
            except Exception as e:  # noqa: BLE001
                if "no key" not in str(e) and "no model" not in str(e):
                    errors.append(str(e)[:200])
    raise RuntimeError("All AI providers failed. " + " | ".join(errors[-4:]))



def available(cfg: dict, names: list[str]) -> list[str]:
    """Which of these writers can answer now (key present, quota not used up)."""
    out = []
    for n in names:
        if n == "gemini":
            if os.environ.get("GEMINI_API_KEY") and not _GEMINI_OUT:
                out.append(n)
            continue
        p = next((x for x in cfg["llm"].get("providers", []) if x["name"] == n), None)
        if not p:
            continue
        if p.get("type") == "google":
            ok = bool(os.environ.get("GEMINI_API_KEY"))
        else:
            ok = bool(os.environ.get(p.get("key_env", ""), ""))
        if ok:
            out.append(n)
    return out


def ask_json_from(name: str, prompt: str, cfg: dict, temperature: float = 0.9):
    """Ask one named writer only (no fallback), so the writers' room gets drafts from different models."""
    if name == "gemini":
        return _gemini(prompt, cfg, temperature, None, False)
    p = next(x for x in cfg["llm"].get("providers", []) if x["name"] == name)
    return _provider(p, prompt, temperature, None)
