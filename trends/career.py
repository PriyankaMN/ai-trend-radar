"""Career radar: which skills job posts ask for, and which are rising or falling.

Job posts come from boards that openly offer them to apps (see [career] in feeds.toml).
We never store or show the posts themselves: each post is reduced to a date and the
list of skills it mentions, kept in data/career.json for about two months.
"""
from __future__ import annotations

import html
import json
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import fetch as _fetch
from .fetch import clean_text, parse_date, parse_feed
from .rank import compile_keywords

log = logging.getLogger(__name__)

KEEP_DAYS = 70
TEXT_LIMIT = 4000
HN_SEARCH = ("https://hn.algolia.com/api/v1/search_by_date?"
             + urllib.parse.urlencode({"tags": "story,author_whoishiring", "hitsPerPage": "10"}))
REMOTE_RE = re.compile(r"\bremote\b", re.IGNORECASE)


@dataclass
class Post:
    key: str          # unique id, e.g. "hn:12345"
    source: str
    date: datetime
    text: str         # used for counting only, never saved
    remote: bool = False
    job: dict | None = None  # company posts only: title, company, location, team, url, pay, years


# ---------------------------------------------------------------- parsers

def _when(value) -> datetime | None:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, timezone.utc)
    if isinstance(value, str) and value.isdigit():
        return datetime.fromtimestamp(int(value), timezone.utc)
    return parse_date(value) if isinstance(value, str) else None


def _text(*parts) -> str:
    out = []
    for p in parts:
        if isinstance(p, (list, tuple)):
            p = " ".join(str(x) for x in p if x)
        if p:
            out.append(str(p))
    return clean_text(" ".join(out), TEXT_LIMIT)


def parse_hn_threads(data: bytes) -> list[dict]:
    """The monthly 'Ask HN: Who is hiring?' threads, newest first."""
    hits = json.loads(data).get("hits", [])
    threads = [h for h in hits if str(h.get("title", "")).lower().startswith("ask hn: who is hiring")]
    threads.sort(key=lambda h: int(h.get("created_at_i") or 0), reverse=True)
    return [{"id": str(h.get("objectID")), "title": h.get("title", "")} for h in threads]


def parse_hn_thread(data: bytes, source: str) -> list[Post]:
    """Each top-level comment in a 'Who is hiring?' thread is one job post."""
    posts = []
    for c in json.loads(data).get("children", []) or []:
        text = _text(c.get("text"))
        dt = _when(c.get("created_at_i")) or _when(c.get("created_at"))
        if not text or dt is None:
            continue
        posts.append(Post(f"hn:{c.get('id')}", source, dt, text, bool(REMOTE_RE.search(text))))
    return posts


def parse_remotive(data: bytes, source: str) -> list[Post]:
    posts = []
    for j in json.loads(data).get("jobs", []) or []:
        dt = _when(j.get("publication_date"))
        if dt is None or not j.get("title"):
            continue
        text = _text(j.get("title"), j.get("category"), j.get("candidate_required_location"),
                     j.get("description"))
        posts.append(Post(f"remotive:{j.get('id')}", source, dt, text, True))
    return posts


def parse_remoteok(data: bytes, source: str) -> list[Post]:
    payload = json.loads(data)
    posts = []
    for j in payload if isinstance(payload, list) else []:
        if not isinstance(j, dict) or not j.get("position"):
            continue  # the first entry is Remote OK's legal notice
        dt = _when(j.get("epoch")) or _when(j.get("date"))
        if dt is None:
            continue
        text = _text(j.get("position"), j.get("tags"), j.get("location"), j.get("description"))
        posts.append(Post(f"remoteok:{j.get('id') or j.get('slug')}", source, dt, text, True))
    return posts


def parse_himalayas(data: bytes, source: str) -> tuple[list[Post], str]:
    payload = json.loads(data)
    posts = []
    for j in payload.get("jobs", []) or []:
        dt = _when(j.get("pubDate"))
        if dt is None or not j.get("title"):
            continue
        text = _text(j.get("title"), j.get("categories"), j.get("parentCategories"),
                     j.get("locationRestrictions"), j.get("excerpt"), j.get("description"))
        key = j.get("guid") or j.get("applicationLink") or j.get("title")
        posts.append(Post(f"himalayas:{key}", source, dt, text, True))
    return posts, str(payload.get("nextCursor") or "")


def parse_arbeitnow(data: bytes, source: str) -> list[Post]:
    posts = []
    for j in json.loads(data).get("data", []) or []:
        dt = _when(j.get("created_at"))
        if dt is None or not j.get("title"):
            continue
        text = _text(j.get("title"), j.get("tags"), j.get("job_types"), j.get("location"),
                     j.get("description"))
        posts.append(Post(f"arbeitnow:{j.get('slug')}", source, dt, text, bool(j.get("remote"))))
    return posts


def parse_job_rss(data: bytes, source: str) -> list[Post]:
    return [Post(f"rss:{it.id}", source, parse_date(it.published), _text(it.title, it.summary), True)
            for it in parse_feed(data, source)]


# ---------------------------------------------------------------- job cards (Jobs page)

_CUR = r"(?:US\$|CA\$|A\$|\$|€|£|₹|USD|EUR|GBP|INR|CAD)"
_AMT = r"\d{1,3}(?:[,.]\d{2,3})+|\d+(?:\.\d+)?\s?[kKmM]?|\d+"
PAY_RE = re.compile(rf"({_CUR})\s?({_AMT})(?:\s?(?:USD|EUR|GBP|INR|CAD))?\s*(?:-|–|—|to)\s*({_CUR})?\s?({_AMT})"
                    rf"(?:\s?(USD|EUR|GBP|INR|CAD))?")
YEARS_RE = re.compile(r"\b(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b"
                      r"(?P<tail>.{0,60})", re.IGNORECASE | re.DOTALL)
SYMBOL = {"US$": "$", "CA$": "CA$", "A$": "A$", "USD": "$", "EUR": "€", "GBP": "£", "INR": "₹", "CAD": "CA$"}


def _amount(raw: str) -> float:
    raw = raw.strip().replace(" ", "")
    mult = 1000 if raw[-1:] in "kK" else 1_000_000 if raw[-1:] in "mM" else 1
    raw = raw.rstrip("kKmM")
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d{1,2}|\d+\.\d{1,2}", raw):  # 268,337.50 or 32.45
        raw = raw.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:[,.]\d{2,3})+", raw):  # 180,000 or 18,00,000 or 180.000
        raw = re.sub(r"[,.]", "", raw)
    try:
        return float(raw) * mult
    except ValueError:
        return 0.0


LAKH_RE = re.compile(r"(?:₹|INR|Rs\.?)?\s?(\d{1,3}(?:\.\d+)?)\s*(?:-|–|—|to)\s*(?:₹|INR|Rs\.?)?\s?(\d{1,3}(?:\.\d+)?)"
                     r"\s*(?:LPA|lakhs?|lacs?|L)\b", re.IGNORECASE)


def extract_pay(text: str) -> str | None:
    """The first pay range a post states, e.g. "$180,000 – $250,000". None if it states none."""
    for m in PAY_RE.finditer(text or ""):
        lo, hi = _amount(m.group(2)), _amount(m.group(4))
        if lo < 1000 or hi < lo or hi > 50 * lo:  # "$5 - $10 credits" or a typo
            continue
        cur = SYMBOL.get(m.group(1), m.group(1))
        if m.group(5) and m.group(1) == "$":
            cur = SYMBOL.get(m.group(5), cur)
        return f"{cur}{m.group(2).strip()} – {cur}{m.group(4).strip()}"
    for m in LAKH_RE.finditer(text or ""):  # Indian posts often say "12 - 18 LPA"
        lo, hi = float(m.group(1)), float(m.group(2))
        if 0 < lo <= hi <= 500 and hi <= 10 * lo:
            return f"₹{m.group(1)} – ₹{m.group(2)} lakh a year"
    return None


PER_HOUR = re.compile(r"\b(?:an? hour|per hour|/\s?h(?:ou)?r|hourly)\b", re.IGNORECASE)
PER_MONTH = re.compile(r"\b(?:a month|per month|/\s?mo(?:nth)?|monthly)\b", re.IGNORECASE)
CUR_CODE = {"$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "CA$": "CAD", "A$": "AUD"}


def pay_numbers(pay: str | None) -> list | None:
    """A pay text as [currency, low, high] a year, so pages can filter by it. None if unclear."""
    if not pay:
        return None
    m = re.match(r"\s*(US\$|CA\$|A\$|\$|€|£|₹)\s?([\d.,]+\s?[kKmM]?)\s*(?:-|–|—|to)\s*(?:US\$|CA\$|A\$|\$|€|£|₹)?"
                 r"\s?([\d.,]+\s?[kKmM]?)", pay) or re.match(r"\s*(US\$|CA\$|A\$|\$|€|£|₹)\s?([\d.,]+\s?[kKmM]?)()", pay)
    if not m:
        return None
    cur = CUR_CODE.get(m.group(1))
    if "lakh" in pay.lower():
        lo, hi = float(m.group(2)) * 100_000, float(m.group(3)) * 100_000
    else:
        lo = _amount(m.group(2))
        hi = _amount(m.group(3)) if m.group(3) else lo
    if not cur or not lo or hi < lo:
        return None
    if PER_HOUR.search(pay):
        lo, hi = lo * 2080, hi * 2080
    elif PER_MONTH.search(pay):
        lo, hi = lo * 12, hi * 12
    elif cur != "INR" and hi < 1000:  # "$45 - $60" is an hourly rate
        lo, hi = lo * 2080, hi * 2080
    elif hi < (200_000 if cur == "INR" else 20_000):  # "€3.000 - €3.500" or "₹50,000 - ₹70,000" is a month's pay
        lo, hi = lo * 12, hi * 12
    return [cur, int(lo), int(hi)]


CITY_ALIASES = {"bangalore": "Bengaluru", "bengaluru": "Bengaluru", "gurgaon": "Gurugram", "gurugram": "Gurugram",
                "bombay": "Mumbai", "new delhi": "Delhi", "delhi ncr": "Delhi", "ncr": "Delhi",
                "madras": "Chennai", "calcutta": "Kolkata", "nyc": "New York", "new york city": "New York",
                "sf": "San Francisco", "san francisco bay area": "San Francisco", "bay area": "San Francisco",
                "washington dc": "Washington", "washington d.c.": "Washington", "münchen": "Munich",
                "bengaluru urban": "Bengaluru"}
NOT_CITIES = re.compile(r"^(?:remote|anywhere|hybrid|global|worldwide|multiple locations|various|tbd|in[- ]office|"
                        r"onsite|on-site|united states|usa|us|jpn|gbr|u\.s\.|uk|united kingdom|canada|india|ind|europe|emea|"
                        r"apac|amer|americas|latam|north america|germany|france|ireland|japan|australia|"
                        r"netherlands|spain|brazil|mexico|israel|poland|sweden|switzerland|korea|south korea|"
                        r"china|taiwan|uae|distributed|n/?a|portugal|italy|argentina|colombia|chile|new zealand|any|globally|national|"
                        r"us - national|central|east|west|north|south|northeast|northwest|southeast|southwest|midwest|"
                        r"middle east|united arab emirates|south africa|vietnam|belgium|romania|austria|denmark|norway|"
                        r"finland|singapore - remote|philippines|indonesia|malaysia|thailand|egypt|nigeria|kenya|turkey|"
                        r"saudi arabia|czech republic|czechia|hungary|greece|ukraine|scotland|england|wales|"
                        r"alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|"
                        r"hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|"
                        r"michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|"
                        r"new mexico|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|"
                        r"south carolina|south dakota|tennessee|texas|utah|vermont|virginia|west virginia|wisconsin|"
                        r"wyoming|ontario|quebec|british columbia|alberta|manitoba|queensland|new south wales|victoria|"
                        r"baden-württemberg|bavaria|karnataka|maharashtra|tamil nadu|telangana|haryana|uttar pradesh|"
                        r"kerala|gujarat|west bengal)$", re.IGNORECASE)


def job_cities(location: str) -> list[str]:
    """The cities a job's location names, written one way ("Bangalore" and "Bengaluru" both become Bengaluru)."""
    out = []
    location = re.sub(r"\bN/A\b", "", location or "", flags=re.I)
    location = re.sub(r"\s*-\s*update location\b", "", location, flags=re.I)
    for part in re.split(r"\s*(?:;|\||/|•|\bor\b|\n)\s*", location, flags=re.I):
        part = re.sub(r"^[A-Z]{2}-[A-Z]{2}-", "", part.split(":")[0].strip())  # "US-CA-Menlo Park"
        # "DE-Berlin-Das Center", "IRL - Dublin", "Canada-Toronto", "Fins Only-AU-Sydney": country code first
        m = re.match(r"^(?:.*?-\s*)?(?:[A-Z]{2,3}|Canada|India|Germany|France|Japan|Australia)\s*-\s*(.+)$", part)
        if m:
            part = re.sub(r"-(?:MSO|HQ|Office|Das Center)$", "", m.group(1)).strip()
        part = re.sub(r"\s+Municipality$", "", part)
        part = re.sub(r"\(.*?\)|\b(?:remote(?:-friendly|-first)?|hybrid|on-?site|in[- ]office)\b\s*[-–:,]?", " ",
                      part, flags=re.I)
        city = re.sub(r"\s+", " ", part.split(",")[0]).strip(" -–:.")
        city = re.sub(r"^(?:in|based in)\s+", "", city, flags=re.I)
        if (len(city) < 3 or len(city) > 40 or re.search(r"\d", city) or NOT_CITIES.match(city)
                or re.fullmatch(r"[A-Z]{2,3}", city)):
            continue
        city = CITY_ALIASES.get(city.lower(), city if not city.islower() else city.title())
        if city not in out:
            out.append(city)
    return out


def extract_years(text: str) -> int | None:
    """Fewest years of experience a post asks for ("5+ years of experience"). A rough estimate."""
    found = []
    for m in YEARS_RE.finditer(text or ""):
        n = int(m.group(1))
        if 0 < n <= 20 and re.search(r"experien|exp\b|industry|professional|working", m.group("tail"), re.I):
            found.append(n)
    return min(found) if found else None


def _job(company: str, title, where: str, team, url, full_text: str, pay: str | None = None) -> dict:
    return {"company": company, "title": clean_text(title or "", 200), "location": clean_text(where, 120),
            "team": clean_text(team or "", 80),
            "url": url if isinstance(url, str) and url.startswith("https://") else "",
            "pay": pay or extract_pay(full_text), "years": extract_years(full_text)}


def _lever_pay(j: dict) -> str | None:
    r = j.get("salaryRange")
    if not isinstance(r, dict) or not r.get("min") or not r.get("max"):
        return None
    cur = SYMBOL.get(str(r.get("currency", "")).upper(), str(r.get("currency", "")) + " ")
    per = {"per-year-salary": "", "per-month-salary": " a month", "per-hour-wage": " an hour"}.get(
        r.get("interval", ""), "")
    return f"{cur}{int(r['min']):,} – {cur}{int(r['max']):,}{per}"


def parse_greenhouse(data: bytes, source: str, company: str, name: str = "") -> list[Post]:
    """A company's Greenhouse job board: boards-api.greenhouse.io/v1/boards/<id>/jobs?content=true."""
    out = []
    for j in json.loads(data).get("jobs", []):
        where = (j.get("location") or {}).get("name") or ""
        when = _when(j.get("first_published") or j.get("updated_at"))
        if j.get("id") and when:
            # Greenhouse sends the description as escaped HTML, so unescape it before tags come off.
            body = html.unescape(j.get("content") or "")
            team = ((j.get("departments") or [{}])[0] or {}).get("name")
            out.append(Post(f"gh:{company}:{j['id']}", source, when, _text(j.get("title"), where, body),
                            bool(REMOTE_RE.search(where)),
                            _job(name or company, j.get("title"), where, team, j.get("absolute_url"),
                                 clean_text(body, 50000))))
    return out


def parse_lever(data: bytes, source: str, company: str, name: str = "") -> list[Post]:
    """A company's Lever job board: api.lever.co/v0/postings/<id>?mode=json."""
    out = []
    for j in json.loads(data):
        if not isinstance(j, dict):
            continue
        cats = j.get("categories") or {}
        where = cats.get("location") or ""
        created = j.get("createdAt")
        when = _when(created / 1000) if isinstance(created, (int, float)) else None
        lists = [x.get("content", "") for x in j.get("lists") or [] if isinstance(x, dict)]
        if j.get("id") and when:
            full = clean_text(" ".join(str(x) for x in [j.get("descriptionPlain"), *lists,
                                                         j.get("additionalPlain")] if x), 50000)
            out.append(Post(f"lv:{company}:{j['id']}", source, when,
                            _text(j.get("text"), where, j.get("descriptionPlain"), lists,
                                  j.get("additionalPlain")),
                            j.get("workplaceType") == "remote" or bool(REMOTE_RE.search(where)),
                            _job(name or company, j.get("text"), where, cats.get("team"), j.get("hostedUrl"),
                                 full, _lever_pay(j))))
    return out


def _ashby_pay(j: dict) -> str | None:
    comp = j.get("compensation")
    if not isinstance(comp, dict):
        return None
    text = comp.get("scrapeableCompensationSalarySummary") or comp.get("compensationTierSummary")
    return clean_text(text, 80) if isinstance(text, str) and text.strip() else None


def parse_ashby(data: bytes, source: str, company: str, name: str = "") -> list[Post]:
    """A company's Ashby job board: api.ashbyhq.com/posting-api/job-board/<id>?includeCompensation=true."""
    out = []
    for j in json.loads(data).get("jobs", []):
        if not isinstance(j, dict) or j.get("isListed") is False:
            continue
        places = [j.get("location") or ""] + [x.get("location", "") for x in j.get("secondaryLocations") or []
                                              if isinstance(x, dict)]
        where = "; ".join(dict.fromkeys(p for p in places if p))
        when = _when(j.get("publishedAt"))
        if j.get("id") and when:
            body = j.get("descriptionPlain") or ""
            remote = bool(j.get("isRemote")) and j.get("workplaceType") != "Hybrid"
            out.append(Post(f"ab:{company}:{j['id']}", source, when, _text(j.get("title"), where, body),
                            remote or bool(REMOTE_RE.search(where)),
                            _job(name or company, j.get("title"), where, j.get("team") or j.get("department"),
                                 j.get("jobUrl"), clean_text(body, 50000), _ashby_pay(j))))
    return out


COUNTRY_CODES = {"IND": "India", "USA": "United States", "GBR": "United Kingdom", "CAN": "Canada", "AUS": "Australia"}


def parse_company_rss(data: bytes, source: str, company: str, name: str = "", where: str = "") -> list[Post]:
    """A company's own job RSS feed, read one location at a time because its items don't say where they are."""
    place = ", ".join(COUNTRY_CODES.get(x.strip(), x.strip()) for x in where.split(","))
    out = []
    for item in ET.fromstring(data).iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        when = parse_date(item.findtext("pubDate"))
        if not title or not link.startswith("https://") or not when:
            continue
        body = clean_text(item.findtext("description") or "", 50000).replace("**", "")
        out.append(Post(f"rs:{company}:{link.rsplit('/', 1)[-1][:60]}", source, when, _text(title, place, body),
                        bool(REMOTE_RE.search(title)),
                        _job(name or company, title, place, "", link, body)))
    return out


def fetch_company_rss(c: dict, source: str, get) -> list[Post]:
    """Each location's feed, page by page (15 jobs a page), until a page is empty or repeats."""
    feed, company = c["rss"], c.get("id") or re.sub(r"\W+", "", c.get("name", "company").lower())
    if not feed.startswith("https://"):
        raise ValueError("feed must be https")
    seen: dict[str, Post] = {}
    for where in c.get("locations") or [""]:
        first = None
        for page in range(1, int(c.get("max_pages", 20)) + 1):
            q = {"page": page} | ({"location": where} if where else {})
            got = parse_company_rss(get(feed + "?" + urllib.parse.urlencode(q)), source, company,
                                    c.get("name", ""), where)
            if not got or got[0].key == first:
                break
            first = first or got[0].key
            for p in got:
                if p.key not in seen:
                    seen[p.key] = p
                elif p.job and where and p.job["location"] not in seen[p.key].job["location"]:
                    seen[p.key].job["location"] += "; " + p.job["location"]  # one job listed in two cities
    return list(seen.values())


def company_page(c: dict) -> str:
    """The company's own public jobs page, for the credits."""
    if c.get("page", "").startswith("https://"):
        return c["page"]
    if c.get("greenhouse"):
        return "https://job-boards.greenhouse.io/" + urllib.parse.quote(c["greenhouse"])
    if c.get("lever"):
        return "https://jobs.lever.co/" + urllib.parse.quote(c["lever"])
    if c.get("ashby"):
        return "https://jobs.ashbyhq.com/" + urllib.parse.quote(c["ashby"])
    return ""


def fetch_companies(src: dict, get=None) -> tuple[list[Post], list[str]]:
    """Every company in src["companies"]. One company failing doesn't stop the others."""
    get = get or http_get
    name = src["name"]

    def one(c):
        try:
            if c.get("greenhouse"):
                token = urllib.parse.quote(c["greenhouse"])
                return parse_greenhouse(get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"),
                                        name, c["greenhouse"], c.get("name", "")), None
            if c.get("lever"):
                token = urllib.parse.quote(c["lever"])
                return parse_lever(get(f"https://api.lever.co/v0/postings/{token}?mode=json"),
                                   name, c["lever"], c.get("name", "")), None
            if c.get("ashby"):
                token = urllib.parse.quote(c["ashby"])
                return parse_ashby(get(f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"),
                                   name, c["ashby"], c.get("name", "")), None
            if c.get("rss"):
                return fetch_company_rss(c, name, get), None
            return [], f"{c.get('name')}: no greenhouse, lever, ashby or rss feed"
        except Exception as exc:  # noqa: BLE001 - report and carry on
            return [], f"{c.get('name')}: {exc.__class__.__name__}: {exc}"

    posts, errors = [], []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for c, (got, err) in zip(src.get("companies", []), pool.map(one, src.get("companies", []))):
            if err:
                errors.append(err)
            else:
                log.info("  %-30s %4d job posts", c.get("name"), len(got))
                posts += got
    return posts, errors


# ---------------------------------------------------------------- fetching

def http_get(url: str) -> bytes:
    return _fetch.http_get(url)  # looked up at call time so tests can swap it out


def fetch_source(src: dict, get=http_get) -> list[Post]:
    kind, name = src.get("kind"), src["name"]
    if kind == "hn_hiring":
        threads = parse_hn_threads(get(HN_SEARCH))[: int(src.get("threads", 2))]
        posts = []
        for t in threads:
            posts += parse_hn_thread(get(f"https://hn.algolia.com/api/v1/items/{t['id']}"), name)
        return posts
    if kind == "remotive":
        return parse_remotive(get("https://remotive.com/api/remote-jobs"), name)
    if kind == "remoteok":
        return parse_remoteok(get("https://remoteok.com/api"), name)
    if kind == "himalayas":
        posts, cursor = [], ""
        for _ in range(int(src.get("pages", 5))):
            url = "https://himalayas.app/jobs/api?limit=20"
            if cursor:
                url += "&cursor=" + urllib.parse.quote(cursor)
            got, cursor = parse_himalayas(get(url), name)
            posts += got
            if not cursor or not got:
                break
        return posts
    if kind == "arbeitnow":
        return parse_arbeitnow(get("https://www.arbeitnow.com/api/job-board-api"), name)
    if kind == "rss":
        return parse_job_rss(get(src["url"]), name)
    raise ValueError(f"Unknown job source kind: {kind}")


def fetch_jobs(sources: list[dict], last_fetched: dict[str, str], now: datetime,
               get=http_get) -> tuple[list[Post], list[str], list[str]]:
    """Returns (posts, errors, names fetched). Sources asked too recently are skipped."""
    due = []
    for src in sources:
        last = parse_date(last_fetched.get(src["name"]))
        wait = float(src.get("every_hours", 0))
        if last and wait and now - last < timedelta(hours=wait):
            log.info("%-32s skipped (asked %s ago)", src["name"], now - last)
            continue
        due.append(src)

    def one(src):
        try:
            if src.get("kind") == "companies":
                got, errs = fetch_companies(src, get)
                if errs and not got:
                    raise RuntimeError("; ".join(errs))
                company_errors.extend(f"{src['name']}: {e}" for e in errs)
                return src, got, None
            return src, fetch_source(src, get), None
        except Exception as exc:  # noqa: BLE001 - report and carry on
            return src, [], f"{src.get('name')}: {exc.__class__.__name__}: {exc}"

    company_errors: list[str] = []
    posts, errors, fetched = [], [], []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for src, got, err in pool.map(one, due):
            if err:
                log.warning("Skipped %s", err)
                errors.append(err)
            else:
                log.info("%-32s %4d job posts", src["name"], len(got))
                posts += got
                fetched.append(src["name"])
    for err in company_errors:
        log.warning("Skipped %s", err)
    return posts, errors + company_errors, fetched


# ---------------------------------------------------------------- counting

class SkillTagger:
    def __init__(self, skills: list[dict], ai_keywords: list[str], region: dict | None = None):
        self.skills = [(s["name"], compile_keywords(s.get("keywords", []))) for s in skills]
        self.ai = compile_keywords(ai_keywords)
        self.region = compile_keywords((region or {}).get("keywords", []))

    def record(self, post: Post) -> dict:
        """What we keep about a post: its date, source and which skills it mentions."""
        t = post.text
        return {
            "d": post.date.date().isoformat(),
            "src": post.source,
            "s": [name for name, rx in self.skills if rx and rx.search(t)],
            "ai": bool(self.ai and self.ai.search(t)),
            "remote": bool(post.remote),
            "region": bool(self.region and self.region.search(t)),
        }


def update_history(history: dict, posts: list[Post], tagger: SkillTagger, fetched: list[str],
                   now: datetime) -> dict:
    records = history.setdefault("posts", {})
    for p in posts:
        records[p.key] = tagger.record(p)
    cutoff = (now - timedelta(days=KEEP_DAYS)).date().isoformat()
    history["posts"] = {k: v for k, v in records.items() if v.get("d", "") >= cutoff}
    stamps = history.setdefault("fetched", {})
    since = history.setdefault("since", {})  # when each source was first read
    for name in fetched:
        stamps[name] = now.isoformat()
        since.setdefault(name, now.isoformat())
    for name, t in stamps.items():  # sources read before "since" was kept
        since.setdefault(name, t)
    return history


def _window(records: dict[str, dict], start: str, end: str, max_per_company: int = 0) -> list[dict]:
    rows = [(k, r) for k, r in records.items() if start <= r.get("d", "") < end]
    if not max_per_company:
        return [r for _, r in rows]
    # Company posts have keys like "gh:stripe:123". Keep each company's newest few in the window,
    # so a few employers with hundreds of openings don't drown out everyone else.
    out, per_company = [], {}
    for k, r in sorted(rows, key=lambda kr: kr[1].get("d", ""), reverse=True):
        if k.startswith(("gh:", "lv:", "ab:", "rs:")):
            company = k.rsplit(":", 1)[0]
            per_company[company] = per_company.get(company, 0) + 1
            if per_company[company] > max_per_company:
                continue
        out.append(r)
    return out


def analyse(history: dict, skills: list[dict], now: datetime, window_days: int = 30,
            min_posts: int = 30, max_per_company: int = 0,
            complete: frozenset[str] | set[str] = frozenset()) -> dict:
    """Share of posts mentioning each skill: last `window_days` vs the window before."""
    records = history.get("posts", {})
    end = (now + timedelta(days=1)).date().isoformat()
    mid = (now - timedelta(days=window_days)).date().isoformat()
    start = (now - timedelta(days=2 * window_days)).date().isoformat()
    cur = _window(records, mid, end, max_per_company)
    prev = _window(records, start, mid, max_per_company)
    # Compare like with like: a rise or fall uses only the job boards that have posts in both
    # windows. Otherwise a board added this month (with different kinds of jobs) looks like a trend.
    def per_source(rows):
        out: dict[str, int] = {}
        for r in rows:
            out[r.get("src", "?")] = out.get(r.get("src", "?"), 0) + 1
        return out
    n_cur, n_prev = per_source(cur), per_source(prev)
    floor = max(1, min_posts // 3)
    common = {s for s in n_cur if n_cur[s] >= floor and n_prev.get(s, 0) >= floor}
    # A source first read during these two months only shows its older posts that are still open
    # (for a careers page, the hard-to-fill jobs), so it can't be compared yet. Sources in
    # `complete` keep a full record of earlier months (Hacker News's monthly threads).
    started_late = {name for name, t in history.get("since", {}).items()
                    if name not in complete and str(t)[:10] > start}
    common -= started_late
    cur_c = [r for r in cur if r.get("src") in common]
    prev_c = [r for r in prev if r.get("src") in common]
    has_prev = len(prev_c) >= min_posts and len(cur_c) >= min_posts

    def share(rows, test) -> float:
        return 100.0 * sum(1 for r in rows if test(r)) / len(rows) if rows else 0.0

    rows = []
    for s in skills:
        name = s["name"]
        now_pct = share(cur, lambda r: name in r.get("s", []))
        before = share(prev_c, lambda r: name in r.get("s", [])) if has_prev else None
        same = share(cur_c, lambda r: name in r.get("s", [])) if has_prev else None
        rows.append({"name": name, "now": round(now_pct, 1),
                     "before": None if before is None else round(before, 1),
                     "same": None if same is None else round(same, 1),
                     "change": None if before is None else round(same - before, 1),
                     "count": sum(1 for r in cur if name in r.get("s", []))})
    rows.sort(key=lambda r: (-r["now"], r["name"]))
    return {
        "posts": len(cur), "posts_before": len(prev), "has_before": has_prev,
        "compared": sorted(common) if has_prev else [],
        "window_days": window_days,
        "ai": round(share(cur, lambda r: r.get("ai")), 0),
        "remote": round(share(cur, lambda r: r.get("remote")), 0),
        "region": round(share(cur, lambda r: r.get("region")), 0),
        "skills": rows, "by_source": n_cur,
        "enough": len(cur) >= min_posts,
    }


def takeaway(a: dict) -> list[str]:
    """Plain sentences from the numbers. No AI needed."""
    if not a["enough"]:
        return ["There aren't enough job posts yet to say much. Check back after the next update."]
    top = [r for r in a["skills"] if r["now"] > 0][:3]
    lines = []
    if top:
        names = ", ".join(f"{r['name']} ({r['now']:.0f}%)" for r in top)
        lines.append(f"Most asked for in the last {a['window_days']} days: {names}.")
    moved = [r for r in a["skills"] if r["change"] is not None]
    up = max(moved, key=lambda r: r["change"], default=None)
    down = min(moved, key=lambda r: r["change"], default=None)
    if up and up["change"] >= 1:
        lines.append(f"Rising fastest: {up['name']}, up {up['change']:.0f} points on the {a['window_days']} days before.")
    if down and down["change"] <= -1:
        lines.append(f"Falling most: {down['name']}, down {abs(down['change']):.0f} points.")
    if not moved:
        lines.append("Rises and falls will show once the radar has a second month of posts.")
    elif len(a["compared"]) == 1:
        lines.append(f"Rises and falls compare {a['compared'][0]} with itself for now; "
                     "the other boards join in once they have a month of history.")
    lines.append(f"{a['ai']:.0f}% of posts mention AI at all.")
    return lines


def news_counts(skills: list[dict], items) -> dict[str, int]:
    """How many of this week's news stories match each skill's search word (same as the page's search box)."""
    texts = [f"{i.title} {i.summary}".lower() for i in items]
    out = {}
    for s in skills:
        word = (s.get("search") or (s.get("keywords") or [""])[0]).rstrip("*").lower()
        out[s["name"]] = sum(1 for t in texts if word and word in t) if word else 0
    return out


def job_cards(posts: list[Post], tagger: SkillTagger) -> list[dict]:
    """The open jobs from company careers pages, newest first, for the Jobs page.

    Only these short fields are kept, never the post's text."""
    cards = []
    for p in posts:
        if not p.job:
            continue
        rec = tagger.record(p)
        cards.append({"id": p.key, **p.job, "posted": rec["d"], "skills": rec["s"], "remote": rec["remote"],
                      "ai": rec["ai"], "cities": job_cities(p.job.get("location", "")),
                      "payn": pay_numbers(p.job.get("pay"))})
    cards.sort(key=lambda c: (c["posted"], c["company"]), reverse=True)
    return cards


def skill_job_counts(cards: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in cards:
        for name in c.get("skills", []):
            out[name] = out.get(name, 0) + 1
    return out


def merge_jobs(new: list[dict], old: list[dict], failed: set[str]) -> list[dict]:
    """New list of open jobs, keeping the last known jobs of companies that couldn't be read."""
    kept = [j for j in old if j.get("company") in failed]
    out = new + kept
    out.sort(key=lambda c: (c.get("posted", ""), c.get("company", "")), reverse=True)
    return out
