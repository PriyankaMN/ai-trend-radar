"""Tag items with topics, drop duplicates and off-topic items, and rank what's left."""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from .fetch import Item

GENERAL = "general"
GENERAL_LABEL = "General AI"
SKIP_PREFIXES = ("sponsored", "advertisement", "partner content", "webinar:")


def compile_keywords(words: list[str]) -> re.Pattern | None:
    """'chip*' matches words starting with chip; other words match whole words."""
    parts = []
    for w in words:
        w = w.strip().lower()
        if not w:
            continue
        if w.endswith("*"):
            parts.append(r"\b" + re.escape(w[:-1]))
        else:
            parts.append(r"\b" + re.escape(w) + r"\b")
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None


class Tagger:
    def __init__(self, topics: dict[str, dict], ai_filter: list[str]):
        self.topics = {
            key: (compile_keywords(t.get("keywords", [])), float(t.get("weight", 1.0)))
            for key, t in topics.items()
        }
        dc = topics.get("datacenter", {})
        self.asia = compile_keywords(dc.get("asia_keywords", []))
        self.asia_boost = float(dc.get("asia_boost", 0.5))
        self.ai = compile_keywords(ai_filter)
        self.weights = {k: w for k, (_, w) in self.topics.items()}

    def tag(self, item: Item) -> None:
        text = f"{item.title} {item.summary}"
        item.topics = [k for k, (rx, _) in self.topics.items() if rx and rx.search(text)]
        item.asia = bool("datacenter" in item.topics and self.asia and self.asia.search(text))

    def is_ai(self, item: Item) -> bool:
        if item.ai_only:
            return True
        text = f"{item.title} {item.summary}"
        return bool(self.ai and self.ai.search(text))


def _norm_title(title: str) -> str:
    words = re.findall(r"[a-z0-9]+", title.lower())
    return " ".join(words[:10])


def rank(items: list[Item], tagger: Tagger, days: int, max_items: int,
         per_source_cap: int, now: datetime | None = None) -> list[Item]:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=days)

    seen_links, seen_titles = set(), set()
    kept: list[Item] = []
    for it in items:
        published = datetime.fromisoformat(it.published)
        if published < cutoff or published > now + timedelta(hours=6):
            continue
        key = _norm_title(it.title)
        if it.link in seen_links or key in seen_titles:
            continue
        if it.title.lower().startswith(SKIP_PREFIXES) or not tagger.is_ai(it):
            continue
        tagger.tag(it)
        if not it.topics:
            it.topics = [GENERAL]
        seen_links.add(it.link)
        seen_titles.add(key)

        age_days = (now - published).total_seconds() / 86400
        recency = max(0.0, 1.0 - age_days / days)
        topic_score = min(2.0, sum(tagger.weights.get(t, 0.3) for t in it.topics))
        popularity = min(1.0, math.log10(it.points + 1) / 3) if it.points else 0.0
        it.score = round(topic_score + recency + popularity + (tagger.asia_boost if it.asia else 0.0), 3)
        kept.append(it)

    kept.sort(key=lambda i: i.score, reverse=True)

    per_source: Counter = Counter()
    out: list[Item] = []
    for it in kept:
        if per_source[it.source] >= per_source_cap:
            continue
        per_source[it.source] += 1
        out.append(it)
        if len(out) >= max_items:
            break
    return out
