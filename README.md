# AI Trend Radar

**The latest AI trends in plain words: what happened, what it opens up, and what you can do with it.**

AI news moves fast and most of it is written for specialists. AI Trend Radar reads trusted
public sources every few hours, picks the items that matter, and explains each one in three parts:

- **In plain words:** what happened and why it matters, with jargon explained by a simple comparison.
- **Opportunities:** the jobs, skills, products or services it opens up.
- **How you could use it:** two or three small things you could do this week.

It sorts the news into seven topics anyone can follow: **new models & research**,
**apps & tools**, **business & jobs**, **rules & society**, **safety & security**,
**chips & datacenters**, and **health, science & robots**. The explanations are written for
someone curious about AI, technical or not.

Stories from the last 24 hours get a **New** badge and their own *New today* filter.

The page is interactive: filter by topic (with counts), search (press `/`), sort by top picks
or newest, open a story for its opportunities and how to use it, **save stories for later**,
**mark them as read** (with a progress bar and a *hide read* switch), and **share** a link to
one story. Filters live in the address bar, so a filtered view can be shared too. Saved and read
marks stay in the reader's own browser; nothing is sent anywhere.

### Jobs

A third page, **Jobs**, lists the open jobs from those company careers pages: title, company, team,
location, pay when the post states it, and an estimate of the experience asked for (read from lines
like "5+ years"). Pick one or more companies and one or more cities, filter by skill, India or remote, experience, pay
(any job that states pay, or a yearly minimum in rupees, dollars, euros or pounds) and "new this week", or
search by title, company or city. Star a job to save it; saved jobs stay in your browser only. Each
job links to the company's own page to apply. Only those short fields are kept, never the full post,
and the list is replaced on every update so filled jobs drop off. Job boards such as Himalayas and
Remotive aren't listed here because their terms limit showing their posts elsewhere.

Times on every page are shown in UTC and in one local time zone (IST by default; change
`local_timezone` and `local_timezone_label` under `[settings]` in `feeds.toml`).

### Career radar

A second page, **Career radar**, shows which skills job posts ask for most right now and which
are rising or falling compared with the month before. It counts public job posts from Hacker
News's monthly *Who is hiring?* threads, Remotive, Remote OK, Himalayas, We Work Remotely and
Arbeitnow, plus the careers pages of 62 companies (AI labs such as OpenAI and Anthropic, product
companies, and Indian startups such as Sarvam AI, Atlan, CRED, Groww, Meesho and Paytm)
whose jobs pages run on Greenhouse, Lever or Ashby, three hiring tools that offer an open job feed,
and Pearson, whose own jobs site has an RSS feed. Tap a
skill to see what it is, how to start learning it, and this week's news about it.

To add a company, find its jobs page. If the address starts with `job-boards.greenhouse.io/` or
`jobs.lever.co/` or `jobs.ashbyhq.com/`, add its last part to the `companies` list in `feeds.toml`,
for example `{ name = "Acme", greenhouse = "acme" }` or `{ name = "Acme", ashby = "acme" }`. A company whose
own jobs site offers an RSS feed can be added with `rss`, `page` and `locations`, like Pearson in `feeds.toml`.
Pearson's feed doesn't say where a job is, so it's read one city at a time, and only for the cities
listed (seven Indian cities for now). Companies whose careers site runs on Workday or another system with no
open feed (Google, Microsoft, Flipkart and many others) are left out, since their terms often forbid automated reading.

It's a count, not AI: each post is checked for each skill's keywords once. Only the date and the
list of skills found are kept (in `data/career.json`, for about two months); the posts themselves
are never stored or shown. LinkedIn, Indeed and Naukri aren't included because their terms don't
allow apps to read their job posts.

Anyone can open the hosted page. No sign-up, no tracking.

---

## How it works

```
 public feeds & APIs        sort & rank             explain                 publish
┌──────────────────┐    ┌────────────────┐    ┌──────────────────┐    ┌──────────────────┐
│ AI lab blogs     │    │ keep last 7    │    │ an AI model      │    │ static website   │
│ The Verge, Ars,  │ →  │ days, tag by   │ →  │ writes plain     │ →  │ with search and  │
│ Wired, MIT, TC,  │    │ topic, drop    │    │ words, chances,  │    │ topic filters    │
│ Hacker News      │    │ duplicates     │    │ how to use it    │    │ (GitHub Pages)   │
└──────────────────┘    └────────────────┘    └──────────────────┘    └──────────────────┘
```

1. **Gather** (`trends/fetch.py`): reads RSS/Atom feeds and the public Hacker News API (an
   arXiv reader is included too, switched off by default). These are the channels sites publish so that apps
   can follow them. It never scrapes
   pages and never copies whole articles.
2. **Sort** (`trends/rank.py`): drops anything older than 7 days, sponsored posts and duplicates,
   tags each item by topic with keyword rules from `feeds.toml`, and ranks by topic, freshness
   and popularity. One busy source can't fill the page.
3. **Explain** (`trends/explain.py`): sends only the headline and the feed's short summary to an
   AI model and asks for strict JSON. Each item is explained once and cached, so costs stay tiny.
   If the model fails, the page still shows the source summary and topic tips.
4. **Publish** (`trends/build.py`): writes `site/index.html` and `site/trends.json`. Everything
   from outside is escaped, so a strange headline can't break or attack the page.

No packages to install: it uses only the Python standard library (Python 3.11+).

New to the code? **[docs/CODE_WALKTHROUGH.md](docs/CODE_WALKTHROUGH.md)** follows one news story
through every file, step by step.

## Choose who writes the explanations

| `LLM_PROVIDER` | What it is | Cost | Works on the hosted site? |
|---|---|---|---|
| `ollama` | A model on your own computer ([ollama.com](https://ollama.com)) | Free | No, only on your computer |
| `openai` | Any OpenAI-compatible API, such as Google Gemini or OpenAI | Gemini has a free tier | Yes |
| `anthropic` | Claude API (Haiku is the cheapest) | A few cents a month at this volume | Yes |
| `none` | No AI: source summary plus topic tips | Free | Yes |

Details and real prices are in [docs/HOSTING.md](docs/HOSTING.md).

## Run it on your computer (5 minutes)

```bash
git clone https://github.com/PriyankaMN/ai-trend-radar.git
cd ai-trend-radar
cp .env.example .env          # Windows: copy .env.example .env
# edit .env: pick LLM_PROVIDER (ollama is free if you have it)

ollama pull llama3.1:8b       # only if you use Ollama
python -m trends run          # fetch, explain, build
python -m trends serve        # open http://localhost:8000
```

Useful commands:

```bash
python -m trends run --provider none      # try it without any AI model
python -m trends build                    # rebuild the page from saved items, no fetching
python -m unittest discover -s tests -v   # run the tests (no network needed)
```

## Host it for everyone (free)

GitHub Actions rebuilds the site every 6 hours and GitHub Pages serves it. Step-by-step guide,
including costs: **[docs/HOSTING.md](docs/HOSTING.md)**.

## Make it yours

Everything you'd want to change lives in `feeds.toml`:

- add or remove sources (any RSS/Atom feed, an arXiv search, a Hacker News search),
- change topic keywords and weights,
- change how many days and items to keep,
- change the career radar's skills (name, keywords, what it is, how to start) and job sources
  under `[career]`, or set `enabled = false` to turn that page off,
- turn on the optional `[region]` section to rank news about one place higher (for example
  India or Asia) and give it its own tag.

Set `PROFILE` in `.env` (or as a GitHub variable) to change who the tips are written for,
for example `a product manager in fintech` or `a student learning Python`. Left empty, it
writes for a general reader.

## Is it legal to use these sources?

The app uses RSS feeds and public APIs that publishers offer for readers and apps, shows only
the headline, a short explanation and a link back to the original, and never republishes full
articles or images. That is how feed readers have always worked. If you plan to charge for the
app, read each source's terms first. This is not legal advice.

## Project layout

```
feeds.toml                 sources, topics and limits
trends/config.py           settings from feeds.toml and .env
trends/fetch.py            RSS/Atom, arXiv and Hacker News readers
trends/rank.py             topic tagging, de-duplication and ranking
trends/explain.py          LLM providers, prompts, cache and fallback
trends/career.py           job-post readers, skill counting and job cards (career radar, Jobs)
trends/build.py            the two static pages
trends/cli.py              python -m trends run | build | serve
tests/                     tests with sample feeds, no network needed
.github/workflows/         the 6-hourly update and deploy
```

## Contributing

Ideas and pull requests are welcome: new sources, better topic rules, translations.
Open an issue first for bigger changes.

## License

MIT. See [LICENSE](LICENSE).
