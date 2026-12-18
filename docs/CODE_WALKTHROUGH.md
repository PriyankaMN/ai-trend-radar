# How the code works

A guided tour of AI Trend Radar for someone reading the code for the first time.
You don't need to know the whole project to follow it: we follow **one news story** from a
website all the way to a card on the page.

The whole app is about 1,000 lines of plain Python (no packages to install), in 7 files:

```
feeds.toml            what to read and how to sort it (no code, just settings)
trends/config.py      reads feeds.toml and .env into one Settings object
trends/fetch.py       downloads the news and turns it into Item objects
trends/rank.py        tags each Item with topics, drops junk, ranks the rest
trends/explain.py     asks an AI model to explain each Item (the only AI part)
trends/build.py       writes the web page (HTML, CSS and a little JavaScript)
trends/cli.py         the commands you type: run, build, serve
```

Think of it as a small kitchen: `fetch` buys the groceries, `rank` sorts and throws out what's
off, `explain` cooks, `build` plates the dish, and `cli` is the waiter who takes your order.

---

## Step 0: You type a command (`cli.py`)

```bash
python -m trends run
```

`python -m trends` runs `trends/__main__.py`, which calls `main()` in `cli.py`. `main()` uses
**argparse** (Python's built-in tool for reading command-line options) to see which command you
typed and calls the matching function:

| Command | What it does |
|---|---|
| `run` | fetch → rank → explain → build. The full pipeline. |
| `build` | skips fetching and rebuilds the page from the stories saved last time. |
| `serve` | starts a tiny web server so you can open the page at `localhost:8000`. |

`cmd_run()` is the whole app in eight lines, so it's the best place to start reading:

```python
s = load_settings(provider=args.provider)        # 1. read settings
raw, errors = fetch.fetch_all(s.sources, s.days)  # 2. download every source
tagger = rank.Tagger(s.topics, s.ai_filter, s.region)
items = rank.rank(raw, tagger, ...)               # 3. tag, filter, rank
...
exps = explain.explain_all(s, items, cache, labels)  # 4. AI explanations
page = build.render_page(...)                     # 5. make the HTML
build.write_site(...)                             # 6. save it to site/
```

---

## Step 1: Settings (`config.py` + `feeds.toml`)

Two kinds of settings, kept apart on purpose:

- **`feeds.toml`** holds things that are safe to share: the list of sources, the topics and their
  keywords, how many days to keep. TOML is a simple settings format; Python 3.11+ reads it with
  the built-in `tomllib`.
- **`.env` / environment variables** hold things that are private or differ per computer: which
  AI provider to use and its **API key** (a password that lets a program use a paid service).

`load_dotenv()` is a 20-line reader for `.env` files, so we don't need an extra package. Real
environment variables win over `.env`, which is how GitHub Actions passes in your secret key.

`load_settings()` combines both into one **dataclass** called `Settings`. A dataclass is a class
that mostly just holds values, like a labelled box. Every other file receives this one box
instead of reading files itself.

> **Why it matters:** the key never appears in the code or in git. `.gitignore` lists `.env`, and
> on GitHub the key lives in *Secrets*.

---

## Step 2: Fetching the news (`fetch.py`)

### The `Item`

Every story, from any source, becomes the same shape:

```python
@dataclass
class Item:
    title: str
    link: str
    source: str
    published: str      # date as text, always in UTC
    summary: str = ""
    points: int = 0     # Hacker News votes
    topics: list[str]   # filled in later by rank.py
    ...
```

Making everything look the same early means the rest of the code never has to care whether a
story came from an RSS feed or from Hacker News.

`Item.id` is a short fingerprint of the link (a SHA-1 hash, cut to 16 characters). The same story
always gets the same id, which is how the app remembers what it has already explained.

### Reading the feeds

- `source_url()` works out which web address to download for each source.
- `http_get()` downloads it with Python's built-in `urllib`, with a timeout so a slow site can't
  hang the app.
- `parse_feed()` reads **RSS** and **Atom** (two XML formats for "here are my latest posts")
  using `xml.etree`. It walks the XML, finds each `<item>` or `<entry>`, and pulls out the title,
  link, date and summary.
- `parse_hn()` reads Hacker News, which answers in **JSON** instead of XML, and skips stories
  with too few votes.

### Cleaning up

- `clean_text()` strips HTML tags, decodes things like `&amp;`, squeezes spaces, and cuts long
  summaries at a word boundary.
- `parse_date()` copes with the two common date styles (`Tue, 15 Dec 2026 18:00:00 GMT` and
  `2026-12-15T18:00:00Z`) and turns both into UTC.
- `safe_link()` only keeps links that start with `http://` or `https://`. A feed that slips in
  `javascript:...` gets that story dropped. This is a small security habit: never trust outside
  data.

### Fetching in parallel, failing safely

```python
with ThreadPoolExecutor(max_workers=8) as pool:
    ...
```

`fetch_all()` downloads up to 8 sources at the same time instead of one after another, so a run
takes seconds, not minutes. Each download is wrapped in `try/except`: if one site is down, it's
added to an `errors` list and the rest carry on. One broken feed can never stop the whole app.

---

## Step 3: Sorting and ranking (`rank.py`)

### Keyword rules

`compile_keywords()` turns the keyword lists from `feeds.toml` into one **regular expression**
(a pattern for searching text). Two kinds of keyword:

- `"chip*"` (with a star) matches any word that *starts* with chip: chip, chips, chiplet.
- `"law"` (no star) matches only the whole word, so it doesn't fire on "lawn".

`\b` in the pattern means "word boundary", which is what stops `arm` matching inside `army`.

### The `Tagger`

`Tagger.tag(item)` checks the title and summary against each topic's pattern and writes the
matching topic names into `item.topics`. A story can have several topics. `Tagger.is_ai(item)`
decides whether a story from a general tech site is about AI at all.

### `rank()`: the filter and the score

For each story, in order:

1. **Too old or from the future?** Drop it.
2. **Seen it already?** Drop duplicates by link, and by the first 10 words of the title (the same
   news often appears on two sites with slightly different titles).
3. **An ad or not about AI?** Drop titles starting with "Sponsored" and the like, and
   off-topic stories from general feeds.
4. **Tag it**, and give it the topic `general` if nothing matched.
5. **Score it:**

```python
score = topic_score + recency + popularity + region_boost
```

| Part | Range | Idea |
|---|---|---|
| `topic_score` | 0 to 2 | sum of the matched topics' weights from `feeds.toml` |
| `recency` | 0 to 1 | 1 if published just now, 0 at the edge of the 7-day window |
| `popularity` | 0 to 1 | based on Hacker News votes, on a log scale so 1,000 votes isn't 10× better than 100 |
| `region_boost` | 0 or more | only if you turned on `[region]` and the story mentions that place |

Finally it sorts by score and applies `per_source_cap`, so one very busy site can't fill the
whole page.

> No AI is used in this step. It's plain rules you can read and change in `feeds.toml`.

---

## Step 4: Explaining (`explain.py`), the only AI part

### The prompt

`SYSTEM_PROMPT` is the standing instruction to the model. The important lines:

- *"You only know the headline and short summary you are given. Do not invent facts..."* This
  stops the model filling gaps with confident guesses (often called **hallucinating**).
- *"Answer with JSON only... in exactly this shape"* followed by the shape. **JSON** is a format
  a program can read reliably, like asking someone to fill in a form instead of writing a letter.

`{profile}` is filled in with who the reader is (set with `PROFILE`), so the tips fit the
audience.

### Talking to different providers

`call_llm()` sends the prompt to whichever provider you chose. All three speak HTTP + JSON, just
with slightly different shapes:

| Provider | Address | Notes |
|---|---|---|
| `ollama` | `localhost:11434/api/chat` | runs on your own computer, no key |
| `anthropic` | `api.anthropic.com/v1/messages` | Claude, key in `x-api-key` header |
| `openai` | `<base url>/chat/completions` | OpenAI's format, which Google Gemini also accepts |

`temperature: 0.2` makes the answers steady and factual rather than creative.

### Never trust the reply blindly

Models sometimes wrap JSON in ``` fences or add a sentence before it. So:

- `parse_json_reply()` strips fences and cuts from the first `{` to the last `}`.
- `normalise()` forces the result into the exact shape the page expects: text is cut to a sane
  length, lists hold at most 3 items, and `level` must be one of three allowed words.

### Cache, budget and fallback

`explain_all()` is where cost is controlled:

1. **Cache:** if this story's `id` was explained before, reuse that answer. Each story costs one
   AI call, once, ever. The cache is `data/explanations.json` (on GitHub it's kept between runs
   with `actions/cache`).
2. **Budget:** at most `MAX_EXPLAIN` (default 20) new calls per run.
3. **Fallback:** if there's no AI, the budget is used up, or the call fails, `fallback()` builds a
   card from the source's own first two sentences plus a ready-made tip for each topic
   (`TOPIC_TIPS`). The page never breaks because of the AI.

`digest()` makes one extra call per run for the "This week in one line" box, and it's cached
too, keyed by the list of top stories.

---

## Step 5: The web page (`build.py`)

`render_card()` turns one story and its explanation into an HTML `<article>`.
`render_page()` wraps all the cards with the header, topic buttons, search box and footer.

### Safety first: `escape()`

Every piece of outside text (titles, summaries, even the AI's answer) goes through
`html.escape()`, which turns `<` into `&lt;` and so on. If a feed sent a title like
`<script>steal()</script>`, it would show up as harmless text instead of running. This is the
standard defence against **cross-site scripting (XSS)**, an attack where someone sneaks code into
a page.

### The interactive part (JavaScript)

The `JS` string is a small script that runs in the reader's browser. Nothing goes back to a
server, because there isn't one: GitHub Pages only serves files.

| Feature | How it works |
|---|---|
| Topic buttons and search | hides cards whose `data-topics` or text don't match |
| Save for later / Mark as read | stores story ids in **localStorage**, a small box of data each browser keeps per website |
| Progress bar, Hide read | counts the read ids and hides those cards |
| Sort by newest | re-orders cards by their `data-pub` date |
| Share | uses the phone's share sheet if there is one, otherwise copies a link like `…#item-<id>` |
| Shareable filters | writes the current topic, search and sort into the address bar (`#topic=tools`) |
| Out-of-date warning | if the page was built over 24 hours ago, shows a yellow notice |

`write_site()` saves `site/index.html`, plus `site/trends.json` (the same data for other
programs to use) and an empty `.nojekyll` file that tells GitHub Pages to serve the files as they
are.

---

## Step 5b: The career radar (`career.py`)

After the news page is written, `cli.py` calls `_career()`. It is wrapped in `try/except`, so a
problem with job boards can never break the news page.

1. **Fetch** (`fetch_jobs`). Each job board has its own small parser, because each answers in a
   different shape: Hacker News gives a thread whose top-level comments are job posts, Remotive and
   Himalayas give JSON with a `jobs` list, Remote OK gives a list whose first entry is a legal
   notice, and We Work Remotely is plain RSS. Company careers pages are one source of kind
   `companies` (`fetch_companies`): each company is asked through Greenhouse's, Lever's or Ashby's open job
   feed, or its own RSS feed (Pearson), and one company failing doesn't stop the others. Greenhouse sends descriptions as escaped
   HTML (`&lt;p&gt;`), so `parse_greenhouse` unescapes it before the tags come off. Each parser
   turns a post into a `Post` (key, source,
   date, text). `every_hours` in `feeds.toml` stops the app asking a board more often than it
   allows; the time of the last ask is saved in `data/career.json`.
2. **Reduce** (`SkillTagger.record`). Each post becomes a tiny record: its date, its source, the
   names of the skills it mentions, and whether it mentions AI, remote work or your region. The
   text itself is thrown away. Skills use the same keyword rules as topics (`compile_keywords`).
3. **Remember** (`update_history`). Records are stored by post key, so a post seen again on the next
   run isn't counted twice. Anything older than 70 days is dropped.
4. **Compare** (`analyse`). Two windows: the last 30 days and the 30 days before. For each skill:
   *what share of posts mention it* in each window, and the change in percentage points. If the
   earlier window has fewer than `min_posts` posts, no change is shown, because a rise based on
   ten posts means nothing. Company posts are capped: in each window only each company's newest
   `max_per_company` posts count (`_window`), so a company with 700 openings can't outvote everyone. A source first read during these two months
   isn't compared yet (`since` in `data/career.json`): a careers page read for the first time today
   only shows its older jobs that are still open, which aren't a fair picture of last month.
5. **Say it plainly** (`takeaway`). Simple rules turn the numbers into sentences: the top three, the
   fastest riser and the biggest faller.
6. **Draw** (`build.render_career`). Same CSS as the news page. Each skill is a `<details>` row with a
   bar, its share and an arrow; opening it shows what it is and how to start, and links to
   `index.html#q=...` so the news page opens already searched for that skill.

Why shares and not counts? Job boards post different amounts each week. "40% of posts" can be
compared month to month; "400 posts" can't.

---


### The Jobs page

Company posts also carry a small `job` card (`_job` in `career.py`): title, company, location, team,
the apply link (kept only if it starts with `https://`), pay and years. `extract_pay` looks for the
first range with a currency, like `$180,000—$250,000` or `₹18,00,000 - ₹30,00,000`, and skips tiny
numbers such as "$5 - $10 credits". Lever sometimes gives pay as a field (`salaryRange`), and Ashby as a
summary like `$207K - $285K` (`_ashby_pay`); both win over the text.
`extract_years` finds "5+ years" only when words like "experience" follow, so "12 years old" doesn't
count. `job_cards` adds the skills and sorts newest first; `merge_jobs` keeps the last known jobs of a
company whose page couldn't be read. `cli.py` writes `site/jobs.json` and `build.render_jobs` writes a
light `jobs.html` whose script loads that file and does the filtering, searching and saving in the
browser (`JOBS_JS`). Filters live in the address (`#skill=Python&where=india&co=Stripe|OpenAI`), so a filtered list can
be shared. The **companies** box lists every company with its number of open jobs; tick one or more to see only
their jobs. The **cities** box works the same way: `job_cities` turns each location into city names
(`"San Francisco, CA | New York City, NY"` becomes San Francisco and New York, Bangalore becomes Bengaluru,
and words like Remote, a country or "N/A" are dropped). For the **pay** filter, `pay_numbers` turns the pay
text into a currency and a yearly low and high (`["INR", 1200000, 1800000]`): hourly pay is counted over
2,080 hours, monthly pay over 12 months, and "12 - 18 LPA" becomes ₹12 to ₹18 lakh. A job passes "$150K or more"
when its currency is US dollars and its top figure reaches $150,000. Pay in other currencies, like SGD, still
shows on the card and passes "Shows pay". Each career radar skill links to `jobs.html#skill=...`.

Pearson is read from its own RSS feed (`fetch_company_rss`). Its items have a title, a link, a date and
a description but no place, so the feed is asked once per city in `locations` (`?location=Bangalore, IND`),
page by page, until a page is empty or repeats; a job listed in two cities gets both.

## Step 6: Running on a schedule (`.github/workflows/update.yml`)

**GitHub Actions** reads this file and runs it on GitHub's computers:

- `schedule: cron: "17 */6 * * *"` means "at 17 minutes past every 6th hour" (UTC). The 17 avoids
  the busy top of the hour.
- `workflow_dispatch` adds the **Run workflow** button so you can run it by hand.
- `if: !github.event.repository.private` skips the job while the repo is private, because free
  Pages needs a public repo.
- The steps: check out the code → set up Python → restore the explanation cache → **run the
  tests** → `python -m trends run` with your settings and secret key → upload `site/` → deploy
  to Pages.

Running the tests first means a broken change never replaces a working site.

---

## The tests (`tests/test_trends.py`)

The tests use small fake feeds written inside the test file and `unittest.mock` to replace
`http_get`, so they never touch the internet and never need a key. They check, among other
things, that:

- RSS, Atom and Hacker News are read correctly, and `javascript:` links are dropped,
- one broken source doesn't stop the run,
- old stories, off-topic stories, ads and duplicates are removed,
- topics are tagged correctly (including the seven general topics),
- the AI reply parser copes with code fences, and a failed AI call falls back cleanly,
- outside text is escaped in the HTML,
- the page has the interactive controls,
- each job board's answer is read correctly, the post text is never saved, rises and falls are
  worked out right, a board isn't asked too often, and old records are dropped.

Run them with:

```bash
python -m unittest discover -s tests -v
```

---

## Try it yourself

Small changes that teach you the most:

1. **Add a source.** Copy a `[[sources]]` block in `feeds.toml`, point it at a feed you read,
   run `python -m trends run --provider none`, and look for it in the log.
2. **Add a topic.** Add `[topics.climate]` with a label, weight and a few keywords. A new filter
   button appears by itself.
3. **Change the prompt.** In `explain.py`, ask for a fourth field, say `"one_question"`, then add
   it to `normalise()` and `render_card()`. You've now changed all three layers: AI, data, page.
4. **Break something on purpose.** Point a source at a wrong address and watch the run carry on
   and report it.
5. **Track a skill you care about.** Add a `[[career.skills]]` block (say, "Prompt engineering")
   and see where it lands on the career radar after the next run.
