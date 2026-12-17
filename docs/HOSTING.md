# Hosting AI Trend Radar, step by step

There are two ways to run it. Pick one, or use both.

| | **A. Public website (recommended)** | **B. Your own computer** |
|---|---|---|
| Who can see it | Anyone with the link | Only you |
| Updates | By itself, every 6 hours | When you run it (or on a schedule while your computer is on) |
| AI model | Gemini, Claude, or none | Ollama (free, local) or any of the others |
| Hosting cost | Free | Free |

Prices below were checked in December 2026. They change, so look at the linked pages before you rely on them.

---

## A. Public website on GitHub Pages

### What it costs

| Part | Cost | Source |
|---|---|---|
| GitHub repo | Free | |
| GitHub Pages (hosting) | Free for **public** repos on GitHub Free. Private repos need a paid plan (GitHub Pro or higher). | [GitHub Docs: creating a Pages site](https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site) |
| GitHub Actions (the 6-hourly update) | Free in public repos on standard runners | [GitHub Docs: Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) |
| AI explanations, option 1: none | $0 | |
| AI explanations, option 2: Google Gemini free tier | $0 within the free limits. Google may use free-tier inputs to improve its products, which is fine here because the inputs are public news headlines. | [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing) |
| AI explanations, option 3: Claude Haiku 5.5 | $0.10 per million input tokens, $0.50 per million output tokens. At most 80 new items a day here is roughly $0.02 a day, so well under $1 a month. | [Claude Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/overview) |
| Custom domain (optional) | A yearly fee from any domain registrar | |

**Total: $0 a month** with no AI or Gemini's free tier, **under $1 a month** with Claude Haiku.

### Steps

1. **Make the repo public.** On GitHub open the repo → **Settings** → **General** → scroll to
   **Danger Zone** → **Change visibility** → **Public**. Nothing secret is in the code: keys live in
   `.env` (ignored by git) or in GitHub Secrets.
2. **Turn on Pages.** **Settings** → **Pages** → under *Build and deployment*, set **Source** to
   **GitHub Actions**.
3. **(Optional) Add an AI model.** **Settings** → **Secrets and variables** → **Actions**.

   For **Google Gemini** (free tier):
   - Get a key at [Google AI Studio](https://aistudio.google.com/apikey).
   - **Secrets** tab → *New repository secret*: `OPENAI_API_KEY` = your Gemini key.
   - **Variables** tab → add:
     - `LLM_PROVIDER` = `openai`
     - `OPENAI_BASE_URL` = `https://generativelanguage.googleapis.com/v1beta/openai`
     - `LLM_MODEL` = `gemini-3.1-flash-lite`

   For **Claude**:
   - Get a key at the [Claude Console](https://platform.claude.com/) and add a little credit.
   - **Secrets** tab: `ANTHROPIC_API_KEY` = your key.
   - **Variables** tab: `LLM_PROVIDER` = `anthropic` (model defaults to `claude-haiku-5-5`).

   Skip this step to run with no AI model (`none`).

   Optional variable `PROFILE` changes who the tips are written for.
4. **Run it once.** **Actions** tab → **Update AI trends** → **Run workflow**. It takes 2 to 4 minutes.
5. **Open your site** at `https://<your-username>.github.io/ai-trend-radar/`
   (the exact link is shown under **Settings** → **Pages** and in the finished workflow run).

From then on it updates itself every 6 hours. The page shows when it last updated, and warns
visitors if it hasn't updated in over a day.

**One thing to know:** GitHub pauses scheduled workflows in a public repo after 60 days with no
activity (no commits or other changes). GitHub emails you when it does. To restart it, open the
**Actions** tab → **Update AI trends** → **Enable workflow**, then **Run workflow** once. The page
also shows a warning to visitors when it hasn't updated in over a day, so you'll notice.

### If something goes wrong

- **The site stopped updating after a quiet couple of months:** GitHub paused the schedule after
  60 days without activity. See "One thing to know" above.
- **The workflow is skipped:** the repo is still private. See step 1.
- **"Pages not enabled" error:** see step 2.
- **A source shows as failed in the log:** that site changed or blocked its feed. The rest still
  works. Fix or remove it in `feeds.toml`.
- **Explanations look like plain summaries:** the AI call failed. Check the key and variables, then
  look at the run log for the error.

---

## B. On your own computer with Ollama (free)

1. Install Python 3.11+ and [Ollama](https://ollama.com), then run `ollama pull llama3.1:8b`.
2. `git clone` the repo, `cp .env.example .env`, keep `LLM_PROVIDER=ollama`.
3. `python -m trends run` then `python -m trends serve`, and open <http://localhost:8000>.

**Getting fresh news:** each run fetches the latest items from the internet. Ollama only writes the
explanations. Run it whenever you want an update, or schedule it:

- **Windows:** Task Scheduler → *Create Basic Task* → Daily, repeat every 6 hours → Action:
  *Start a program* `python`, arguments `-m trends run`, *Start in* = the repo folder.
- **Mac/Linux:** `crontab -e` and add
  `17 */6 * * * cd /path/to/ai-trend-radar && python3 -m trends run`

It only runs while your computer is on. GitHub's servers can't reach the Ollama on your
computer, which is why the public website uses Gemini, Claude or no AI.
