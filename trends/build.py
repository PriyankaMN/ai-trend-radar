"""Write the static website: site/index.html and site/trends.json."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from .fetch import Item, safe_link
from .rank import GENERAL, GENERAL_LABEL

CSS = """
:root{--bg:#f7f7f5;--card:#fff;--text:#1d1d1b;--muted:#5f5f5a;--line:#e3e2dd;--accent:#3d5afe;
--sec:#c62828;--hw:#00838f;--dc:#6a1b9a;--mod:#2e7d32;--gen:#616161;--tool:#1565c0;--biz:#ad5a00;
--pol:#6a1b9a;--sci:#00796b}
@media (prefers-color-scheme:dark){:root{--bg:#141414;--card:#1f1f1f;--text:#ececea;--muted:#a3a39e;
--line:#333;--accent:#8c9eff;--sec:#ef9a9a;--hw:#80deea;--dc:#ce93d8;--mod:#a5d6a7;--gen:#bdbdbd;
--tool:#90caf9;--biz:#ffcc80;--pol:#ce93d8;--sci:#80cbc4}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);
font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
header,main,footer{max-width:960px;margin:0 auto;padding:0 18px}
header{padding-top:32px}h1{margin:0 0 4px;font-size:1.9rem}.sub{color:var(--muted);margin:0 0 18px}
.digest{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:18px}
.digest h2{font-size:1.05rem;margin:0 0 8px}.digest ul{margin:6px 0 0;padding-left:20px}
.controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 16px}
.chip{border:1px solid var(--line);background:var(--card);color:var(--text);border-radius:999px;
padding:6px 12px;cursor:pointer;font:inherit;font-size:.9rem}.chip[aria-pressed=true]{border-color:var(--accent);
color:var(--accent);font-weight:600}input[type=search]{flex:1;min-width:180px;padding:8px 12px;border-radius:999px;
border:1px solid var(--line);background:var(--card);color:var(--text);font:inherit}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin-bottom:14px}
.card h3{margin:0 0 6px;font-size:1.1rem;line-height:1.35}.card h3 a{color:inherit;text-decoration:none}
.card h3 a:hover{text-decoration:underline}.meta{color:var(--muted);font-size:.85rem;margin-bottom:10px}
.tag{display:inline-block;font-size:.75rem;font-weight:600;border-radius:6px;padding:1px 7px;margin-right:6px;border:1px solid currentColor;color:var(--gen)}
.new{color:#fff;background:var(--accent);border-color:var(--accent)}
.t-security{color:var(--sec)}.t-hardware{color:var(--hw)}.t-region{color:var(--dc)}
.t-models{color:var(--mod)}.t-tools{color:var(--tool)}.t-business{color:var(--biz)}.t-policy{color:var(--pol)}
.t-science{color:var(--sci)}.t-general{color:var(--gen)}
.block h4{margin:12px 0 4px;font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
.block p{margin:0}.block ul{margin:0;padding-left:20px}
footer{color:var(--muted);font-size:.85rem;padding:24px 18px 40px}footer a{color:var(--accent)}
.empty{color:var(--muted);text-align:center;padding:30px}
.stale{background:#fff3cd;color:#664d03;border-radius:10px;padding:10px 14px;margin:0 0 16px}
"""

JS = """
const chips=[...document.querySelectorAll('.chip')],cards=[...document.querySelectorAll('.card')],
q=document.getElementById('q'),empty=document.getElementById('empty');let topic='all';
function apply(){const s=q.value.trim().toLowerCase();let n=0;for(const c of cards){
const okT=topic==='all'||c.dataset.topics.split(' ').includes(topic);
const okS=!s||c.textContent.toLowerCase().includes(s);const show=okT&&okS;c.hidden=!show;if(show)n++}
empty.hidden=n>0}
chips.forEach(b=>b.addEventListener('click',()=>{topic=b.dataset.topic;
chips.forEach(x=>x.setAttribute('aria-pressed',x===b));apply()}));q.addEventListener('input',apply);
const gen=Date.parse(document.body.dataset.generated);
if(gen&&Date.now()-gen>24*3600*1000){const st=document.getElementById('stale');st.hidden=false;
st.textContent+=' Last update: '+new Date(gen).toLocaleString()+'.'}
"""


def _date(iso: str) -> str:
    return datetime.fromisoformat(iso).strftime("%d %b %Y")


def _list(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{escape(x)}</li>" for x in items) + "</ul>"


def is_new(item: Item, now: datetime, hours: int = 24) -> bool:
    """True when the item was published in the last `hours` hours."""
    return (now - datetime.fromisoformat(item.published)).total_seconds() <= hours * 3600


def render_card(item: Item, exp: dict, labels: dict[str, str], new: bool = False,
                region_label: str = "") -> str:
    tags = '<span class="tag new">New</span>' if new else ""
    tags += "".join(f'<span class="tag t-{escape(t)}">{escape(labels.get(t, t))}</span>' for t in item.topics)
    if item.region and region_label:
        tags += f'<span class="tag t-region">{escape(region_label)}</span>'
    link = safe_link(item.link) or "#"
    blocks = [f'<div class="block"><h4>In plain words</h4><p>{escape(exp.get("plain", ""))}</p></div>']
    if exp.get("opportunities"):
        blocks.append(f'<div class="block"><h4>Opportunities</h4>{_list(exp["opportunities"])}</div>')
    if exp.get("how_to_use"):
        blocks.append(f'<div class="block"><h4>How you could use it</h4>{_list(exp["how_to_use"])}</div>')
    level = f' · {escape(exp["level"])}' if exp.get("level") else ""
    pts = f" · {item.points} points" if item.points else ""
    return (
        f'<article class="card" data-topics="{escape(" ".join(item.topics + (["new"] if new else [])))}">'
        f'<h3><a href="{escape(link)}" target="_blank" rel="noopener noreferrer">{escape(item.title)}</a></h3>'
        f'<div class="meta">{tags}{escape(item.source)} · {_date(item.published)}{pts}{level}</div>'
        + "".join(blocks) + "</article>"
    )


def render_page(title: str, items: list[Item], explanations: dict[str, dict],
                labels: dict[str, str], digest: dict | None, provider: str,
                generated: datetime | None = None, errors: list[str] | None = None,
                region_label: str = "") -> str:
    generated = generated or datetime.now(timezone.utc)
    labels = {**labels, GENERAL: GENERAL_LABEL}
    present = [t for t in labels if any(t in i.topics for i in items)]
    chips = ['<button class="chip" data-topic="all" aria-pressed="true">All</button>']
    if any(is_new(i, generated) for i in items):
        chips.append('<button class="chip" data-topic="new" aria-pressed="false">New today</button>')
    chips += [
        f'<button class="chip" data-topic="{escape(t)}" aria-pressed="false">{escape(labels[t])}</button>'
        for t in present
    ]
    digest_html = ""
    if digest and digest.get("themes"):
        lis = "".join(
            f"<li><strong>{escape(t['name'])}:</strong> {escape(t.get('what', ''))} "
            f"<em>{escape(t.get('why_it_matters', ''))}</em></li>"
            for t in digest["themes"]
        )
        digest_html = (f'<section class="digest"><h2>This week in one line</h2>'
                       f'<p>{escape(digest.get("headline", ""))}</p><ul>{lis}</ul></section>')
    new_ids = {i.id for i in items if is_new(i, generated)}
    cards = "\n".join(render_card(i, explanations.get(i.id, {}), labels, i.id in new_ids, region_label) for i in items)
    by = {"none": "source summaries (no AI model)", "ollama": "a local model (Ollama)",
          "anthropic": "Claude", "openai": "an OpenAI-compatible model"}.get(provider, provider)
    err_note = f" {len(errors)} source(s) could not be read this time." if errors else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<meta name="description" content="The latest AI trends explained in plain words, with the opportunities they open and how to use them.">
<style>{CSS}</style></head>
<body data-generated="{escape(generated.isoformat())}"><header>
<p id="stale" class="stale" hidden>This page has not updated in over a day, so some news may be out of date.</p>
<h1>{escape(title)}</h1>
<p class="sub">The latest AI trends in plain words: what happened, what it opens up, and what you can do with it.
Updated {generated.strftime("%d %b %Y, %H:%M")} UTC · {len(items)} items</p>
{digest_html}
<div class="controls">{"".join(chips)}<input id="q" type="search" placeholder="Search trends" aria-label="Search trends"></div>
</header>
<main>{cards}<p id="empty" class="empty" hidden>Nothing matches. Try another topic or word.</p></main>
<footer>Explanations written by {escape(by)} from each source's headline and summary, so read the
original before acting on it.{escape(err_note)} Data: <a href="trends.json">trends.json</a>.</footer>
<script>{JS}</script></body></html>"""


def write_site(site_dir: Path, html_text: str, items: list[Item], explanations: dict[str, dict],
               digest: dict | None, generated: datetime | None = None) -> Path:
    site_dir.mkdir(parents=True, exist_ok=True)
    (site_dir / "index.html").write_text(html_text, encoding="utf-8")
    payload = {
        "generated": (generated or datetime.now(timezone.utc)).isoformat(),
        "digest": digest,
        "items": [{**i.to_dict(), "explanation": explanations.get(i.id, {})} for i in items],
    }
    (site_dir / "trends.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    (site_dir / ".nojekyll").write_text("", encoding="utf-8")
    return site_dir / "index.html"
