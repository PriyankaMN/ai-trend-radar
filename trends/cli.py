"""Command line: python -m trends run | build | serve"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import logging
import socketserver
from datetime import datetime, timezone
from pathlib import Path

from . import build, explain, fetch, rank
from .config import load_settings

log = logging.getLogger("trends")


def _load_json(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log.warning("Ignoring unreadable %s", path)
    return {}


def _save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def cmd_run(args) -> int:
    s = load_settings(provider=args.provider)
    log.info("Provider: %s %s", s.provider, s.model)
    raw, errors = fetch.fetch_all(s.sources, s.days)
    tagger = rank.Tagger(s.topics, s.ai_filter, s.region)
    items = rank.rank(raw, tagger, s.days, s.max_items, s.per_source_cap)
    log.info("Kept %d of %d items", len(items), len(raw))
    if not items and errors:
        log.error("No items: every source failed. Is this machine online?")
        return 1
    _save_json(s.data_dir / "items.json", {"errors": errors, "items": [i.to_dict() for i in items]})
    return _build(s, items, errors)


def _build(s, items, errors) -> int:
    cache_path = s.data_dir / "explanations.json"
    cache = _load_json(cache_path)
    labels = {k: v.get("label", k) for k, v in s.topics.items()}
    exps = explain.explain_all(s, items, cache, labels)
    dig = explain.digest(s, items, cache)
    _save_json(cache_path, cache)
    now = datetime.now(timezone.utc)
    page = build.render_page(s.title, items, exps, labels, dig, s.provider, now, errors,
                             s.region.get("label", ""))
    out = build.write_site(s.site_dir, page, items, exps, dig, now)
    log.info("Wrote %s", out)
    return 0


def cmd_build(args) -> int:
    """Rebuild the page from data/items.json without fetching again."""
    s = load_settings(provider=args.provider)
    saved = _load_json(s.data_dir / "items.json")
    items = [fetch.Item.from_dict(d) for d in saved.get("items", [])]
    if not items:
        log.error("No saved items. Run `python -m trends run` first.")
        return 1
    return _build(s, items, saved.get("errors", []))


def cmd_serve(args) -> int:
    s = load_settings()
    if not (s.site_dir / "index.html").exists():
        log.error("No site yet. Run `python -m trends run` first.")
        return 1
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(s.site_dir))
    with socketserver.TCPServer(("127.0.0.1", args.port), handler) as httpd:
        print(f"Open http://localhost:{args.port}  (Ctrl+C to stop)")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m trends", description="AI Trend Radar")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="fetch, explain and build the site")
    r.add_argument("--provider", choices=["ollama", "anthropic", "openai", "none"])
    b = sub.add_parser("build", help="rebuild the site from saved items")
    b.add_argument("--provider", choices=["ollama", "anthropic", "openai", "none"])
    sv = sub.add_parser("serve", help="preview the site on your computer")
    sv.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    return {"run": cmd_run, "build": cmd_build, "serve": cmd_serve}[args.cmd](args)
