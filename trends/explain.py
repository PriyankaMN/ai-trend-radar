"""Turn each item into plain words, opportunities and ways to use it, with an LLM.

Providers (set LLM_PROVIDER):
  ollama     - a model on your own machine, free (https://ollama.com)
  anthropic  - Claude API, needs ANTHROPIC_API_KEY
  openai     - any OpenAI-compatible API (OpenAI, Groq, Google Gemini, OpenRouter...),
               needs OPENAI_API_KEY, OPENAI_BASE_URL and LLM_MODEL
  none       - no LLM; shows the source's own summary and topic-based tips
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.error
import urllib.request

from .config import Settings
from .fetch import Item

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You explain AI news to a busy reader who is {profile}.
You only know the headline and short summary you are given. Do not invent facts,
numbers, names or dates that are not in them. If the summary is thin, say what the
item appears to be about and keep claims modest.

Answer with JSON only, no other text, in exactly this shape:
{{
  "plain": "2-3 short sentences in everyday words: what happened and why it matters. Explain any jargon with a simple comparison.",
  "opportunities": ["2-3 concrete opportunities this opens up: jobs, skills in demand, products, services or businesses"],
  "how_to_use": ["2-3 practical things the reader could do this week to learn from or use this, specific and small"],
  "level": "one of: beginner, intermediate, advanced (how technical the original item is)"
}}"""

ITEM_PROMPT = """Source: {source}
Topics: {topics}
Headline: {title}
Summary: {summary}"""

DIGEST_PROMPT = """Here are this week's top AI headlines, one per line:
{lines}

Find the 3 to 5 biggest themes. Answer with JSON only:
{{
  "headline": "one plain sentence on what this week in AI was mostly about",
  "themes": [{{"name": "short theme name", "what": "one plain sentence", "why_it_matters": "one sentence for {profile}"}}]
}}"""

TOPIC_TIPS = {
    "models": (
        "Each new model makes some tasks cheaper and faster, which opens room for new products and services.",
        "Try the new model on a task from your own day, like a summary or an email, and compare it with what you use now.",
    ),
    "tools": (
        "New AI tools let one person do work that used to take a team, for example writing, coding or design.",
        "Pick one small chore you repeat every week and try this tool on it for 15 minutes.",
    ),
    "business": (
        "Where money and hiring go shows which AI skills and services companies will pay for next.",
        "Note which companies and roles are named, and look at one of their job posts to see the skills asked for.",
    ),
    "policy": (
        "New rules create work for people who help companies follow them, and change what products can do.",
        "Find out whether this rule applies where you live or work, and what it changes for people like you.",
    ),
    "security": (
        "As more products use AI, people who can spot and prevent misuse, scams and leaks are in demand.",
        "Check the AI tools you use for what data they keep, and turn on any privacy settings they offer.",
    ),
    "hardware": (
        "Chips and datacenters decide how cheap and fast AI gets, and where the jobs to build and run them appear.",
        "Note which companies and places are building, and what that means for AI prices and jobs near you.",
    ),
    "science": (
        "AI is speeding up work in health and science, creating roles that mix domain knowledge with AI skills.",
        "Read the original announcement and note what problem it solves and who it will help first.",
    ),
    "general": (
        "Following AI news helps you spot which skills and services will be in demand next.",
        "Write a three-line summary of this item in your own words and share it.",
    ),
}


class LLMError(RuntimeError):
    pass


def _post_json(url: str, body: dict, headers: dict, timeout: int = 120) -> dict:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:300].decode("utf-8", "replace")
        raise LLMError(f"HTTP {exc.code} from {url.split('?')[0]}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise LLMError(f"Could not reach {url.split('?')[0]}: {exc.reason}") from exc


def call_llm(settings: Settings, system: str, user: str) -> str:
    p = settings.provider
    if p == "ollama":
        out = _post_json(f"{settings.ollama_url}/api/chat", {
            "model": settings.model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }, {}, timeout=300)
        return out.get("message", {}).get("content", "")
    if p == "anthropic":
        if not settings.api_key:
            raise LLMError("Set ANTHROPIC_API_KEY to use the anthropic provider.")
        out = _post_json("https://api.anthropic.com/v1/messages", {
            "model": settings.model,
            "max_tokens": 900,
            "temperature": 0.2,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }, {"x-api-key": settings.api_key, "anthropic-version": "2023-06-01"})
        return "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
    if p == "openai":
        if not settings.api_key:
            raise LLMError("Set OPENAI_API_KEY to use the openai provider.")
        if not settings.model:
            raise LLMError("Set LLM_MODEL to the model name your provider uses.")
        out = _post_json(f"{settings.openai_base_url}/chat/completions", {
            "model": settings.model,
            "temperature": 0.2,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }, {"Authorization": f"Bearer {settings.api_key}"})
        return out["choices"][0]["message"]["content"]
    raise LLMError(f"Provider '{p}' does not call an LLM.")


def parse_json_reply(text: str) -> dict:
    """Pull the first JSON object out of a model reply (models sometimes add code fences)."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.MULTILINE).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise LLMError("Model reply had no JSON object.")
    return json.loads(text[start:end + 1])


def _as_list(value, limit: int = 3, max_len: int = 300) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [str(v).strip()[:max_len] for v in value if str(v).strip()][:limit]


def normalise(raw: dict) -> dict:
    level = str(raw.get("level", "")).strip().lower()
    return {
        "plain": str(raw.get("plain", "")).strip()[:900],
        "opportunities": _as_list(raw.get("opportunities")),
        "how_to_use": _as_list(raw.get("how_to_use")),
        "level": level if level in ("beginner", "intermediate", "advanced") else "",
    }


def fallback(item: Item) -> dict:
    sentences = re.split(r"(?<=[.!?])\s+", item.summary)
    plain = " ".join(sentences[:2]).strip() or item.title
    opps, uses = [], []
    for t in item.topics or ["general"]:
        o, u = TOPIC_TIPS.get(t, TOPIC_TIPS["general"])
        opps.append(o)
        uses.append(u)
    return {"plain": plain, "opportunities": opps[:3], "how_to_use": uses[:3], "level": ""}


def explain_item(settings: Settings, item: Item, topic_labels: dict[str, str]) -> dict:
    system = SYSTEM_PROMPT.format(profile=settings.profile)
    user = ITEM_PROMPT.format(
        source=item.source,
        topics=", ".join(topic_labels.get(t, t) for t in item.topics),
        title=item.title,
        summary=item.summary or "(no summary given)",
    )
    reply = call_llm(settings, system, user)
    result = normalise(parse_json_reply(reply))
    if not result["plain"]:
        raise LLMError("Model reply had an empty 'plain' field.")
    return result


def explain_all(settings: Settings, items: list[Item], cache: dict,
                topic_labels: dict[str, str]) -> dict[str, dict]:
    """Return {item_id: explanation}. Reuses cached answers so each item costs one call, once."""
    results: dict[str, dict] = {}
    calls = 0
    for it in items:
        cached = cache.get(it.id)
        if cached and (cached.get("by") == settings.provider or settings.provider == "none"):
            results[it.id] = cached
            continue
        if settings.provider == "none" or calls >= settings.max_explain:
            results[it.id] = {**fallback(it), "by": "none"}
            continue
        calls += 1
        try:
            exp = explain_item(settings, it, topic_labels)
            exp["by"] = settings.provider
            cache[it.id] = exp
            results[it.id] = exp
            log.info("Explained: %s", it.title[:70])
        except (LLMError, ValueError, KeyError, json.JSONDecodeError) as exc:
            log.warning("Could not explain '%s': %s", it.title[:60], exc)
            results[it.id] = {**fallback(it), "by": "none"}
    return results


def digest(settings: Settings, items: list[Item], cache: dict) -> dict | None:
    if settings.provider == "none" or not items:
        return cache.get("_digest")
    top = items[:15]
    key = hashlib.sha1("|".join(i.id for i in top).encode()).hexdigest()[:12]
    if cache.get("_digest", {}).get("key") == key:
        return cache["_digest"]
    lines = "\n".join(f"- {i.title} ({i.source})" for i in top)
    try:
        reply = call_llm(settings, "You summarise AI news in plain words.",
                         DIGEST_PROMPT.format(lines=lines, profile=settings.profile))
        raw = parse_json_reply(reply)
        themes = []
        for t in raw.get("themes", [])[:5]:
            if isinstance(t, dict) and t.get("name"):
                themes.append({k: str(t.get(k, "")).strip()[:300]
                               for k in ("name", "what", "why_it_matters")})
        result = {"key": key, "headline": str(raw.get("headline", "")).strip()[:300], "themes": themes}
        cache["_digest"] = result
        return result
    except (LLMError, ValueError, KeyError, json.JSONDecodeError) as exc:
        log.warning("Could not write the weekly digest: %s", exc)
        return cache.get("_digest")
