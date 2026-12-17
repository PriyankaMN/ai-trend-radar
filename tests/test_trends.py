"""Run with: python -m unittest discover -s tests -v   (no network, no API key needed)"""
import email.utils
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from trends import build, cli, explain, fetch, rank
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


if __name__ == "__main__":
    unittest.main()


class InteractiveTests(unittest.TestCase):
    def test_page_has_interactive_controls(self):
        it = fetch.Item("Chip news", "https://x.test/9", "S", NOW.isoformat(), "Summary.", topics=["hardware"])
        exp = {"plain": "P", "opportunities": ["O"], "how_to_use": ["U"]}
        page = build.render_page("T", [it], {it.id: exp}, {"hardware": "Chips"}, None, "none", NOW)
        for needle in ('id="item-' + it.id + '"', 'class="act save"', 'class="act mark"', 'class="act share"',
                       'id="sort"', 'id="hideread"', 'data-topic="saved"', "<details>",
                       '<span class="n">1</span>'):
            self.assertIn(needle, page)

