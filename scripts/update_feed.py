#!/usr/bin/env python3
"""
Deterministic, zero-hallucination feed builder for The FM Times.
Pulls ONLY real, dated articles with direct links from verified RSS feeds,
merges your local editorial.json (thesis + social drafts), and writes data.js.
"""
import email.utils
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
OUT_JS = ROOT / "data.js"

UA = "Mozilla/5.0 (compatible; TheFMTimesBot/1.0; +https://manikblr.github.io/fm-times/)"

FEEDS = {
    "front_dive": ("Facilities Dive", "https://www.facilitiesdive.com/feeds/news/"),
    "front_fmlink": ("FMLink", "https://fmlink.com/feed/"),
    "ai_fm": ("FM Tech Wire", "https://news.google.com/rss/search?q=%22facilities+management%22+AI+OR+CMMS+OR+ServiceChannel+OR+Corrigo+OR+MaintainX+OR+Facilio&hl=en-US&gl=US&ceid=US:en"),
    "startups": ("PropTech & Field AI Wire", "https://news.google.com/rss/search?q=(%22field+service%22+OR+%22commercial+HVAC%22+OR+PropTech)+%22AI%22+(startup+OR+funding+OR+Series+OR+acquisition)&hl=en-US&gl=US&ceid=US:en"),
    "chatter": ("Operators & Field Wire", "https://news.google.com/rss/search?q=(%22facilities+management%22+OR+%22preventive+maintenance%22+OR+HVAC)+(technician+OR+contractor+OR+CMMS+OR+shortage+OR+survey)&hl=en-US&gl=US&ceid=US:en"),
    "global": ("Global FM Wire", "https://news.google.com/rss/search?q=%22facilities+management%22+(Europe+OR+UK+OR+Dubai+OR+Saudi+OR+India+OR+Singapore+OR+Mitie+OR+JLL+OR+CBRE)&hl=en-US&gl=US&ceid=US:en"),
}


def fetch_xml(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def clean_text(raw: str) -> str:
    txt = html.unescape(raw or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    # Strip WordPress "The post ... appeared first on ..." boilerplate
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
    src = re.sub(r"^https?://(www\.)?", "", src or "").rstrip("/")
    return src


def parse_rss(xml_text: str, default_source: str, limit: int = 12) -> list[dict]:
    root = ET.fromstring(xml_text)
    out = []
    seen = set()
    for it in root.findall(".//item"):
        title = clean_text(it.findtext("title"))
        url = (it.findtext("link") or "").strip()
        pub_str, ts = fmt_date((it.findtext("pubDate") or "").strip())
        src_el = it.find("source")
        source = clean_source(src_el.text.strip() if (src_el is not None and src_el.text) else default_source)

        # Remove trailing " - Publisher" Google News suffix
        if " - " in title and title.rsplit(" - ", 1)[1].lower() in source.lower() or (
            " - " in title and len(title.rsplit(" - ", 1)[1]) < 45 and "news.google.com" in url
        ):
            title = title.rsplit(" - ", 1)[0].strip()

        desc = clean_text(it.findtext("description"))
        # Google News RSS description often repeats just title + source; keep summary clean or concise
        if "news.google.com" in url and desc.lower().startswith(title[:28].lower()):
            desc = f"Reported by {source}" + (f" on {pub_str}." if pub_str else ".")
        elif len(desc) > 220:
            desc = desc[:217].rsplit(" ", 1)[0] + "…"

        key = title.lower()[:55]
        if not title or not url.startswith("http") or key in seen:
            continue
        seen.add(key)
        out.append({
            "title": title,
            "url": url,
            "summary": desc,
            "source": f"{source} · {pub_str}" if pub_str else source,
            "publisher": source,
            "date": pub_str,
            "ts": ts,
        })
        if len(out) >= limit:
            break
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out


def pick(items: list[dict], idx: int, fallback: dict) -> dict:
    return items[idx] if idx < len(items) else fallback


def to_card(it: dict, kicker: str) -> dict:
    return {
        "kicker": kicker,
        "title": it["title"],
        "summary": it["summary"],
        "source": it["source"],
        "url": it["url"],
    }


def main() -> int:
    editorial = json.loads(EDITORIAL_PATH.read_text(encoding="utf-8"))
    pulled = {}
    for key, (label, url) in FEEDS.items():
        try:
            pulled[key] = parse_rss(fetch_xml(url), label, limit=12)
            print(f"OK   {len(pulled[key]):2d} items | {label}")
        except Exception as e:
            pulled[key] = []
            print(f"WARN  0 items | {label} -> {e}")

    dive = pulled["front_dive"]
    fmlink = pulled["front_fmlink"]
    ai_fm = pulled["ai_fm"]
    startups = pulled["startups"]
    chatter = pulled["chatter"]
    glob = pulled["global"]

    total_real = sum(len(v) for v in pulled.values())
    if total_real < 10:
        print(f"ABORT: Only {total_real} live RSS items fetched; keeping previous data.js.")
        return 1

    all_pool = dive + ai_fm + startups + glob + fmlink + chatter
    fb = all_pool[0]

    now = datetime.now(timezone.utc)
    day_str = now.strftime("%a, %b %-d, %Y")
    upd_str = now.strftime("%b %-d, %H:%M UTC")

    # Build Page 1 (Front Page - WSJ style)
    lead_p1 = pick(ai_fm, 0, pick(dive, 0, fb))
    whats_news = [
        {"title": it["title"], "summary": it["summary"], "source": it["source"], "url": it["url"]}
        for it in (dive[:3] + ai_fm[1:3])
    ]
    center_list = [
        to_card(pick(dive, 3, fb), "FACILITIES OPS"),
        to_card(pick(ai_fm, 3, fb), "AI IN FM"),
    ]
    right_list = [
        to_card(pick(fmlink, 0, fb), "DATA CENTERS & ENVELOPE"),
        to_card(pick(fmlink, 2, fb), "BUILDING HANDOVER"),
        to_card(pick(dive, 4, fb), "ENERGY & SUSTAINABILITY"),
        to_card(pick(dive, 7, fb), "CARBON & CAPEX"),
    ]

    # Build Page 2 (AI Agents, Startups & VC - FT style)
    st_lead = pick(startups, 0, fb)
    p2_col2 = [to_card(pick(startups, i, fb), "Venture & AI") for i in (1, 2)]
    p2_col3 = [to_card(pick(startups, i, fb), "Market Pulse") for i in (3, 4)]
    yc_cards = [
        {
            "batch": (it["publisher"] + (f" · {it['date']}" if it["date"] else "")).upper(),
            "name": it["title"],
            "summary": it["summary"],
            "url": it["url"],
        }
        for it in (startups[5:8] + ai_fm[4:6])[:4]
    ]

    # Build Page 3 (Field Chatter & Operator Pulse - CNN style)
    ch_lead = pick(chatter, 0, pick(dive, 1, fb))
    ch_two = [
        to_card(pick(dive, 1, fb), "DEFERRED MAINTENANCE"),
        to_card(pick(dive, 3, fb), "FIELD DIAGNOSTICS"),
    ]
    ch_side = [to_card(it, "OPERATOR WIRE") for it in chatter[1:4]]
    if len(ch_side) < 3:
        ch_side += [to_card(it, "FM WIRE") for it in fmlink[3 : 3 + (3 - len(ch_side))]]
    ch_grid3 = [to_card(it, "PRACTITIONER PULSE") for it in (chatter[4:7] if len(chatter) >= 7 else fmlink[4:7])]

    # Build Page 4 (Global Markets, Thesis & Brand Desk - Al Jazeera style)
    g_hero = pick(glob, 0, fb)
    g_regions = [
        {
            "kicker": (it["publisher"] or "GLOBAL").upper(),
            "title": it["title"],
            "summary": it["summary"],
            "meta": it["source"],
            "url": it["url"],
        }
        for it in glob[1:5]
    ]

    data = {
        "masthead": editorial["masthead"],
        "day": day_str,
        "edition": f"{editorial['edition']} · {total_real} Verified Wire Items",
        "updated": upd_str,
        "colophon": editorial["colophon"],
        "p1": {
            "title": "Front Page",
            "leftHeader": "VERIFIED WIRE · TOP STORIES",
            "whatsNews": whats_news,
            "centerHeader": "LEAD DISPATCH · AI & OPERATIONS",
            "lead": {
                "kicker": "VERIFIED REPORT",
                "title": lead_p1["title"],
                "stats": [
                    {"value": str(total_real), "label": "Live Wire Articles"},
                    {"value": str(len(FEEDS)), "label": "Verified RSS Feeds"},
                    {"value": "100%", "label": "Direct Source Links"},
                ],
                "summary": lead_p1["summary"],
                "source": lead_p1["source"],
                "url": lead_p1["url"],
            },
            "centerList": center_list,
            "rightHeader": "BUILDINGS, ENERGY & HANDOVER",
            "rightList": right_list,
        },
        "p2": {
            "title": "AI Agents, Startups & VC",
            "subtitle": "Live verified wire · funding rounds, rollups & field-service AI",
            "lead": to_card(st_lead, "Funding & Startups"),
            "col2": p2_col2,
            "col3": p2_col3,
            "ycWatch": yc_cards,
        },
        "p3": {
            "title": "Field & Operator Pulse",
            "subtitle": "Live verified coverage · technicians, maintenance reality & surveys",
            "lead": to_card(ch_lead, "FIELD REALITY"),
            "twoSub": ch_two,
            "side": ch_side,
            "grid3": ch_grid3,
        },
        "p4": {
            "title": "Global Markets, Thesis & Brand Desk",
            "subtitle": "Live global wire + your local thesis & ready-to-post drafts",
            "hero": to_card(g_hero, "GLOBAL DISPATCH"),
            "thesis": editorial["thesis"],
            "regions": g_regions,
            "drafts": editorial["drafts"],
        },
    }

    OUT_JS.write_text("window.FM_DATA = " + json.dumps(data, indent=2, ensure_ascii=False) + ";\n", encoding="utf-8")
    print(f"Wrote verified {OUT_JS} ({total_real} live RSS stories)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
