"""Shared helpers for the GrowLoop engine (stdlib only)."""

from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.environ.get("ENGINE_ROOT", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
API_VERSION = os.environ.get("IG_API_VERSION", "v24.0")
GRAPH = os.environ.get("GRAPH_BASE", f"https://graph.facebook.com/{API_VERSION}")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    try:
        return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.timezone.utc)
    except ValueError:
        return None


def log(*a) -> None:
    print(f"[{iso(now())}]", *a, flush=True)


def path(*p: str) -> str:
    return os.path.join(ROOT, *p)


def read_json(p: str, default):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(p: str, data) -> None:
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------- Instagram Graph API ----------------

class IGError(Exception):
    pass


def graph(method: str, p: str, **params) -> dict:
    params["access_token"] = os.environ.get("IG_ACCESS_TOKEN", "")
    data = urllib.parse.urlencode(params).encode()
    url = f"{GRAPH}/{p}"
    req = (urllib.request.Request(f"{url}?{data.decode()}") if method == "GET"
           else urllib.request.Request(url, data=data, method="POST"))
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            err = json.loads(body).get("error", {})
            raise IGError(f"{err.get('error_user_msg') or err.get('message') or body} (code {err.get('code')})") from None
        except ValueError:
            raise IGError(f"HTTP {e.code}: {body[:300]}") from None


# ---------------- Gemini (free tier) ----------------

class AIError(Exception):
    pass


_MODELS: list[str] | None = None


def _version(name: str) -> tuple:
    import re
    m = re.search(r"gemini-(\d+)(?:\.(\d+))?", name)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)


def gemini_models(key: str) -> list[str]:
    """Ask Google which models this key can use; newest text 'flash' models first (then flash-lite)."""
    global _MODELS
    if _MODELS is not None:
        return _MODELS
    found = []
    try:
        url = "https://generativelanguage.googleapis.com/v1beta/models?" + urllib.parse.urlencode(
            {"key": key, "pageSize": 200})
        with urllib.request.urlopen(url, timeout=60) as r:
            data = json.loads(r.read().decode())
        for m in data.get("models", []):
            name = m.get("name", "").removeprefix("models/")
            if "generateContent" not in m.get("supportedGenerationMethods", []):
                continue
            low = name.lower()
            if "flash" not in low or any(x in low for x in ("image", "tts", "audio", "live", "embedding", "vision",
                                                            "thinking", "exp", "learnlm")):
                continue
            found.append(name)
    except Exception as e:  # noqa: BLE001
        log("Could not list Gemini models:", e)
    preview = lambda n: "preview" in n  # noqa: E731
    lite = lambda n: "lite" in n  # noqa: E731
    found.sort(key=lambda n: (tuple(-v for v in _version(n)), preview(n), lite(n), len(n)))
    _MODELS = found[:6] or ["gemini-flash-latest", "gemini-flash-lite-latest"]
    log("Gemini models to try:", _MODELS)
    return _MODELS


def gemini_json(system: str, prompt: str, max_tokens: int = 16000):
    """Ask Gemini (free tier) for JSON, trying the newest available flash models in order."""
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise AIError("GEMINI_API_KEY secret missing in GitHub repo secrets")
    last = "unknown error"
    for model in gemini_models(key):
        thinking = True
        for attempt in range(3):
            cfg = {"maxOutputTokens": max_tokens, "temperature": 0.95, "responseMimeType": "application/json"}
            if thinking and model.startswith("gemini-2"):
                cfg["thinkingConfig"] = {"thinkingBudget": 0}  # 2.x: thinking would eat the output budget
            body = json.dumps({
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": cfg,
            }).encode()
            url = (f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?"
                   + urllib.parse.urlencode({"key": key}))
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            data = None
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = json.loads(r.read().decode())
                cand = data["candidates"][0]
                text = "".join(p.get("text", "") for p in cand["content"]["parts"] if not p.get("thought"))
                text = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
                return json.loads(text)
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="replace")
                last = f"{model} HTTP {e.code}: {msg[:300]}"
                log("Gemini error:", last.replace("\n", " ")[:300])
                if e.code in (401, 403) or "API key" in msg:
                    raise AIError(f"Gemini key problem: {last}") from None
                if e.code == 400 and "thinking" in msg.lower():
                    thinking = False
                    continue
                if e.code in (404, 429, 503) or e.code == 400:
                    break  # model gone / quota / overload -> next model
                time.sleep(5)
            except (KeyError, IndexError, ValueError, TypeError) as e:
                reason = ""
                try:
                    reason = data["candidates"][0].get("finishReason", "") if data else ""
                except Exception:  # noqa: BLE001
                    pass
                last = f"{model} bad response ({reason}): {e}"
                log("Gemini error:", last)
                time.sleep(3)
            except urllib.error.URLError as e:
                last = f"{model} network: {e}"
                time.sleep(5)
    raise AIError(last)
