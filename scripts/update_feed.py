#!/usr/bin/env python3
"""
The FM Times — 2-Stage Intelligence Pipeline (Local Antigravity Edition)
Stage 1 (--collect or default): Pulls live verified RSS across 6 English-speaking regions
  (North America, Middle East/GCC, Australia, South East Asia, UK & Europe, India; excl. China/Japan),
  tags OPEN vs LOCKED publishers, and writes featured articles to ../pending_analysis.json
  for the local Antigravity analyst agent.
Stage 2 (--build or default): Merges site/insights.json (100-char insights, signal tags,
  3-bullet briefs, and regional Executive Pulses) with live verified RSS into site/data.js.
"""
from __future__ import annotations
import email.utils
import hashlib
import html
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDITORIAL_PATH = ROOT / "editorial.json"
INSIGHTS_PATH = ROOT / "insights.json"
CACHE_PATH = ROOT / ".feed_cache.json"
PENDING_PATH = ROOT.parent / "pending_analysis.json"
OUT_JS = ROOT / "data.js"

UA = "Mozilla/5.0 (compatible; TheFMTimesBot/1.0; +https://manikblr.github.io/fm-times/)"
EXCLUDED_RE = re.compile(r"\b(china|chinese|beijing|shanghai|shenzhen|japan|japanese|tokyo|osaka)\b", re.I)

# Known paywalled or registration-gated publishers (honestly labeled LOCKED)
LOCKED_PUBLISHERS = (
    "business insider", "financial times", "wall street journal", "wsj", "bloomberg",
    "sifted", "straits times", "pei private equity", "private equity international",
    "australian financial review", "afr", "the australian", "costar", "meed",
    "arabian business", "property week", "estates gazette", "eg radius",
    "commercial observer", "bisnow", "the information", "etprime", "business times",
    "linkedin", "globest", "react news", "the edgesingapore", "the edge malaysia",
    "reuters", "barron's", "economist", "new york times", "forbes", "fortune",
    "construction week middle east", "middle east economy", "agbi", "zawya projects",
    "real estate capital", "green street", "pitchbook", "nikkei",
)

FEEDS = [
    # NORTH AMERICA
    ("na_dive", "Facilities Dive", "na", "NORTH AMERICA", "https://www.facilitiesdive.com/feeds/news/"),
    ("na_fmlink", "FMLink", "na", "NORTH AMERICA", "https://fmlink.com/feed/"),
    ("na_ai", "North America FM AI Wire", "na", "NORTH AMERICA", "https://news.google.com/rss/search?q=(%22facilities+management%22+OR+%22field+service%22+OR+CMMS)+AI+(US+OR+Canada+OR+ServiceChannel+OR+Corrigo+OR+MaintainX)+-China+-Japan&hl=en-US&gl=US&ceid=US:en"),
    ("na_ops", "North America Trades Wire", "na", "NORTH AMERICA", "https://news.google.com/rss/search?q=(%22facilities+management%22+OR+%22commercial+HVAC%22)+(Canada+OR+technician+OR+maintenance+OR+contractor)+-China+-Japan&hl=en-CA&gl=CA&ceid=CA:en"),

    # MIDDLE EAST (GCC)
    ("me_fm", "Middle East FM Wire", "me", "MIDDLE EAST", "https://news.google.com/rss/search?q=%22facilities+management%22+(Dubai+OR+UAE+OR+%22Saudi+Arabia%22+OR+Riyadh+OR+Qatar+OR+GCC+OR+%22Middle+East%22)+-China+-Japan&hl=en-US&gl=AE&ceid=AE:en"),
    ("me_tech", "GCC PropTech & Cooling Wire", "me", "MIDDLE EAST", "https://news.google.com/rss/search?q=(proptech+OR+%22district+cooling%22+OR+%22smart+building%22+OR+HVAC)+(Dubai+OR+UAE+OR+Saudi+OR+Riyadh+OR+Qatar)+-China+-Japan&hl=en-US&gl=AE&ceid=AE:en"),
    ("me_ops", "GCC CRE & IFM Wire", "me", "MIDDLE EAST", "https://news.google.com/rss/search?q=(%22facility+management%22+OR+IFM+OR+CAFM)+(UAE+OR+Dubai+OR+Saudi+OR+Oman+OR+Bahrain+OR+Doha)+-China+-Japan&hl=en-US&gl=AE&ceid=AE:en"),

    # AUSTRALIA & NEW ZEALAND
    ("au_fm", "Australia FM Wire", "au", "AUSTRALIA", "https://news.google.com/rss/search?q=%22facilities+management%22+OR+%22facility+management%22+(Australia+OR+%22New+Zealand%22+OR+Sydney+OR+Melbourne+OR+Brisbane)+-China+-Japan&hl=en-AU&gl=AU&ceid=AU:en"),
    ("au_tech", "ANZ PropTech & AI Wire", "au", "AUSTRALIA", "https://news.google.com/rss/search?q=(proptech+OR+%22smart+building%22+OR+HVAC+OR+CMMS)+(Australia+OR+%22New+Zealand%22+OR+Kiwi+OR+ASX)+-China+-Japan&hl=en-AU&gl=AU&ceid=AU:en"),
    ("au_ops", "ANZ Commercial Ops Wire", "au", "AUSTRALIA", "https://news.google.com/rss/search?q=(%22building+management%22+OR+%22commercial+property%22+maintenance)+(Australia+OR+Sydney+OR+Melbourne+OR+Auckland)+-China+-Japan&hl=en-AU&gl=AU&ceid=AU:en"),

    # SOUTH EAST ASIA
    ("sea_fm", "SEA FM Wire", "sea", "SOUTH EAST ASIA", "https://news.google.com/rss/search?q=%22facilities+management%22+OR+%22facility+management%22+(Singapore+OR+Malaysia+OR+Philippines+OR+Manila+OR+%22Kuala+Lumpur%22+OR+ASEAN)+-China+-Japan&hl=en-SG&gl=SG&ceid=SG:en"),
    ("sea_tech", "SEA Smart Building & AI Wire", "sea", "SOUTH EAST ASIA", "https://news.google.com/rss/search?q=(proptech+OR+%22smart+building%22+OR+%22data+centre%22+cooling+OR+HVAC)+(Singapore+OR+Malaysia+OR+Johor+OR+Philippines)+-China+-Japan&hl=en-SG&gl=SG&ceid=SG:en"),
    ("sea_ops", "SEA CRE & Ops Wire", "sea", "SOUTH EAST ASIA", "https://news.google.com/rss/search?q=(%22building+maintenance%22+OR+%22integrated+facilities%22+OR+JLL+OR+CBRE)+(Singapore+OR+Malaysia+OR+Philippines+OR+Indonesia)+-China+-Japan&hl=en-SG&gl=SG&ceid=SG:en"),

    # UK & EUROPE (EN)
    ("eu_uk", "UK & Ireland FM Wire", "eu", "UK & EUROPE", "https://news.google.com/rss/search?q=%22facilities+management%22+OR+%22facility+management%22+(UK+OR+London+OR+Ireland+OR+Mitie+OR+ISS+OR+Sodexo)+-China+-Japan&hl=en-GB&gl=GB&ceid=GB:en"),
    ("eu_esg", "Europe (EN) ESG & PropTech Wire", "eu", "UK & EUROPE", "https://news.google.com/rss/search?q=(%22facilities+management%22+OR+proptech)+(Europe+OR+UK+OR+Netherlands+OR+Nordics)+(AI+OR+ESG+OR+energy+OR+funding)+-China+-Japan&hl=en-GB&gl=GB&ceid=GB:en"),

    # INDIA
    ("in_fm", "India FM & CRE Wire", "in", "INDIA", "https://news.google.com/rss/search?q=(%22facilities+management%22+OR+%22facility+management%22+OR+proptech)+(India+OR+Bengaluru+OR+Mumbai+OR+Delhi+OR+Hyderabad)+-China+-Japan&hl=en-IN&gl=IN&ceid=IN:en"),
    ("in_tech", "India Building Tech Wire", "in", "INDIA", "https://news.google.com/rss/search?q=(%22smart+building%22+OR+CMMS+OR+HVAC+OR+IFM)+India+(AI+OR+commercial+OR+startup)+-China+-Japan&hl=en-IN&gl=IN&ceid=IN:en"),
]

REGION_ORDER = [
    ("all", "All Regions"),
    ("na", "North America"),
    ("me", "Middle East"),
    ("au", "Australia"),
    ("sea", "South East Asia"),
    ("eu", "UK & Europe"),
    ("in", "India"),
]


def story_id(title: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()[:80]
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:10]


def classify_access(publisher: str, url: str) -> str:
    hay = (publisher + " " + url).lower()
    for p in LOCKED_PUBLISHERS:
        if p in hay:
            return "locked"
    return "open"


def fallback_signal(title: str, summary: str) -> str:
    t = (title + " " + summary).lower()
    if re.search(r"\b(rais|fund|series [a-e]|acquir|take-private|million|billion|\$[0-9]|invest|m&a|ipo|deal|buyout|valuation)\b", t):
        return "MONEY"
    if re.search(r"\b(shortage|risk|audit|fail|loss|crisis|delay|prohibit|warn|challenge|threat|defer|rust|penalty)\b", t):
        return "HEADWIND"
    if re.search(r"\b(accelerat|boom|growth|record|expand|rise|demand|priority|transition|renewable|net-zero)\b", t):
        return "TAILWIND"
    if re.search(r"\b(launch|deploy|partner|mou|remodel|renovat|retrofit|open|rollout|sign|award|contract|install)\b", t):
        return "ACTION"
    return "ATTENTION"


def fallback_insight(title: str, summary: str, publisher: str) -> str:
    # Deterministic ~100-char fallback if Antigravity hasn't analyzed this new story yet
    if summary and not summary.startswith("Reported by "):
        s = re.split(r"(?<=[.!?])\s+", summary)[0].strip()
        if len(s) > 105:
            s = s[:102].rsplit(" ", 1)[0].rstrip(",;:") + "…"
        return s
    # Distill title cleanly
    return f"Signal via {publisher} — click to inspect source & wire context."


def fetch_xml(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def clean_text(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    txt = re.sub(r"\s*The post .*$", "", txt)
    return txt.strip()


def fmt_date(pub_raw: str) -> tuple[str, float]:
    if not pub_raw:
        return ("", 0.0)
    try:
        dt = email.utils.parsedate_to_datetime(pub_raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (dt.strftime("%b %-d, %Y"), dt.timestamp())
    except Exception:
        return (pub_raw[:16], 0.0)


def clean_source(src: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", src or "").rstrip("/")


def parse_rss(xml_text: str, default_source: str, region_id: str, region_label: str, limit: int = 12) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    seen = set()
    for it in root.findall(".//item"):
        title = clean_text(it.findtext("title"))
        url = (it.findtext("link") or "").strip()
        pub_str, ts = fmt_date((it.findtext("pubDate") or "").strip())
        src_el = it.find("source")
        source = clean_source(src_el.text.strip() if (src_el is not None and src_el.text) else default_source)

        if " - " in title and (
            title.rsplit(" - ", 1)[1].lower() in source.lower()
            or (len(title.rsplit(" - ", 1)[1]) < 45 and "news.google.com" in url)
        ):
            title = title.rsplit(" - ", 1)[0].strip()

        desc = clean_text(it.findtext("description"))
        if "news.google.com" in url and desc.lower().startswith(title[:28].lower()):
            desc = f"Reported by {source}" + (f" on {pub_str}." if pub_str else ".")
        elif len(desc) > 260:
            desc = desc[:257].rsplit(" ", 1)[0] + "…"

        if EXCLUDED_RE.search(title) or EXCLUDED_RE.search(desc):
            continue

        key = title.lower()[:55]
        if not title or not url.startswith("http") or key in seen:
            continue
        seen.add(key)
        sid = story_id(title)
        out.append({
            "id": sid,
            "region_id": region_id,
            "region": region_label,
            "title": title,
            "url": url,
            "summary": desc,
            "source": f"{source} · {pub_str}" if pub_str else source,
            "publisher": source,
            "date": pub_str,
            "access": classify_access(source, url),
            "ts": ts,
        })
        if len(out) >= limit:
            break
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out


def dedupe(items: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for it in sorted(items, key=lambda x: x["ts"], reverse=True):
        k = it["title"].lower()[:52]
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def load_insights() -> dict:
    if INSIGHTS_PATH.exists():
        return json.loads(INSIGHTS_PATH.read_text(encoding="utf-8"))
    return {"pulses": {}, "stories": {}}


def enrich(it: dict, insights_map: dict) -> dict:
    ins = insights_map.get(it["id"], {})
    sig = ins.get("signal") or fallback_signal(it["title"], it["summary"])
    short = ins.get("insight") or fallback_insight(it["title"], it["summary"], it["publisher"])
    bullets = ins.get("bullets") or [
        f"Region & Wire: {it['region']} via {it['publisher']}" + (f" ({it['date']})" if it["date"] else ""),
        f"Source excerpt: {it['summary']}",
        "Run local fm-radar in Antigravity to synthesize deeper operator takeaways for newly arrived wire items.",
    ]
    return {
        "id": it["id"],
        "region": it["region"],
        "signal": sig,
        "access": it["access"],
        "kicker": it["region"],
        "title": it["title"],
        "insight": short,
        "summary": it["summary"],
        "bullets": bullets,
        "source": it["source"],
        "publisher": it["publisher"],
        "url": it["url"],
        "analyzed": bool(ins),
    }


def build_edition(rid: str, label: str, pool: list[dict], by_region: dict[str, list[dict]], is_all: bool, editorial: dict, insights: dict, featured_collector: dict) -> dict:
    used: set[str] = set()
    imap = insights.get("stories", {})

    def take(src_list: list[dict], n: int = 1) -> list[dict]:
        res = []
        for it in src_list:
            k = it["title"].lower()[:50]
            if k not in used:
                used.add(k)
                featured_collector[it["id"]] = it
                res.append(enrich(it, imap))
                if len(res) >= n:
                    break
        return res

    def fill(primary: list[dict], n: int) -> list[dict]:
        got = take(primary, n)
        if len(got) < n:
            got += take(pool, n - len(got))
        return got

    ai_re = re.compile(r"\b(ai|artificial intelligence|startup|funding|series|acquir|proptech|smart|iot|robot|agent|software|cmms|digital|cooling|data cent)\b", re.I)
    ai_pool = [it for it in pool if ai_re.search(it["title"] + " " + it["summary"])]
    ops_pool = [it for it in pool if not ai_re.search(it["title"])]

    if is_all:
        lead = fill(ai_pool, 1)[0]
        wn_items = []
        for r in ("me", "au", "sea", "eu", "in", "na"):
            if len(wn_items) < 5:
                wn_items += take(by_region.get(r, []), 1)
        if len(wn_items) < 5:
            wn_items += fill(pool, 5 - len(wn_items))
        center_list = take(by_region.get("na", []), 1) + take(by_region.get("me", []), 1)
        if len(center_list) < 2:
            center_list += fill(pool, 2 - len(center_list))
        right_list = (
            take(by_region.get("au", []), 1)
            + take(by_region.get("sea", []), 1)
            + take(by_region.get("eu", []), 1)
            + take(by_region.get("in", []), 1)
        )
        if len(right_list) < 4:
            right_list += fill(pool, 4 - len(right_list))
    else:
        lead = fill(pool, 1)[0]
        wn_items = fill(pool, 5)
        center_list = fill(pool, 2)
        right_list = fill(pool, 4)

    p1 = {
        "leftHeader": f"BRIEFINGS · {label.upper()}",
        "whatsNews": wn_items,
        "centerHeader": f"LEAD SIGNAL · {label.upper()}",
        "lead": lead,
        "centerList": center_list,
        "rightHeader": "REGIONAL & ENTERPRISE SIGNALS" if is_all else f"{label.upper()} · BUILDINGS & OPS",
        "rightList": right_list,
    }

    st_lead = fill(ai_pool, 1)[0]
    p2_col2 = fill(ai_pool, 2)
    p2_col3 = fill(ai_pool, 2)
    yc_raw = fill(ai_pool, 4)
    p2 = {
        "title": "AI, Capital & Startups",
        "subtitle": f"{label} · where money and technical attention are moving",
        "lead": st_lead,
        "col2": p2_col2,
        "col3": p2_col3,
        "ycWatch": yc_raw,
    }

    ch_lead = fill(ops_pool or pool, 1)[0]
    ch_two = fill(ops_pool or pool, 2)
    ch_side = fill(pool, 3)
    ch_grid3 = fill(pool, 3)
    p3 = {
        "title": "Field & Operator Pulse",
        "subtitle": f"{label} · tailwinds, headwinds & what operators are doing",
        "lead": ch_lead,
        "twoSub": ch_two,
        "side": ch_side,
        "grid3": ch_grid3,
    }

    hero_item = (take(by_region.get("me", []), 1) or take(pool, 1) or [lead])[0] if is_all else (fill(pool, 1) or [lead])[0]
    reg_cards = []
    for r in ("me", "au", "sea", "na"):
        picks = by_region.get(r, [])
        if picks:
            featured_collector[picks[0]["id"]] = picks[0]
            reg_cards.append(enrich(picks[0], imap))
    p4 = {
        "title": "Regional Desks & Thesis",
        "subtitle": "North America · Middle East (GCC) · Australia · South East Asia · UK & Europe · India",
        "hero": hero_item,
        "thesis": editorial["thesis"],
        "regions": reg_cards,
    }

    default_pulse = {
        "money": "Capital clustering in ops automation, PE take-privates, and AI-enabled FM platforms.",
        "tailwinds": "Data-center cooling, multi-site remodels, and mandatory carbon/energy retrofits.",
        "headwinds": "Skilled trade shortages, deferred maintenance backlogs, and dirty asset registers.",
        "action": "Operators shifting from passive CMMS dashboards to approval-gated execution workflows.",
    }
    pulse = insights.get("pulses", {}).get(rid) or insights.get("pulses", {}).get("all") or default_pulse

    return {"pulse": pulse, "p1": p1, "p2": p2, "p3": p3, "p4": p4}


def collect_feeds() -> dict:
    by_region: dict[str, list[dict]] = {rid: [] for rid, _ in REGION_ORDER if rid != "all"}
    for key, label, rid, rlabel, url in FEEDS:
        try:
            items = parse_rss(fetch_xml(url), label, rid, rlabel, limit=12)
            by_region[rid].extend(items)
            print(f"OK   {len(items):2d} items | {rlabel:16s} | {label}")
        except Exception as e:
            print(f"WARN  0 items | {rlabel:16s} | {label} -> {e}")

    for rid in list(by_region.keys()):
        by_region[rid] = dedupe(by_region[rid])

    now = datetime.now(timezone.utc)
    payload = {
        "fetched_at": now.isoformat(),
        "day": now.strftime("%a, %b %-d, %Y"),
        "updated": now.strftime("%b %-d, %H:%M UTC"),
        "by_region": by_region,
    }
    CACHE_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "--all"
    editorial = json.loads(EDITORIAL_PATH.read_text(encoding="utf-8"))
    insights = load_insights()

    if mode == "--build" and CACHE_PATH.exists():
        cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    else:
        cached = collect_feeds()

    by_region = cached["by_region"]
    all_items = dedupe([it for lst in by_region.values() for it in lst])
    total_real = len(all_items)
    if total_real < 15:
        print(f"ABORT: Only {total_real} live RSS items fetched; keeping previous data.js.")
        return 1

    featured_collector: dict[str, dict] = {}
    filters = []
    editions = {}
    for rid, rname in REGION_ORDER:
        pool = all_items if rid == "all" else by_region.get(rid, [])
        if not pool:
            pool = all_items
        open_cnt = sum(1 for it in pool if it["access"] == "open")
        filters.append({"id": rid, "label": rname, "count": len(pool), "openCount": open_cnt})
        editions[rid] = build_edition(rid, rname, pool, by_region, rid == "all", editorial, insights, featured_collector)

    data = {
        "masthead": editorial["masthead"],
        "day": cached["day"],
        "edition": "Global English Edition",
        "updated": cached["updated"],
        "colophon": editorial["colophon"],
        "filters": filters,
        "editions": editions,
    }

    OUT_JS.write_text("window.FM_DATA = " + json.dumps(data, indent=2, ensure_ascii=False) + ";\n", encoding="utf-8")

    # Export featured items missing Antigravity insights so local fm-radar can synthesize them fast
    imap = insights.get("stories", {})
    pending = [it for sid, it in featured_collector.items() if sid not in imap]
    PENDING_PATH.write_text(json.dumps({
        "generated_at": cached["fetched_at"],
        "featured_total": len(featured_collector),
        "already_analyzed": len(featured_collector) - len(pending),
        "pending_count": len(pending),
        "pending": pending,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\nWrote {OUT_JS} ({total_real} live stories; {len(featured_collector)} featured, {len(pending)} pending Antigravity insights)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
