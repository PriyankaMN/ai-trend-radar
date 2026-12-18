"""Write the static website: site/index.html and site/trends.json."""
from __future__ import annotations

import json
import urllib.parse
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from html import escape
from pathlib import Path

from .career import company_page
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
.chip .n{color:var(--muted);font-weight:400;margin-left:4px}
.bar{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center;margin:-4px 0 16px;color:var(--muted);font-size:.9rem}
.bar select,.bar button{font:inherit;font-size:.9rem;color:var(--text);background:var(--card);
border:1px solid var(--line);border-radius:8px;padding:4px 8px;cursor:pointer}
.bar label{display:inline-flex;gap:6px;align-items:center;cursor:pointer}
.card.read{opacity:.6}.card.read:hover{opacity:1}.card:target{outline:2px solid var(--accent)}
.card details{margin-top:6px}.card summary{cursor:pointer;color:var(--accent);font-size:.9rem;font-weight:600}
.actions{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.act{font:inherit;font-size:.85rem;color:var(--text);background:transparent;border:1px solid var(--line);
border-radius:999px;padding:3px 11px;cursor:pointer}.act:hover{border-color:var(--accent)}
.act[aria-pressed=true]{border-color:var(--accent);color:var(--accent);font-weight:600}
.progress{height:6px;background:var(--line);border-radius:99px;overflow:hidden;flex:1;min-width:120px;max-width:220px}
.progress i{display:block;height:100%;width:0;background:var(--accent);transition:width .3s}
.nav{display:flex;gap:6px;margin:0 0 14px}.nav a{color:var(--muted);text-decoration:none;font-weight:600;
padding:4px 12px;border-radius:999px;border:1px solid transparent}.nav a:hover{color:var(--text)}
.nav a[aria-current=page]{color:var(--accent);border-color:var(--accent)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:0 0 18px}
.stat{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.stat b{display:block;font-size:1.6rem;line-height:1.2}.stat span{color:var(--muted);font-size:.85rem}
.skill{background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:8px}
.skill summary{display:grid;grid-template-columns:minmax(140px,1.2fr) 2fr 4.5em 5.5em;gap:12px;
align-items:center;padding:10px 14px;cursor:pointer;list-style:none}.skill summary::-webkit-details-marker{display:none}
.skill .name{font-weight:600}.skill .meter{height:10px;background:var(--line);border-radius:99px;overflow:hidden}
.skill .meter i{display:block;height:100%;background:var(--accent);border-radius:99px}
.skill .pct{text-align:right;font-variant-numeric:tabular-nums}.chg{text-align:right;font-size:.85rem;font-variant-numeric:tabular-nums}
.up{color:var(--mod)}.down{color:var(--sec)}.flat{color:var(--muted)}
.skill .more{padding:0 14px 12px;color:var(--text)}.skill .more p{margin:6px 0}
.skill .more h4{margin:10px 0 2px;font-size:.8rem;text-transform:uppercase;letter-spacing:.04em;color:var(--muted)}
@media (max-width:560px){.skill summary{grid-template-columns:1fr 3.5em 4.5em}.skill .meter{grid-column:1/-1;order:5}}
"""

JS = r"""
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const main=$('main'),cards=$$('.card'),chips=$$('.chip'),q=$('#q'),empty=$('#empty');
const store={get(k){try{return new Set(JSON.parse(localStorage.getItem(k)||'[]'))}catch(e){return new Set()}},
set(k,v){try{localStorage.setItem(k,JSON.stringify([...v]))}catch(e){}}};
const saved=store.get('atr-saved'),read=store.get('atr-read');
let topic='all';const order=cards.slice();
function readHash(){const h=new URLSearchParams(location.hash.slice(1));
if(h.get('topic')&&chips.some(c=>c.dataset.topic===h.get('topic')))topic=h.get('topic');
if(h.get('q'))q.value=h.get('q');if(h.get('sort'))$('#sort').value=h.get('sort')}
function writeHash(){const h=new URLSearchParams();if(topic!=='all')h.set('topic',topic);
if(q.value.trim())h.set('q',q.value.trim());if($('#sort').value!=='top')h.set('sort',$('#sort').value);
const s=h.toString();if(s||location.hash.includes('='))history.replaceState(null,'',s?'#'+s:location.pathname)}
function paint(){for(const c of cards){const id=c.dataset.id;c.classList.toggle('read',read.has(id));
const sv=$('.save',c),rd=$('.mark',c);sv.setAttribute('aria-pressed',saved.has(id));
sv.textContent=saved.has(id)?'Saved':'Save for later';rd.setAttribute('aria-pressed',read.has(id));
rd.textContent=read.has(id)?'Read':'Mark as read'}
$('#nsaved').textContent=saved.size;const done=cards.filter(c=>read.has(c.dataset.id)).length;
$('#readcount').textContent=done+' of '+cards.length+' read';
$('#progress i').style.width=(cards.length?100*done/cards.length:0)+'%'}
function apply(){const s=q.value.trim().toLowerCase(),hide=$('#hideread').checked;let n=0;
for(const c of cards){const t=c.dataset.topics.split(' '),id=c.dataset.id;
const okT=topic==='all'||(topic==='saved'?saved.has(id):t.includes(topic));
const okS=!s||c.textContent.toLowerCase().includes(s);const show=okT&&okS&&!(hide&&read.has(id));
c.hidden=!show;if(show)n++}
empty.hidden=n>0;empty.textContent=topic==='saved'&&!saved.size?
'Nothing saved yet. Press "Save for later" on any story.':'Nothing matches. Try another topic or word.';writeHash()}
function sort(){const by=$('#sort').value;const list=order.slice();
if(by==='new')list.sort((a,b)=>b.dataset.pub.localeCompare(a.dataset.pub));
for(const c of list)main.insertBefore(c,empty);apply()}
chips.forEach(b=>b.addEventListener('click',()=>{topic=b.dataset.topic;
chips.forEach(x=>x.setAttribute('aria-pressed',x===b));apply()}));
q.addEventListener('input',apply);$('#sort').addEventListener('change',sort);
$('#hideread').addEventListener('change',()=>{store.set('atr-hide',$('#hideread').checked?['1']:[]);apply()});
$('#expand').addEventListener('click',e=>{const open=e.target.dataset.open!=='1';
$$('.card details').forEach(d=>d.open=open);e.target.dataset.open=open?'1':'0';
e.target.textContent=open?'Close all':'Open all'});
function toggle(set,key,id){set.has(id)?set.delete(id):set.add(id);store.set(key,set);paint();apply()}
main.addEventListener('click',async e=>{const c=e.target.closest('.card');if(!c)return;const id=c.dataset.id;
if(e.target.closest('.save'))toggle(saved,'atr-saved',id);
else if(e.target.closest('.mark'))toggle(read,'atr-read',id);
else if(e.target.closest('h3 a')){read.add(id);store.set('atr-read',read);paint()}
else if(e.target.closest('.share')){const b=e.target.closest('.share'),
url=location.href.split('#')[0]+'#'+c.id,title=$('h3',c).textContent;
try{if(navigator.share){await navigator.share({title,url});return}
await navigator.clipboard.writeText(title+' '+url);b.textContent='Link copied'}
catch(err){b.textContent='Copy failed'}setTimeout(()=>b.textContent='Share',1800)}});
document.addEventListener('keydown',e=>{if(e.key==='/'&&document.activeElement!==q){e.preventDefault();q.focus()}});
$('#hideread').checked=store.get('atr-hide').size>0;readHash();
chips.forEach(x=>x.setAttribute('aria-pressed',x.dataset.topic===topic));paint();sort();
const target=location.hash.startsWith('#item-')&&document.getElementById(location.hash.slice(1));
if(target){target.hidden=false;$('details',target)&&($('details',target).open=true);target.scrollIntoView()}
const gen=Date.parse(document.body.dataset.generated);
if(gen&&Date.now()-gen>24*3600*1000){const st=$('#stale');st.hidden=false;
st.textContent+=' Last update: '+new Date(gen).toLocaleString()+'.'}
"""


# Times are shown in UTC and in one local time zone (feeds.toml: local_timezone, local_timezone_label).
LOCAL_TZ: tuple[ZoneInfo, str] | None = (ZoneInfo("Asia/Kolkata"), "IST")


def set_local_time(name: str | None, label: str | None) -> None:
    global LOCAL_TZ
    LOCAL_TZ = (ZoneInfo(name), label or name) if name else None


def when_text(t: datetime) -> str:
    """e.g. "18 Dec 2026, 09:20 UTC (2:50 PM IST)"."""
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    out = t.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M") + " UTC"
    if LOCAL_TZ:
        lt = t.astimezone(LOCAL_TZ[0])
        out += f" ({lt.strftime('%I:%M %p').lstrip('0')} {LOCAL_TZ[1]})"
    return out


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
    more = []
    if exp.get("opportunities"):
        more.append(f'<div class="block"><h4>Opportunities</h4>{_list(exp["opportunities"])}</div>')
    if exp.get("how_to_use"):
        more.append(f'<div class="block"><h4>How you could use it</h4>{_list(exp["how_to_use"])}</div>')
    if more:
        blocks.append('<details><summary>Opportunities and how to use it</summary>' + "".join(more) + '</details>')
    blocks.append('<div class="actions"><button class="act save" type="button" aria-pressed="false">Save for later</button>'
                  '<button class="act mark" type="button" aria-pressed="false">Mark as read</button>'
                  '<button class="act share" type="button">Share</button></div>')
    level = f' · {escape(exp["level"])}' if exp.get("level") else ""
    pts = f" · {item.points} points" if item.points else ""
    return (
        f'<article class="card" id="item-{item.id}" data-id="{item.id}" data-pub="{escape(item.published)}" '
        f'data-topics="{escape(" ".join(item.topics + (["new"] if new else [])))}">'
        f'<h3><a href="{escape(link)}" target="_blank" rel="noopener noreferrer">{escape(item.title)}</a></h3>'
        f'<div class="meta">{tags}{escape(item.source)} · {_date(item.published)}{pts}{level}</div>'
        + "".join(blocks) + "</article>"
    )


def render_page(title: str, items: list[Item], explanations: dict[str, dict],
                labels: dict[str, str], digest: dict | None, provider: str,
                generated: datetime | None = None, errors: list[str] | None = None,
                region_label: str = "", career: bool = False) -> str:
    generated = generated or datetime.now(timezone.utc)
    labels = {**labels, GENERAL: GENERAL_LABEL}
    present = [t for t in labels if any(t in i.topics for i in items)]
    def chip(key: str, label: str, n: int | str) -> str:
        return (f'<button class="chip" data-topic="{escape(key)}" aria-pressed="false">'
                f'{escape(label)}<span class="n">{escape(str(n))}</span></button>')

    n_new = sum(is_new(i, generated) for i in items)
    chips = [chip("all", "All", len(items))]
    if n_new:
        chips.append(chip("new", "New today", n_new))
    chips += [chip(t, labels[t], sum(t in i.topics for i in items)) for t in present]
    chips.append('<button class="chip" data-topic="saved" aria-pressed="false">Saved'
                 '<span class="n" id="nsaved">0</span></button>')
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
{nav("index", career)}
<p id="stale" class="stale" hidden>This page has not updated in over a day, so some news may be out of date.</p>
<h1>{escape(title)}</h1>
<p class="sub">The latest AI trends in plain words: what happened, what it opens up, and what you can do with it.
Updated {escape(when_text(generated))} · {len(items)} items</p>
{digest_html}
<div class="controls">{"".join(chips)}<input id="q" type="search" placeholder="Search trends (press /)" aria-label="Search trends"></div>
<div class="bar"><label>Sort <select id="sort" aria-label="Sort stories"><option value="top">Top picks</option>
<option value="new">Newest first</option></select></label>
<label><input type="checkbox" id="hideread"> Hide stories I've read</label>
<button type="button" id="expand">Open all</button>
<span class="progress" id="progress" aria-hidden="true"><i></i></span><span id="readcount"></span></div>
</header>
<main>{cards}<p id="empty" class="empty" hidden>Nothing matches. Try another topic or word.</p></main>
<footer>Explanations written by {escape(by)} from each source's headline and summary, so read the
original before acting on it. Saved and read marks stay in your own browser only.{escape(err_note)} Data: <a href="trends.json">trends.json</a>.</footer>
<script>{JS}</script></body></html>"""


def nav(current: str, career: bool = True, jobs: bool = True) -> str:
    """Links between the pages. Shown only when the career page is turned on."""
    if not career:
        return ""
    links = [("index", "index.html", "AI news"), ("career", "career.html", "Career radar")]
    if jobs:
        links.append(("jobs", "jobs.html", "Jobs"))
    return '<nav class="nav">' + "".join(
        f'<a href="{href}"{" aria-current=\"page\"" if key == current else ""}>{label}</a>'
        for key, href, label in links) + "</nav>"


CAREER_JS = r"""
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const list=$('#skills'),rows=$$('.skill'),order=rows.slice(),chips=$$('.chip');
function sortBy(k){const l=order.slice();const v=(r,d)=>{const x=parseFloat(r.dataset.chg);return isNaN(x)?d:x};
if(k==='up')l.sort((a,b)=>v(b,-1e9)-v(a,-1e9));
if(k==='down')l.sort((a,b)=>v(a,1e9)-v(b,1e9));
for(const r of l)list.appendChild(r);chips.forEach(c=>c.setAttribute('aria-pressed',c.dataset.sort===k));
history.replaceState(null,'',k==='top'?location.pathname:'#sort='+k)}
chips.forEach(c=>c.addEventListener('click',()=>sortBy(c.dataset.sort)));
$('#expand').addEventListener('click',e=>{const open=e.target.dataset.open!=='1';
rows.forEach(d=>d.open=open);e.target.dataset.open=open?'1':'0';e.target.textContent=open?'Close all':'Open all'});
const h=new URLSearchParams(location.hash.slice(1)).get('sort');sortBy(['up','down'].includes(h)?h:'top');
"""


def render_career(title: str, a: dict, skills: list[dict], news: dict[str, int],
                  sources: list[dict], lines: list[str], generated: datetime | None = None,
                  errors: list[str] | None = None, region_label: str = "",
                  job_counts: dict[str, int] | None = None) -> str:
    generated = generated or datetime.now(timezone.utc)
    info = {s["name"]: s for s in skills}
    top = max((r["now"] for r in a["skills"]), default=0) or 1
    rows = []
    for r in a["skills"]:
        s = info.get(r["name"], {})
        if r["change"] is None:
            chg, cls, data_chg = "–", "flat", ""
        else:
            arrow = "▲" if r["change"] > 0.5 else "▼" if r["change"] < -0.5 else "■"
            cls = "up" if r["change"] > 0.5 else "down" if r["change"] < -0.5 else "flat"
            chg, data_chg = f"{arrow} {r['change']:+.0f} pts", str(r["change"])
        word = s.get("search") or (s.get("keywords") or [""])[0].rstrip("*")
        n_news = news.get(r["name"], 0)
        news_html = (f'<p><a href="index.html#{escape(urllib.parse.urlencode({"q": word}))}">'
                     f'See {n_news} news stor{"y" if n_news == 1 else "ies"} about it this week</a></p>'
                     if n_news else "")
        n_jobs = (job_counts or {}).get(r["name"], 0)
        if n_jobs:
            news_html += (f'<p><a href="jobs.html#{escape(urllib.parse.urlencode({"skill": r["name"]}))}">'
                          f'See {n_jobs} open job{"" if n_jobs == 1 else "s"} asking for it</a></p>')
        before = ("" if r["before"] is None else
                  f' On the boards that can be compared month to month, it went from {r["before"]:.0f}% '
                  f'in the {a["window_days"]} days before to {r["same"]:.0f}% now.')
        rows.append(
            f'<details class="skill" data-now="{r["now"]}" data-chg="{escape(data_chg)}">'
            f'<summary><span class="name">{escape(r["name"])}</span>'
            f'<span class="meter" aria-hidden="true"><i style="width:{100 * r["now"] / top:.0f}%"></i></span>'
            f'<span class="pct">{r["now"]:.0f}%</span><span class="chg {cls}">{escape(chg)}</span></summary>'
            f'<div class="more"><p>In {r["count"]} of {a["posts"]} job posts in the last {a["window_days"]} days.'
            f'{escape(before)}</p>'
            f'<h4>What it is</h4><p>{escape(s.get("what", ""))}</p>'
            f'<h4>How to start</h4><p>{escape(s.get("start", ""))}</p>{news_html}</div></details>')
    stats = [(f'{a["posts"]:,}', f'job posts read from the last {a["window_days"]} days'),
             (f'{a["ai"]:.0f}%', "mention AI"), (f'{a["remote"]:.0f}%', "are remote")]
    if region_label:
        stats.append((f'{a["region"]:.0f}%', f"mention {region_label}"))
    stats_html = "".join(f'<div class="stat"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for v, k in stats)
    lis = "".join(f"<li>{escape(x)}</li>" for x in lines)
    def credit(name: str, home: str | None) -> str:
        return (f'<a href="{escape(home)}" rel="noopener">{escape(name)}</a>'
                if safe_link(home) else escape(name))

    def credit_source(s: dict) -> str:
        if s.get("kind") == "companies":
            names = ", ".join(credit(c.get("name", "?"), company_page(c)) for c in s.get("companies", []))
            return f'{escape(s["name"])} ({names})'
        return credit(s["name"], s.get("home"))

    credits = ", ".join(credit_source(s) for s in sources)
    counts = ", ".join(f"{escape(k)} {v}" for k, v in sorted(a["by_source"].items(), key=lambda kv: -kv[1]))
    err = (" Some job boards couldn't be read this time, so their numbers come from earlier updates."
           if errors else "")
    chips = "".join(f'<button class="chip" data-sort="{k}" aria-pressed="false">{v}</button>'
                    for k, v in (("top", "Most asked"), ("up", "Rising"), ("down", "Falling")))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Career radar · {escape(title)}</title>
<meta name="description" content="Which skills job posts ask for most right now, and which are rising or falling.">
<style>{CSS}</style></head>
<body><header>
{nav("career")}
<h1>Career radar</h1>
<p class="sub">Which skills job posts ask for most right now, and which are rising or falling.
Updated {escape(when_text(generated))}</p>
<div class="stats">{stats_html}</div>
<section class="digest"><h2>What the numbers say</h2><ul>{lis}</ul></section>
<div class="controls">{chips}<span class="bar" style="margin:0"><button type="button" id="expand">Open all</button></span></div>
</header>
<main id="skills">{"".join(rows)}</main>
<footer>Each percentage is the share of job posts that mention the skill, counting each post once.
Rises and falls compare only sources that were already being read a month ago, so a new source can't fake a trend.
From each company, only its newest posts are counted, so a few big employers can't drown out the rest.
Tap a skill to see what it is and how to start. Counted from public job posts on {credits}
({counts}). These sources lean toward tech jobs in the US and Europe, so treat the numbers as a
direction, not a census. LinkedIn, Indeed and Naukri aren't included because their terms don't let apps
read their job posts.{escape(err)}</footer>
<script>{CAREER_JS}</script></body></html>"""


JOBS_CSS = """
.job{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin-bottom:10px}
.job h3{margin:0 0 2px;font-size:1.05rem;line-height:1.35}.job h3 a{color:inherit;text-decoration:none}
.job h3 a:hover{text-decoration:underline}.job .co{font-weight:600}.job .facts{display:flex;flex-wrap:wrap;
gap:4px 14px;color:var(--muted);font-size:.88rem;margin:4px 0}.job .facts b{color:var(--text);font-weight:600}
.job .sk{margin-top:6px}.job .row{display:flex;justify-content:space-between;gap:10px;align-items:flex-start}
.filters{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;margin:0 0 10px}
.filters select{font:inherit;font-size:.9rem;color:var(--text);background:var(--card);border:1px solid var(--line);
border-radius:8px;padding:5px 8px}.filters label{display:inline-flex;gap:6px;align-items:center;font-size:.9rem;
color:var(--muted);cursor:pointer}#count{color:var(--muted);font-size:.9rem;margin:0 0 10px}
#more{display:block;margin:10px auto 20px}
.cos{position:relative}.cos summary{list-style:none;cursor:pointer;font-size:.9rem;background:var(--card);
border:1px solid var(--line);border-radius:8px;padding:5px 8px}.cos summary::-webkit-details-marker{display:none}
.cos[open] summary{border-color:var(--accent,#888)}.cobox{position:absolute;z-index:5;left:0;top:calc(100% + 4px);
width:min(320px,85vw);background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px;
box-shadow:0 6px 24px rgba(0,0,0,.25)}.cobox input[type=search]{width:100%;box-sizing:border-box;margin-bottom:6px}
.colist{max-height:280px;overflow:auto;display:flex;flex-direction:column;gap:2px}.colist label{display:flex;justify-content:space-between;
color:var(--text);padding:2px 4px}.colist label span{color:var(--muted);font-size:.8rem}.colist label span.n{flex:1;text-align:left;color:var(--text);font-size:.9rem}.cobtns{display:flex;
justify-content:flex-end;gap:8px;margin-top:6px}
"""

JOBS_JS = r"""
const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const INDIA=/india|bengaluru|bangalore|mumbai|pune|hyderabad|gurugram|gurgaon|delhi|noida|chennai|kolkata|ahmedabad/i;
const KEY='radar-saved-jobs';let saved=new Set();try{saved=new Set(JSON.parse(localStorage.getItem(KEY)||'[]'))}catch(e){}
const store=()=>{try{localStorage.setItem(KEY,JSON.stringify([...saved]))}catch(e){}};
let JOBS=[],shown=100;const WEEK=Date.now()-7*864e5;
const st={q:'',co:'',city:'',skill:'',where:'',exp:'',pay:'',fresh:false,saved:false};
const setOf=k=>new Set(st[k]?st[k].split('|'):[]);let CO=new Set(),CITY=new Set();
function readHash(){const h=new URLSearchParams(location.hash.slice(1));
for(const k of Object.keys(st)){if(!h.has(k))continue;st[k]=typeof st[k]==='boolean'?h.get(k)==='1':h.get(k)}}
function writeHash(){const h=new URLSearchParams();for(const[k,v]of Object.entries(st)){if(v===true)h.set(k,'1');else if(v)h.set(k,v)}
history.replaceState(null,'',h.toString()?'#'+h:location.pathname)}
function expOk(y){if(!st.exp)return true;if(y==null)return false;
return st.exp==='0-2'?y<=2:st.exp==='3-5'?y>=3&&y<=5:y>=6}
function payOk(j){if(!st.pay)return true;if(!j.pay)return false;if(st.pay==='1')return true;
const[c,min]=st.pay.split(':');return !!(j.payn&&j.payn[0]===c&&j.payn[2]>=+min)}
function match(j){if(CO.size&&!CO.has(j.company))return false;if(CITY.size&&!(j.cities||[]).some(c=>CITY.has(c)))return false;
if(!payOk(j))return false;if(st.skill&&!j.skills.includes(st.skill))return false;
if(st.where==='india'&&!INDIA.test(j.location))return false;if(st.where==='remote'&&!j.remote)return false;
if(st.fresh&&new Date(j.posted).getTime()<WEEK)return false;
if(st.saved&&!saved.has(j.id))return false;if(!expOk(j.years))return false;
if(st.q){const t=(j.title+' '+j.company+' '+j.location+' '+j.team).toLowerCase();
if(!st.q.toLowerCase().split(/\s+/).every(w=>t.includes(w)))return false}return true}
function el(tag,attrs={},text){const e=document.createElement(tag);for(const[k,v]of Object.entries(attrs))e.setAttribute(k,v);
if(text!=null)e.textContent=text;return e}
function card(j){const d=el('article',{class:'job'});const row=el('div',{class:'row'});const left=el('div');
const h=el('h3');if(/^https:\/\//.test(j.url)){const a=el('a',{href:j.url,rel:'noopener',target:'_blank'},j.title);h.append(a)}else h.textContent=j.title;
left.append(h);const co=el('div');co.append(el('span',{class:'co'},j.company));if(j.team)co.append(document.createTextNode(' · '+j.team));left.append(co);
const f=el('div',{class:'facts'});const add=(label,val)=>{if(!val)return;const s=el('span');s.append(document.createTextNode(label+' '));s.append(el('b',{},val));f.append(s)};
add('Where',j.location||(j.remote?'Remote':''));add('Pay',j.pay);add('Experience',j.years!=null?j.years+'+ years (estimate)':'');
add('Posted',new Date(j.posted+'T00:00:00').toLocaleDateString(undefined,{day:'numeric',month:'short'}));left.append(f);
if(j.skills.length){const sk=el('div',{class:'sk'});if(new Date(j.posted).getTime()>=WEEK)sk.append(el('span',{class:'tag new'},'New this week'));
j.skills.slice(0,5).forEach(n=>sk.append(el('span',{class:'tag'},n)));left.append(sk)}
else if(new Date(j.posted).getTime()>=WEEK){const sk=el('div',{class:'sk'});sk.append(el('span',{class:'tag new'},'New this week'));left.append(sk)}
const b=el('button',{class:'act',type:'button','aria-pressed':String(saved.has(j.id)),title:'Save this job'},saved.has(j.id)?'★ Saved':'☆ Save');
b.onclick=()=>{saved.has(j.id)?saved.delete(j.id):saved.add(j.id);store();b.setAttribute('aria-pressed',String(saved.has(j.id)));b.textContent=saved.has(j.id)?'★ Saved':'☆ Save'};
row.append(left,b);d.append(row);return d}
const PICK={co:['All companies','companies'],city:['All cities','cities']};
function label(k,set){const[all,many]=PICK[k];const n=set.size;$('#'+k+'sum').textContent=n===0?all:n===1?[...set][0]:n+' '+many;
$$('#'+k+'list input').forEach(b=>{b.checked=set.has(b.value)})}
function render(){CO=setOf('co');CITY=setOf('city');label('co',CO);label('city',CITY);writeHash();const list=$('#jobs');list.textContent='';const m=JOBS.filter(match);
$('#count').textContent=m.length.toLocaleString()+' of '+JOBS.length.toLocaleString()+' open jobs';
m.slice(0,shown).forEach(j=>list.append(card(j)));if(!m.length)list.append(el('p',{class:'empty'},'No jobs match these filters.'));
$('#more').hidden=m.length<=shown}
function bind(){$('#q').value=st.q;$('#skill').value=st.skill;$('#where').value=st.where;$('#exp').value=st.exp;
$('#pay').value=st.pay;$('#fresh').checked=st.fresh;$('#saved').checked=st.saved;
$('#q').oninput=e=>{st.q=e.target.value;shown=100;render()};
for(const k of['skill','where','exp','pay'])$('#'+k).onchange=e=>{st[k]=e.target.value;shown=100;render()};
for(const k of['fresh','saved'])$('#'+k).onchange=e=>{st[k]=e.target.checked;shown=100;render()};
$('#more').onclick=()=>{shown+=100;render()}}
function buildPicker(k,counts,byCount){const list=$('#'+k+'list');list.textContent='';
Object.keys(counts).sort((a,b)=>byCount?counts[b]-counts[a]||a.localeCompare(b):a.localeCompare(b)).forEach(n=>{
const l=el('label');const b=el('input',{type:'checkbox',value:n});b.onchange=()=>{const s=setOf(k);b.checked?s.add(n):s.delete(n);
st[k]=[...s].join('|');shown=100;render()};l.append(b,el('span',{class:'n'},n),el('span',{},counts[n].toLocaleString()));list.append(l)});
$('#'+k+'q').oninput=e=>{const q=e.target.value.toLowerCase();$$('#'+k+'list label').forEach(l=>{l.hidden=!l.textContent.toLowerCase().includes(q)})};
$('#'+k+'clear').onclick=()=>{st[k]='';shown=100;render()}}
function buildCompanies(){const co={},ci={};JOBS.forEach(j=>{co[j.company]=(co[j.company]||0)+1;
(j.cities||[]).forEach(c=>{ci[c]=(ci[c]||0)+1})});buildPicker('co',co,false);
buildPicker('city',ci,true)}
document.addEventListener('click',e=>{$$('details.cos').forEach(d=>{if(d.open&&!d.contains(e.target))d.open=false})});
readHash();bind();
fetch('jobs.json').then(r=>r.json()).then(d=>{JOBS=d.jobs||[];
const names=[...new Set(JOBS.flatMap(j=>j.skills))].sort();const sel=$('#skill');
names.forEach(n=>sel.append(el('option',{value:n},n)));sel.value=st.skill;buildCompanies();render()})
.catch(()=>{$('#count').textContent='The job list could not be loaded. Try again after the next update.'});
window.addEventListener('hashchange',()=>{readHash();bind();render()});
"""


def render_jobs(title: str, companies: list[dict], n_jobs: int, generated: datetime | None = None,
                errors: list[str] | None = None) -> str:
    """The Jobs page. The jobs themselves load from jobs.json so the page stays light."""
    generated = generated or datetime.now(timezone.utc)
    names = ", ".join(
        f'<a href="{escape(company_page(c))}" rel="noopener">{escape(c.get("name", "?"))}</a>'
        if safe_link(company_page(c)) else escape(c.get("name", "?")) for c in companies)
    err = (" Some companies' pages couldn't be read this time, so their jobs come from the last update."
           if errors else "")
    intro = (f"{n_jobs:,} open jobs from {len(companies)} "
             f"{'company' + chr(39) + 's' if len(companies) == 1 else 'companies' + chr(39)} own careers pages. "
             "Tap a job to apply on the company's site." if companies else
             "No company careers pages are set up yet. Add some under [career] in feeds.toml.")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Jobs · {escape(title)}</title>
<meta name="description" content="Open jobs from company careers pages, with pay and experience where the post states them.">
<style>{CSS}{JOBS_CSS}</style></head>
<body><header>
{nav("jobs")}
<h1>Jobs</h1>
<p class="sub">{escape(intro)} Updated {escape(when_text(generated))}</p>
<div class="filters">
<input type="search" id="q" placeholder="Search title, company or city" aria-label="Search jobs">
<details class="cos" id="cos"><summary id="cosum">All companies</summary><div class="cobox">
<input type="search" id="coq" placeholder="Find a company" aria-label="Find a company">
<div class="colist" id="colist"></div><div class="cobtns"><button type="button" class="act" id="coclear">Show all companies</button></div></div></details>
<details class="cos" id="cities"><summary id="citysum">All cities</summary><div class="cobox">
<input type="search" id="cityq" placeholder="Find a city" aria-label="Find a city">
<div class="colist" id="citylist"></div><div class="cobtns"><button type="button" class="act" id="cityclear">Show all cities</button></div></div></details>
<select id="skill" aria-label="Skill"><option value="">Any skill</option></select>
<select id="where" aria-label="Where"><option value="">Anywhere</option><option value="india">India</option><option value="remote">Remote</option></select>
<select id="exp" aria-label="Experience"><option value="">Any experience</option><option value="0-2">Up to 2 years</option>
<option value="3-5">3 to 5 years</option><option value="6+">6+ years</option></select>
<select id="pay" aria-label="Pay"><option value="">Any pay</option><option value="1">Shows pay</option>
<optgroup label="Rupees a year"><option value="INR:500000">₹5 lakh or more</option><option value="INR:1000000">₹10 lakh or more</option>
<option value="INR:2000000">₹20 lakh or more</option><option value="INR:3000000">₹30 lakh or more</option><option value="INR:5000000">₹50 lakh or more</option></optgroup>
<optgroup label="US dollars a year"><option value="USD:50000">$50K or more</option><option value="USD:100000">$100K or more</option>
<option value="USD:150000">$150K or more</option><option value="USD:200000">$200K or more</option><option value="USD:300000">$300K or more</option></optgroup>
<optgroup label="Euros a year"><option value="EUR:50000">€50K or more</option><option value="EUR:100000">€100K or more</option></optgroup>
<optgroup label="Pounds a year"><option value="GBP:50000">£50K or more</option><option value="GBP:100000">£100K or more</option></optgroup>
</select>
<label><input type="checkbox" id="fresh"> New this week</label>
<label><input type="checkbox" id="saved"> Saved</label>
</div>
<p id="count">Loading jobs…</p>
</header>
<main id="jobs"></main>
<div style="max-width:960px;margin:0 auto"><button type="button" id="more" class="act" hidden>Show more</button></div>
<footer>Jobs come from the open job feeds of these companies' careers pages: {names}. Each job links to
the company's own page, where you apply. Pay is shown only when the post states it, and experience is an
estimate read from lines like "5+ years". Only the title, company, location, team, pay and experience are
kept, never the full post. Saved jobs stay in this browser only.{escape(err)}</footer>
<script>{JOBS_JS.replace("fetch('jobs.json')", f"fetch('jobs.json?v={int(generated.timestamp())}')")}</script></body></html>"""


def render_career_unavailable(title: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>Career radar · {escape(title)}</title>'
            f'<style>{CSS}</style></head><body><header>{nav("career")}<h1>Career radar</h1>'
            f'<p class="sub">The job numbers couldn\'t be counted this time. They should be back after '
            f'the next update.</p></header></body></html>')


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
