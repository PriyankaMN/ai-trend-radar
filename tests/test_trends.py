"""Run with: python -m unittest discover -s tests -v   (no network, no API key needed)"""
import email.utils
import json
import urllib.parse
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from trends import build, career, cli, explain, fetch, rank
from trends.config import load_settings

NOW = datetime.now(timezone.utc)
RFC = lambda d: email.utils.format_datetime(NOW - timedelta(days=d))  # noqa: E731
ISO = lambda d: (NOW - timedelta(days=d)).isoformat().replace("+00:00", "Z")  # noqa: E731

RSS = f"""<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Test</title>
<item><title>New prompt injection attack hits AI agents</title><link>https://example.com/a</link>
<pubDate>{RFC(1)}</pubDate><description>&lt;p&gt;Researchers show a jailbreak that makes an agent leak data.&lt;/p&gt;</description></item>
<item><title>Hyperscaler opens a 500 MW data center in Johor, Malaysia</title><link>https://example.com/b</link>
<pubDate>{RFC(2)}</pubDate><description>The AI campus will host GPUs for cloud customers across Asia.</description></item>
<item><title>Old news about GPUs</title><link>https://example.com/old</link>
<pubDate>{RFC(40)}</pubDate><description>Too old to keep.</description></item>
<item><title>Sponsored: Why modern DCIM is the foundation for AI-ready data centers</title><link>https://example.com/ad</link>
<pubDate>{RFC(1)}</pubDate></item>
<item><title>Bakery wins award</title><link>https://example.com/bread</link>
<pubDate>{RFC(1)}</pubDate><description>Nothing to do with tech.</description></item>
<item><title>javascript link</title><link>javascript:alert(1)</link><pubDate>{RFC(1)}</pubDate></item>
</channel></rss>""".encode()

ATOM = f"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>HBM4 memory doubles bandwidth for AI accelerators</title>
<link rel="alternate" href="https://example.com/c"/><updated>{ISO(0.5)}</updated>
<summary>New high bandwidth memory for chips.</summary></entry>
<entry><title>New prompt injection attack hits AI agents!</title>
<link href="https://example.com/a-dup"/><published>{ISO(1)}</published></entry>
</feed>""".encode()

HN = json.dumps({"hits": [
    {"title": "Show HN: A local LLM agent framework", "url": "https://example.com/d",
     "points": 320, "created_at": ISO(1), "objectID": "1"},
    {"title": "Low score story", "url": "https://example.com/e", "points": 3,
     "created_at": ISO(1), "objectID": "2"},
    {"title": "Ask HN: GPUs at home?", "url": None, "points": 120,
     "created_at": ISO(2), "objectID": "3"},
]}).encode()


def fake_get(url):
    if "algolia" in url:
        return HN
    if "atom" in url:
        return ATOM
    if "broken" in url:
        raise OSError("connection refused")
    return RSS


SOURCES = [
    {"name": "Feed A", "kind": "rss", "url": "https://feed.test/rss", "ai_only": False},
    {"name": "Feed B", "kind": "rss", "url": "https://feed.test/atom", "ai_only": True},
    {"name": "Broken", "kind": "rss", "url": "https://feed.test/broken"},
    {"name": "Hacker News", "kind": "hn", "query": "LLM", "min_points": 50},
]


class ParseTests(unittest.TestCase):
    def test_rss(self):
        items = fetch.parse_feed(RSS, "A")
        links = [i.link for i in items]
        self.assertIn("https://example.com/a", links)
        self.assertNotIn("javascript:alert(1)", links)  # unsafe links dropped
        a = next(i for i in items if i.link.endswith("/a"))
        self.assertEqual(a.summary, "Researchers show a jailbreak that makes an agent leak data.")

    def test_atom(self):
        items = fetch.parse_feed(ATOM, "B")
        self.assertEqual(items[0].link, "https://example.com/c")
        self.assertEqual(len(items), 2)

    def test_hn(self):
        items = fetch.parse_hn(HN, "HN", 50)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[1].link, "https://news.ycombinator.com/item?id=3")

    def test_fetch_all_survives_broken_source(self):
        with mock.patch.object(fetch, "http_get", side_effect=fake_get):
            items, errors = fetch.fetch_all(SOURCES, 7)
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].startswith("Broken"))
        self.assertTrue(items)


class RankTests(unittest.TestCase):
    def setUp(self):
        self.s = load_settings()
        with mock.patch.object(fetch, "http_get", side_effect=fake_get):
            self.raw, _ = fetch.fetch_all(SOURCES, 7)
        self.items = rank.rank(self.raw, rank.Tagger(self.s.topics, self.s.ai_filter), 7, 40, 6)

    def test_filters_old_offtopic_and_duplicates(self):
        titles = [i.title for i in self.items]
        self.assertNotIn("Old news about GPUs", titles)
        self.assertNotIn("Bakery wins award", titles)
        self.assertFalse(any(t.startswith("Sponsored") for t in titles))
        self.assertEqual(sum("prompt injection" in t.lower() for t in titles), 1)

    def test_topics(self):
        by = {i.link: i for i in self.items}
        self.assertIn("security", by["https://example.com/a"].topics)
        self.assertIn("hardware", by["https://example.com/b"].topics)
        self.assertIn("hardware", by["https://example.com/c"].topics)
        self.assertIn("tools", by["https://example.com/d"].topics)
        self.assertFalse(by["https://example.com/b"].region)  # no [region] set by default

    def test_optional_region_boost(self):
        region = {"label": "Asia", "boost": 0.6, "keywords": ["malaysia*", "asia*"]}
        items = rank.rank(self.raw, rank.Tagger(self.s.topics, self.s.ai_filter, region), 7, 40, 6)
        dc = next(i for i in items if i.link == "https://example.com/b")
        self.assertTrue(dc.region)
        page = build.render_page("T", items, {}, {"hardware": "Chips"}, None, "none", region_label="Asia")
        self.assertIn('class="tag t-region">Asia<', page)

    def test_broad_topics(self):
        tagger = rank.Tagger(self.s.topics, self.s.ai_filter)
        cases = {
            "EU lawmakers agree on new AI Act rules for chatbots": "policy",
            "AI startup raises $200 million in Series B funding": "business",
            "New AI model helps doctors spot cancer earlier": "science",
            "OpenAI rolls out a new ChatGPT feature for students": "tools",
        }
        for title, topic in cases.items():
            it = fetch.Item(title, "https://x.test/" + topic, "S", NOW.isoformat())
            tagger.tag(it)
            self.assertIn(topic, it.topics, title)

    def test_keyword_prefix_and_whole_word(self):
        rx = rank.compile_keywords(["chip*", "arm"])
        self.assertTrue(rx.search("new chiplets"))
        self.assertTrue(rx.search("ARM cores"))
        self.assertFalse(rx.search("the army"))

    def test_per_source_cap(self):
        items = rank.rank(self.raw, rank.Tagger(self.s.topics, self.s.ai_filter), 7, 40, 1)
        sources = [i.source for i in items]
        self.assertEqual(len(sources), len(set(sources)))


class ExplainTests(unittest.TestCase):
    def test_parse_json_with_fences(self):
        reply = 'Sure!\n```json\n{"plain": "Hi", "opportunities": "one", "how_to_use": ["a","b","c","d"]}\n```'
        out = explain.normalise(explain.parse_json_reply(reply))
        self.assertEqual(out["opportunities"], ["one"])
        self.assertEqual(len(out["how_to_use"]), 3)

    def test_cache_and_fallback(self):
        s = load_settings(provider="ollama")
        s.max_explain = 1
        items = [fetch.Item("Agent jailbreak", "https://x.test/1", "S", NOW.isoformat(),
                            "A new attack. More text.", topics=["security"]),
                 fetch.Item("GPU news", "https://x.test/2", "S", NOW.isoformat(),
                            "Faster chips.", topics=["hardware"])]
        reply = json.dumps({"plain": "Plain words.", "opportunities": ["o"],
                            "how_to_use": ["u"], "level": "beginner"})
        cache = {}
        with mock.patch.object(explain, "call_llm", return_value=reply) as m:
            out = explain.explain_all(s, items, cache, {})
        self.assertEqual(m.call_count, 1)  # max_explain respected
        self.assertEqual(out[items[0].id]["plain"], "Plain words.")
        self.assertEqual(out[items[1].id]["by"], "none")  # fallback for the rest
        with mock.patch.object(explain, "call_llm") as m2:
            explain.explain_all(s, items[:1], cache, {})
        m2.assert_not_called()  # cached

    def test_llm_failure_falls_back(self):
        s = load_settings(provider="ollama")
        it = fetch.Item("x", "https://x.test/3", "S", NOW.isoformat(), "Summary here.", topics=["models"])
        with mock.patch.object(explain, "call_llm", side_effect=explain.LLMError("down")):
            out = explain.explain_all(s, [it], {}, {})
        self.assertEqual(out[it.id]["plain"], "Summary here.")


class BuildTests(unittest.TestCase):
    def test_html_is_escaped(self):
        it = fetch.Item('<script>alert("x")</script>', "https://x.test/4", "S", NOW.isoformat(),
                        topics=["security"])
        exp = {"plain": "<img src=x onerror=alert(1)>", "opportunities": ["<b>o</b>"], "how_to_use": []}
        page = build.render_page("T", [it], {it.id: exp}, {"security": "AI security"}, None, "none")
        self.assertNotIn('<script>alert("x")', page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;img src=x", page)

    def test_new_badge(self):
        fresh = fetch.Item("Fresh GPU news", "https://x.test/5", "S", (NOW - timedelta(hours=3)).isoformat(),
                           topics=["hardware"])
        old = fetch.Item("Older GPU news", "https://x.test/6", "S", (NOW - timedelta(days=3)).isoformat(),
                         topics=["hardware"])
        page = build.render_page("T", [fresh, old], {}, {"hardware": "Chips"}, None, "none", NOW)
        self.assertEqual(page.count('class="tag new"'), 1)
        self.assertIn('data-topic="new"', page)
        self.assertIn('data-topics="hardware new"', page)

    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"SITE_DIR": f"{tmp}/site", "DATA_DIR": f"{tmp}/data", "LLM_PROVIDER": "none"}
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(fetch, "http_get", side_effect=fake_get), \
                 mock.patch("trends.config.load_settings", wraps=load_settings):
                s = load_settings()
                s.sources = SOURCES
                with mock.patch.object(cli, "load_settings", return_value=s):
                    self.assertEqual(cli.main(["run"]), 0)
                    self.assertEqual(cli.main(["build"]), 0)
            html = Path(tmp, "site", "index.html").read_text()
            data = json.loads(Path(tmp, "site", "trends.json").read_text())
            self.assertIn("In plain words", html)
            self.assertIn("Opportunities", html)
            self.assertIn("1 source(s) could not be read", html)
            self.assertIn('data-generated="', html)
            self.assertIn('id="stale"', html)
            self.assertGreaterEqual(len(data["items"]), 4)
            self.assertIn("What the numbers say", Path(tmp, "site", "career.html").read_text())
            self.assertIn('href="career.html"', html)
            self.assertIn('href="jobs.html"', html)
            self.assertIn("<h1>Jobs</h1>", Path(tmp, "site", "jobs.html").read_text())
            self.assertIn("jobs", json.loads(Path(tmp, "site", "jobs.json").read_text()))
            self.assertIn(" UTC (", html)  # local time shown next to UTC



class InteractiveTests(unittest.TestCase):
    def test_page_has_interactive_controls(self):
        it = fetch.Item("Chip news", "https://x.test/9", "S", NOW.isoformat(), "Summary.", topics=["hardware"])
        exp = {"plain": "P", "opportunities": ["O"], "how_to_use": ["U"]}
        page = build.render_page("T", [it], {it.id: exp}, {"hardware": "Chips"}, None, "none", NOW)
        for needle in ('id="item-' + it.id + '"', 'class="act save"', 'class="act mark"', 'class="act share"',
                       'id="sort"', 'id="hideread"', 'data-topic="saved"', "<details>",
                       '<span class="n">1</span>'):
            self.assertIn(needle, page)


# ---------------------------------------------------------------- career radar

TS = lambda d: int((NOW - timedelta(days=d)).timestamp())  # noqa: E731
HN_THREADS = json.dumps({"hits": [
    {"title": "Ask HN: Who wants to be hired? (December 2026)", "objectID": "3", "created_at_i": TS(1)},
    {"title": "Ask HN: Who is hiring? (December 2026)", "objectID": "2", "created_at_i": TS(5)},
    {"title": "Ask HN: Who is hiring? (November 2026)", "objectID": "1", "created_at_i": TS(40)},
]}).encode()
HN_DEC = json.dumps({"children": [
    {"id": 21, "created_at_i": TS(4), "text": "Acme | ML Engineer | REMOTE | PyTorch, LLM agents, RAG with pgvector"},
    {"id": 22, "created_at_i": TS(3), "text": "Beta | Backend | Bengaluru | Python, Postgres, Kubernetes"},
    {"id": 23, "created_at_i": TS(3), "text": ""},
]}).encode()
HN_NOV = json.dumps({"children": [
    {"id": 11, "created_at_i": TS(38), "text": "Gamma | Data engineer | Spark, Airflow, SQL"},
    {"id": 12, "created_at_i": TS(37), "text": "Delta | Frontend | React, TypeScript"},
]}).encode()
REMOTIVE = json.dumps({"0-legal-notice": "x", "job-count": 1, "jobs": [
    {"id": 7, "title": "AI Engineer", "category": "Software Development", "publication_date": ISO(2),
     "candidate_required_location": "Worldwide", "description": "<p>Build <b>LLM</b> apps in Python on AWS</p>"}]}).encode()
REMOTEOK = json.dumps([{"legal": "notice"},
    {"id": "9", "position": "Rust developer", "tags": ["rust", "gpu"], "epoch": TS(1), "description": "CUDA kernels"}]).encode()
HIMALAYAS = json.dumps({"jobs": [{"title": "Security Engineer", "guid": "h1", "pubDate": TS(2),
    "categories": ["Security"], "locationRestrictions": ["India"], "description": "AppSec and prompt injection"}],
    "nextCursor": ""}).encode()
ARBEITNOW = json.dumps({"data": [{"slug": "a1", "title": "Data Engineer", "tags": ["dbt"], "remote": False,
    "location": "Berlin", "created_at": TS(6), "description": "SQL and Snowflake"}]}).encode()
SKILLS = [
    {"name": "LLMs", "keywords": ["llm*"], "search": "LLM", "what": "W", "start": "S"},
    {"name": "Python", "keywords": ["python"]},
    {"name": "Rust", "keywords": ["rust"]},
    {"name": "Data", "keywords": ["data engineer*", "spark", "dbt"]},
    {"name": "Security", "keywords": ["appsec", "prompt injection"]},
]


def fake_jobs(url):
    if "search_by_date" in url:
        return HN_THREADS
    if url.endswith("/items/2"):
        return HN_DEC
    if url.endswith("/items/1"):
        return HN_NOV
    if url.endswith("/items/3"):
        raise AssertionError("'Who wants to be hired?' must be skipped")
    if "remotive" in url:
        return REMOTIVE
    if "remoteok" in url:
        return REMOTEOK
    if "himalayas" in url:
        return HIMALAYAS
    if "arbeitnow" in url:
        return ARBEITNOW
    raise OSError("offline")


JOB_SOURCES = [{"name": n, "kind": k} for n, k in (("HN", "hn_hiring"), ("Remotive", "remotive"),
               ("Remote OK", "remoteok"), ("Himalayas", "himalayas"), ("Arbeitnow", "arbeitnow"))]


class CareerTests(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual([t["id"] for t in career.parse_hn_threads(HN_THREADS)], ["2", "1"])
        posts = career.parse_hn_thread(HN_DEC, "HN")
        self.assertEqual(len(posts), 2)  # the empty comment is dropped
        self.assertTrue(posts[0].remote)
        self.assertEqual(len(career.parse_remoteok(REMOTEOK, "R")), 1)  # legal notice skipped
        hp, cursor = career.parse_himalayas(HIMALAYAS, "H")
        self.assertEqual((len(hp), cursor), (1, ""))
        self.assertFalse(career.parse_arbeitnow(ARBEITNOW, "A")[0].remote)

    def test_counts_and_change(self):
        posts, errors, fetched = career.fetch_jobs(JOB_SOURCES, {}, NOW, get=fake_jobs)
        self.assertEqual(errors, [])
        self.assertEqual(len(posts), 8)
        tagger = career.SkillTagger(SKILLS, ["llm*", "ai"], {"keywords": ["india", "bengaluru"]})
        h = career.update_history({}, posts, tagger, fetched, NOW)
        self.assertNotIn("text", json.dumps(h))  # posts themselves are never stored
        # Every board here was first read today, so none can be compared...
        self.assertEqual(career.analyse(h, SKILLS, NOW, window_days=30, min_posts=2)["compared"], [])
        # ...except HN, whose monthly threads hold the earlier month in full.
        a = career.analyse(h, SKILLS, NOW, window_days=30, min_posts=2, complete={"HN"})
        rows = {r["name"]: r for r in a["skills"]}
        self.assertEqual(a["posts"], 6)
        self.assertEqual(a["posts_before"], 2)
        self.assertEqual(rows["Data"]["count"], 1)
        # Rises and falls compare only boards seen in both windows (here just HN): 1 of 2 -> 0 of 2.
        self.assertEqual(a["compared"], ["HN"])
        self.assertEqual(rows["Data"]["change"], -50.0)
        self.assertEqual(rows["Python"]["now"], round(200 / 6, 1))  # the share itself uses every board
        self.assertEqual(a["region"], round(200 / 6))
        self.assertTrue(any("Rising fastest" in x for x in career.takeaway(a)))
        self.assertTrue(any("compare HN with itself" in x for x in career.takeaway(a)))

    def test_throttle_and_pruning(self):
        recent = {"Remotive": (NOW - timedelta(hours=2)).isoformat()}
        src = [{"name": "Remotive", "kind": "remotive", "every_hours": 5}]
        posts, _, fetched = career.fetch_jobs(src, recent, NOW, get=fake_jobs)
        self.assertEqual((posts, fetched), ([], []))
        old = {"posts": {"x": {"d": (NOW - timedelta(days=100)).date().isoformat(), "s": []}}}
        self.assertEqual(career.update_history(old, [], career.SkillTagger([], []), [], NOW)["posts"], {})

    def test_failed_board_is_reported(self):
        posts, errors, _ = career.fetch_jobs([{"name": "Gone", "kind": "rss", "url": "https://x.test"}],
                                             {}, NOW, get=fake_jobs)
        self.assertEqual(posts, [])
        self.assertEqual(len(errors), 1)

    def test_page(self):
        posts, _, fetched = career.fetch_jobs(JOB_SOURCES, {}, NOW, get=fake_jobs)
        h = career.update_history({}, posts, career.SkillTagger(SKILLS, ["llm*"]), fetched, NOW)
        a = career.analyse(h, SKILLS, NOW, min_posts=2)
        item = fetch.Item("New LLM <script>", "https://x.test/1", "S", NOW.isoformat(), "About LLMs")
        news = career.news_counts(SKILLS, [item])
        self.assertEqual(news["LLMs"], 1)
        srcs = [{"name": "Remotive <b>", "home": "https://remotive.com"}, {"name": "Bad", "home": "javascript:x"}]
        page = build.render_career("T", a, SKILLS, news, srcs, career.takeaway(a), NOW, ["x"], "India")
        self.assertIn('href="index.html#q=LLM"', page)
        self.assertIn("Remotive &lt;b&gt;", page)
        self.assertNotIn("javascript:", page)
        self.assertIn("mention India", page)
        self.assertIn("be read this time", page)
        self.assertIn('aria-current="page"', page)
        self.assertIn('data-sort="up"', page)

    def test_company_feeds(self):
        ts = NOW - timedelta(days=3)
        greenhouse = json.dumps({"jobs": [
            {"id": 11, "title": "ML Engineer", "first_published": ts.isoformat(),
             "location": {"name": "Remote - US"},
             "content": "&lt;p&gt;Build &lt;b&gt;LLM&lt;/b&gt; tools in Python&lt;/p&gt;"},
            {"id": 12, "title": "No date"}]}).encode()
        lever = json.dumps([
            {"id": "a1", "text": "Data Engineer", "createdAt": int(ts.timestamp() * 1000),
             "categories": {"location": "Bengaluru"}, "workplaceType": "onsite",
             "descriptionPlain": "SQL and Spark", "lists": [{"text": "You", "content": "<li>Python</li>"}]},
            "not a job"]).encode()

        def get(url):
            if "greenhouse.io/v1/boards/acme/" in url:
                return greenhouse
            if "lever.co/v0/postings/beta" in url:
                return lever
            raise OSError("404")

        src = [{"name": "Companies", "kind": "companies", "companies": [
            {"name": "Acme", "greenhouse": "acme"}, {"name": "Beta", "lever": "beta"},
            {"name": "Gone", "greenhouse": "gone"}]}]
        posts, errors, fetched = career.fetch_jobs(src, {}, NOW, get=get)
        self.assertEqual(sorted(p.key for p in posts), ["gh:acme:11", "lv:beta:a1"])
        by_key = {p.key: p for p in posts}
        self.assertTrue(by_key["gh:acme:11"].remote)
        self.assertIn("LLM tools in Python", by_key["gh:acme:11"].text)  # escaped HTML is unescaped
        self.assertFalse(by_key["lv:beta:a1"].remote)
        self.assertIn("Python", by_key["lv:beta:a1"].text)
        self.assertEqual(fetched, ["Companies"])  # one company failing doesn't drop the others
        self.assertEqual(len(errors), 1)
        self.assertIn("Gone", errors[0])
        # If every company fails, the whole source counts as failed.
        _, errors, fetched = career.fetch_jobs([{"name": "C", "kind": "companies",
                                                  "companies": [{"name": "Gone", "lever": "gone"}]}],
                                                {}, NOW, get=get)
        self.assertEqual((len(errors), fetched), (1, []))
        h = career.update_history({}, posts, career.SkillTagger(SKILLS, ["llm*"]), ["Companies"], NOW)
        a = career.analyse(h, SKILLS, NOW, min_posts=2)
        page = build.render_career("T", a, SKILLS, {}, src, career.takeaway(a), NOW, [], "")
        self.assertIn('href="https://job-boards.greenhouse.io/acme"', page)
        self.assertIn('href="https://jobs.lever.co/beta"', page)

    def test_ashby_feed(self):
        ts = (NOW - timedelta(days=2)).isoformat()
        ashby = json.dumps({"apiVersion": "1", "jobs": [
            {"id": "x1", "title": "Applied AI Engineer", "location": "Bengaluru",
             "secondaryLocations": [{"location": "Remote - India"}], "publishedAt": ts, "isListed": True,
             "isRemote": False, "workplaceType": "OnSite", "team": "AI", "descriptionPlain": "RAG with Python. 4+ years of experience.",
             "jobUrl": "https://jobs.ashbyhq.com/gamma/x1",
             "compensation": {"scrapeableCompensationSalarySummary": "$150K - $200K"}},
            {"id": "x2", "title": "Hidden", "publishedAt": ts, "isListed": False},
            {"id": "x3", "title": "Bad link", "location": "Remote", "publishedAt": ts, "isRemote": True,
             "workplaceType": "Remote", "jobUrl": "javascript:alert(1)"}]}).encode()
        posts = career.parse_ashby(ashby, "Companies", "gamma", "Gamma")
        self.assertEqual([p.key for p in posts], ["ab:gamma:x1", "ab:gamma:x3"])
        job = posts[0].job
        self.assertEqual((job["company"], job["location"], job["team"], job["pay"], job["years"]),
                         ("Gamma", "Bengaluru; Remote - India", "AI", "$150K - $200K", 4))
        self.assertTrue(posts[1].remote)
        self.assertEqual(posts[1].job["url"], "")
        self.assertEqual(career.company_page({"ashby": "gamma"}), "https://jobs.ashbyhq.com/gamma")
        page = build.render_jobs("T", [{"name": "Gamma", "ashby": "gamma"}], 2)
        self.assertIn('id="colist"', page)
        self.assertIn("fetch('jobs.json?v=", page)  # a new list isn't hidden behind the browser's cache
        self.assertIn('href="https://jobs.ashbyhq.com/gamma"', page)

    def test_cities_and_pay_numbers(self):
        self.assertEqual(career.job_cities("San Francisco, CA | New York City, NY"), ["San Francisco", "New York"])
        self.assertEqual(career.job_cities("US-CA-Menlo Park"), ["Menlo Park"])
        self.assertEqual(career.job_cities("Bangalore, IND; Mohali, IND"), ["Bengaluru", "Mohali"])
        self.assertEqual(career.job_cities("Hybrid in Santa Clara or Mountain View, CA"), ["Santa Clara", "Mountain View"])
        self.assertEqual(career.job_cities("Remote - US"), [])
        self.assertEqual(career.job_cities("N/A"), [])
        self.assertEqual(career.pay_numbers("$165K - $200K"), ["USD", 165000, 200000])
        self.assertEqual(career.pay_numbers("₹880,000 – ₹1,020,000"), ["INR", 880000, 1020000])
        self.assertEqual(career.pay_numbers("€61.600 – €97.500"), ["EUR", 61600, 97500])
        self.assertEqual(career.pay_numbers("$32.45 per hour")[0:2], ["USD", round(32.45 * 2080)])
        self.assertIsNone(career.pay_numbers("SGD 221K - SGD 245K"))
        self.assertIsNone(career.pay_numbers(None))
        self.assertEqual(career.extract_pay("CTC 12 - 18 LPA for this role"), "₹12 – ₹18 lakh a year")
        self.assertEqual(career.pay_numbers("₹12 – ₹18 lakh a year"), ["INR", 1200000, 1800000])

    def test_company_rss(self):
        ts = "Mon, 14 Dec 2026 10:00:00 GMT"

        def feed(*items):
            body = "".join(f"<item><title>{t}</title><link>https://jobs.test/{i}</link>"
                           f"<description>**About** 3+ years of experience with Python</description><pubDate>{ts}</pubDate></item>"
                           for i, t in items)
            return f"<rss><channel>{body}</channel></rss>".encode()

        pages = {("Bangalore, IND", 1): feed(("A1", "Data Engineer"), ("B2", "ML Engineer")),
                 ("Bangalore, IND", 2): feed(("A1", "Data Engineer"), ("B2", "ML Engineer")),  # repeats: stop
                 ("Chennai, IND", 1): feed(("B2", "ML Engineer"), ("C3", "Tester"))}
        asked = []

        def get(url):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            asked.append(url)
            return pages.get((q["location"][0], int(q["page"][0])), b"<rss><channel></channel></rss>")

        c = {"name": "Pear", "id": "pear", "rss": "https://jobs.test/feed", "locations": ["Bangalore, IND", "Chennai, IND"]}
        posts = career.fetch_company_rss(c, "Companies", get)
        self.assertEqual(sorted(p.key for p in posts), ["rs:pear:A1", "rs:pear:B2", "rs:pear:C3"])
        jobs = {p.key: p.job for p in posts}
        self.assertEqual(jobs["rs:pear:B2"]["location"], "Bangalore, India; Chennai, India")
        self.assertEqual(jobs["rs:pear:A1"]["years"], 3)
        self.assertEqual(len(asked), 4)
        with self.assertRaises(ValueError):
            career.fetch_company_rss({"rss": "http://jobs.test/feed"}, "Companies", get)
        self.assertEqual(career.company_page({"rss": "x", "page": "https://jobs.test/"}), "https://jobs.test/")
        page = build.render_jobs("T", [{"name": "Pear", "rss": "x", "page": "https://jobs.test/"}], 2)
        for needle in ('id="citylist"', 'value="INR:1000000"', 'value="USD:150000"'):
            self.assertIn(needle, page)

    def test_job_cards(self):
        ts = NOW - timedelta(days=2)
        gh = json.dumps({"jobs": [{"id": 7, "title": "AI Engineer", "first_published": ts.isoformat(),
            "absolute_url": "https://acme.test/jobs/7", "location": {"name": "Bengaluru, India"},
            "departments": [{"name": "Research"}],
            "content": "&lt;p&gt;5+ years of experience with LLMs. Pay: $150,000 - $200,000 USD&lt;/p&gt;"}]}).encode()
        lv = json.dumps([{"id": "z", "text": "Data Analyst", "createdAt": int(ts.timestamp() * 1000),
            "hostedUrl": "javascript:alert(1)", "categories": {"location": "Remote", "team": "Data"},
            "workplaceType": "remote", "descriptionPlain": "SQL. 2 years of professional experience.",
            "salaryRange": {"min": 1800000, "max": 2400000, "currency": "INR", "interval": "per-year-salary"}}]).encode()
        posts = career.parse_greenhouse(gh, "C", "acme", "Acme") + career.parse_lever(lv, "C", "beta", "Beta")
        cards = career.job_cards(posts, career.SkillTagger(SKILLS, ["llm*"]))
        a, b = (next(c for c in cards if c["company"] == n) for n in ("Acme", "Beta"))
        self.assertEqual((a["company"], a["title"], a["team"], a["url"]),
                         ("Acme", "AI Engineer", "Research", "https://acme.test/jobs/7"))
        self.assertEqual((a["pay"], a["years"]), ("$150,000 – $200,000", 5))
        self.assertIn("LLMs", a["skills"])
        self.assertNotIn("text", a)  # the post itself is never kept
        self.assertEqual(b["url"], "")  # only https links
        self.assertEqual((b["pay"], b["years"], b["remote"]), ("₹1,800,000 – ₹2,400,000", 2, True))
        self.assertEqual(career.skill_job_counts(cards)["LLMs"], 1)
        old = [{"company": "Gone Co", "posted": "2026-01-01"}, {"company": "Acme", "posted": "2026-01-01"}]
        merged = career.merge_jobs(cards, old, {"Gone Co"})
        self.assertEqual(len(merged), 3)  # a company that couldn't be read keeps its last jobs
        page = build.render_jobs("T", [{"name": "Acme", "greenhouse": "acme"}], len(cards), NOW, ["x"])
        self.assertIn('href="https://job-boards.greenhouse.io/acme"', page)
        self.assertIn("2 open jobs from 1 company", page)
        self.assertIn('aria-current="page"', page)
        self.assertIn("be read this time", page)

    def test_pay_and_years(self):
        self.assertEqual(career.extract_pay("range is $180,000—$250,000 USD"), "$180,000 – $250,000")
        self.assertEqual(career.extract_pay("₹18,00,000 - ₹30,00,000"), "₹18,00,000 – ₹30,00,000")
        self.assertIsNone(career.extract_pay("earn $5 - $10 in credits"))
        self.assertEqual(career.extract_years("3-5 years experience"), 3)
        self.assertIsNone(career.extract_years("we are 12 years old"))

    def test_local_time(self):
        t = datetime(2026, 12, 18, 9, 20, tzinfo=timezone.utc)
        self.assertEqual(build.when_text(t), "18 Dec 2026, 09:20 UTC (2:50 PM IST)")
        build.set_local_time("", "")
        try:
            self.assertEqual(build.when_text(t), "18 Dec 2026, 09:20 UTC")
        finally:
            build.set_local_time("Asia/Kolkata", "IST")

    def test_company_cap(self):
        day = lambda n: (NOW - timedelta(days=n)).date().isoformat()
        posts = {f"gh:big:{i}": {"d": day(i % 20), "src": "C", "s": ["Python"]} for i in range(10)}
        posts.update({"lv:small:1": {"d": day(1), "src": "C", "s": []}, "hn:1": {"d": day(1), "src": "HN", "s": []}})
        h = {"posts": posts}
        self.assertEqual(career.analyse(h, SKILLS, NOW, min_posts=2)["posts"], 12)
        a = career.analyse(h, SKILLS, NOW, min_posts=2, max_per_company=3)
        self.assertEqual(a["posts"], 5)  # big's newest 3, small's 1, and the HN post

    def test_menu_link_only_when_enabled(self):
        it = fetch.Item("A", "https://x.test/2", "S", NOW.isoformat())
        self.assertNotIn("career.html", build.render_page("T", [it], {}, {}, None, "none", NOW))
        self.assertIn("career.html", build.render_page("T", [it], {}, {}, None, "none", NOW, career=True))


if __name__ == "__main__":
    unittest.main()
