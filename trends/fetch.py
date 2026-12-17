"""Fetch trend items from RSS/Atom feeds, the arXiv API and Hacker News."""
from __future__ import annotations

import email.utils
import hashlib
import html
import json
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

USER_AGENT = "AI-Trend-Radar/1.0 (open-source news reader)"
TIMEOUT = 20


@dataclass
class Item:
    title: str
    link: str
    source: str
    published: str  # ISO 8601, UTC
    summary: str = ""
    points: int = 0
    topics: list[str] = field(default_factory=list)
    region: bool = False
    ai_only: bool = False
    score: float = 0.0

    @property
    def id(self) -> str:
        return hashlib.sha1(self.link.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["id"] = self.id
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Item":
        d = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**d)


def http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 (https feeds)
        return resp.read()


# ---------------------------------------------------------------- helpers

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def clean_text(raw: str | None, limit: int = 700) -> str:
    if not raw:
        return ""
    text = html.unescape(_TAG_RE.sub(" ", raw))
    text = _WS_RE.sub(" ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


def parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = email.utils.parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        dt = None
    if dt is None:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def safe_link(url: str | None) -> str:
    url = (url or "").strip()
    return url if url.startswith(("https://", "http://")) else ""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


# ---------------------------------------------------------------- parsers

def parse_feed(data: bytes, source: str) -> list[Item]:
    """Parse RSS 2.0 or Atom (arXiv answers in Atom too)."""
    root = ET.fromstring(data)
    items: list[Item] = []
    for el in root.iter():
        if _local(el.tag) not in ("item", "entry"):
            continue
        title = link = date_raw = summary = ""
        for child in el:
            name = _local(child.tag)
            if name == "title" and not title:
                title = clean_text(child.text, 300)
            elif name == "link":
                href = child.get("href")
                if href and child.get("rel", "alternate") == "alternate" and not link:
                    link = href
                elif child.text and child.text.strip() and not link:
                    link = child.text.strip()
            elif name in ("pubDate", "published", "updated", "date") and not date_raw:
                date_raw = child.text or ""
            elif name in ("description", "summary", "encoded", "content") and not summary:
                summary = child.text or ""
        link = safe_link(link)
        dt = parse_date(date_raw)
        if not title or not link or dt is None:
            continue
        items.append(Item(title=title, link=link, source=source,
                          published=dt.isoformat(), summary=clean_text(summary)))
    return items


def parse_hn(data: bytes, source: str, min_points: int) -> list[Item]:
    payload = json.loads(data)
    items = []
    for hit in payload.get("hits", []):
        points = int(hit.get("points") or 0)
        title = clean_text(hit.get("title"), 300)
        if not title or points < min_points:
            continue
        link = safe_link(hit.get("url")) or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
        dt = parse_date(hit.get("created_at"))
        if dt is None:
            continue
        items.append(Item(title=title, link=link, source=source, published=dt.isoformat(),
                          summary=clean_text(hit.get("story_text")), points=points))
    return items


# ---------------------------------------------------------------- URLs

def source_url(src: dict, days: int) -> str:
    kind = src.get("kind", "rss")
    if kind == "rss":
        return src["url"]
    if kind == "arxiv":
        params = {
            "search_query": src["query"],
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "max_results": str(src.get("max_results", 15)),
        }
        return "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params)
    if kind == "hn":
        since = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
        params = {
            "query": src["query"],
            "tags": "story",
            "numericFilters": f"created_at_i>{since}",
            "hitsPerPage": "40",
        }
        return "https://hn.algolia.com/api/v1/search_by_date?" + urllib.parse.urlencode(params)
    raise ValueError(f"Unknown source kind: {kind}")


def fetch_source(src: dict, days: int) -> list[Item]:
    url = source_url(src, days)
    data = http_get(url)
    if src.get("kind") == "hn":
        items = parse_hn(data, src["name"], int(src.get("min_points", 50)))
    else:
        items = parse_feed(data, src["name"])
    ai_only = src.get("ai_only", src.get("kind") in ("arxiv", "hn"))
    for it in items:
        it.ai_only = ai_only
    return items


def fetch_all(sources: list[dict], days: int, workers: int = 8) -> tuple[list[Item], list[str]]:
    """Fetch every source in parallel. Returns (items, errors). A broken feed never stops the run."""
    items: list[Item] = []
    errors: list[str] = []

    def one(src):
        try:
            return src, fetch_source(src, days), None
        except Exception as exc:  # noqa: BLE001 - report and carry on
            return src, [], f"{src.get('name')}: {exc.__class__.__name__}: {exc}"

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for src, got, err in pool.map(one, sources):
            if err:
                log.warning("Skipped %s", err)
                errors.append(err)
            else:
                log.info("%-32s %3d items", src.get("name"), len(got))
                items.extend(got)
    return items, errors
