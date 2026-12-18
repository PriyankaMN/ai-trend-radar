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

from . import build, career, explain, fetch, rank
from .config import load_settings

log = logging.getLogger("trends")


def _load_json(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log.warning("Ignoring unreadable %s", path)
    return {}


def _save_json(path: Path, data, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (json.dumps(data, separators=(",", ":"), ensure_ascii=False) if compact
            else json.dumps(data, indent=2, ensure_ascii=False))
    path.write_text(text, encoding="utf-8")


def cmd_run(args) -> int:
    s = load_settings(provider=args.provider)
    build.set_local_time(s.local_timezone, s.local_timezone_label)
    log.info("Provider: %s %s", s.provider, s.model)
    raw, errors = fetch.fetch_all(s.sources, s.days)
    tagger = rank.Tagger(s.topics, s.ai_filter, s.region)
    items = rank.rank(raw, tagger, s.days, s.max_items, s.per_source_cap)
    log.info("Kept %d of %d items", len(items), len(raw))
    if not items and errors:
        log.error("No items: every source failed. Is this machine online?")
        return 1
    _save_json(s.data_dir / "items.json", {"errors": errors, "items": [i.to_dict() for i in items]})
    code = _build(s, items, errors)
    _career(s, items, fetch_jobs=True)
    return code


def _career(s, items, fetch_jobs: bool) -> None:
    """Build site/career.html. A failure here never breaks the news page."""
    cfg = s.career
    if not cfg.get("enabled") or not cfg.get("skills"):
        return
    try:
        now = datetime.now(timezone.utc)
        path = s.data_dir / "career.json"
        history = _load_json(path)
        errors: list[str] = []
        jobs_path = s.data_dir / "jobs.json"
        jobs = _load_json(jobs_path).get("jobs", [])
        companies = [src for src in cfg.get("sources", []) if src.get("kind") == "companies"]
        if fetch_jobs:
            tagger = career.SkillTagger(cfg["skills"], s.ai_filter, s.region)
            posts, errors, fetched = career.fetch_jobs(cfg.get("sources", []),
                                                       history.get("fetched", {}), now)
            history = career.update_history(history, posts, tagger, fetched, now)
            _save_json(path, history)
            if any(src["name"] in fetched for src in companies):
                # Today's open jobs replace the old list, so filled jobs drop off.
                failed = {c.get("name") for src in companies for c in src.get("companies", [])
                          if any(e.startswith(f"{src['name']}: {c.get('name')}:") for e in errors)}
                jobs = career.merge_jobs(career.job_cards(posts, tagger), jobs, failed)
                _save_json(jobs_path, {"updated": now.isoformat(), "jobs": jobs}, compact=True)
        for j in jobs:  # jobs kept from an earlier run get today's city and pay reading too
            j["cities"] = career.job_cities(j.get("location", ""))
            j["payn"] = career.pay_numbers(j.get("pay"))
        cap = max((int(src.get("max_per_company", 0)) for src in cfg.get("sources", [])
                   if src.get("kind") == "companies"), default=0)
        a = career.analyse(history, cfg["skills"], now, int(cfg.get("window_days", 30)),
                           int(cfg.get("min_posts", 30)), cap,
                           {src["name"] for src in cfg.get("sources", []) if src.get("kind") == "hn_hiring"})
        page = build.render_career(s.title, a, cfg["skills"], career.news_counts(cfg["skills"], items),
                                   cfg.get("sources", []), career.takeaway(a), now, errors,
                                   s.region.get("label", ""), career.skill_job_counts(jobs))
        s.site_dir.mkdir(parents=True, exist_ok=True)
        (s.site_dir / "career.html").write_text(page, encoding="utf-8")
        company_list = [c for src in companies for c in src.get("companies", [])]
        company_errors = [e for e in errors if any(e.startswith(src["name"]) for src in companies)]
        (s.site_dir / "jobs.html").write_text(
            build.render_jobs(s.title, company_list, len(jobs), now, company_errors), encoding="utf-8")
        _save_json(s.site_dir / "jobs.json", {"generated": now.isoformat(), "jobs": jobs}, compact=True)
        _save_json(s.site_dir / "career.json", {"generated": now.isoformat(), **a})
        log.info("Wrote %s (%d job posts in window)", s.site_dir / "career.html", a["posts"])
    except Exception:  # noqa: BLE001
        log.exception("Career radar failed; the news page is unaffected")
        out = s.site_dir / "career.html"
        if not out.exists():  # keep the menu link working
            out.write_text(build.render_career_unavailable(s.title), encoding="utf-8")


def _build(s, items, errors) -> int:
    cache_path = s.data_dir / "explanations.json"
    cache = _load_json(cache_path)
    labels = {k: v.get("label", k) for k, v in s.topics.items()}
    exps = explain.explain_all(s, items, cache, labels)
    dig = explain.digest(s, items, cache)
    _save_json(cache_path, cache)
    now = datetime.now(timezone.utc)
    page = build.render_page(s.title, items, exps, labels, dig, s.provider, now, errors,
                             s.region.get("label", ""), bool(s.career.get("enabled")))
    out = build.write_site(s.site_dir, page, items, exps, dig, now)
    log.info("Wrote %s", out)
    return 0


def cmd_build(args) -> int:
    """Rebuild the page from data/items.json without fetching again."""
    s = load_settings(provider=args.provider)
    build.set_local_time(s.local_timezone, s.local_timezone_label)
    saved = _load_json(s.data_dir / "items.json")
    items = [fetch.Item.from_dict(d) for d in saved.get("items", [])]
    if not items:
        log.error("No saved items. Run `python -m trends run` first.")
        return 1
    code = _build(s, items, saved.get("errors", []))
    _career(s, items, fetch_jobs=False)
    return code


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
