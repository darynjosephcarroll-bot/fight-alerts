#!/usr/bin/env python3
"""Build events.json: upcoming UFC, RIZIN, BKFC and RAF events from Wikipedia.

Standard library only, so it runs as-is in a GitHub Action.

Politeness toward Wikimedia:
  * Uses the MediaWiki API (action=query, revisions) and asks for many pages
    in ONE request. A normal run makes 2 requests: the list pages, then the
    individual UFC/RAF event pages that the lists link to.
  * Sends a descriptive User-Agent with a contact URL (the project repo).
  * `--cache` reuses responses saved in .cache/ (for development), so
    re-running while tweaking the parser hits Wikipedia zero times.

Start times: Wikipedia has none, so each event gets a TYPICAL prelim and
main-card start for its promotion and region, flagged "approx": true.
Sources for those times are in the comments next to TIME_RULES below.

Usage:
  python3 fetch.py            # live fetch, writes events.json
  python3 fetch.py --cache    # reuse .cache/ responses if present
"""

import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

API = "https://en.wikipedia.org/w/api.php"
WIKI = "https://en.wikipedia.org/wiki/"
USER_AGENT = ("fight-alerts/0.1 (personal fight-schedule app; "
              "https://github.com/darynjosephcarroll-bot/fight-alerts) python-urllib")
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, ".cache")
OUT = os.path.join(HERE, "events.json")
CORRECTIONS = os.path.join(HERE, "corrections.json")

UTC = dt.timezone.utc
ET = "America/New_York"

# ---------------------------------------------------------------------------
# Typical start times (local wall-clock time at a time zone), checked Dec 12, 2026.
#
# UFC (Paramount+ era, 2026+). Sources: ufc.com/events and ufc.com/event/ufc-335,
#   paramountplus.com "UFC schedule 2026" (updated Dec 7, 2026):
#   - Numbered events in North America: early prelims 5 PM ET, prelims 7 PM ET,
#     main card 9 PM ET (UFC 335). Decision (Dec 12, 2026): numbered events use
#     EARLY prelims (5 PM ET) as the prelim time, because some numbered cards
#     (UFC 336 Toronto) list regular prelims at 5 PM; a 4 PM alert is never late.
#   - Fight Nights in North America: prelims 5 PM ET, main card 8 PM ET
#     (Dallas Jan 16, Toronto Jan 30, 2027 listings; some Apex cards run 7/9).
#   - Australia: prelims 5 PM ET / main 8 PM ET Saturday, which is Sunday
#     morning in Sydney (Sydney Feb 2027 listing). Wikipedia dates Australian
#     events by the LOCAL date, so the rule is written in Sydney time.
#   - UK / Europe / Middle East / Asia: no upcoming listing to check; these are
#     estimates from past UFC cards (London ~5 PM / 8 PM local, mainland
#     Europe ~6 PM / 9 PM local, Abu Dhabi main card ~10 PM local per UFC 333
#     "2:00 PM EDT", Asia ~6 PM / 9 PM local). Unverified.
# BKFC. Source: bkfc.com/events (Dec 12, 2026) lists ONE start time per event,
#   shown in ET: Miami/Philadelphia 7 PM, Palm Desert 9 PM (= 6 PM Pacific),
#   Sheffield UK 2 PM (= 7 PM UK), Bahamas cruise 9 PM. No prelim split
#   published, so prelims = that listed start (main card estimated +2 h).
# RAF. Source: realamericanfreestyle.com (Dec 12, 2026): RAF 16 at 8 PM EST,
#   "watch live exclusively on Fox Nation". No prelims segment mentioned, so
#   prelims = event start.
# RIZIN. Source: jp.rizinff.com event pages (2026): RIZIN 53/54/55 start
#   14:00 JST; Super RIZIN 6 (NYE) start 13:00 JST (tentative); rizin.tv
#   "DEC 31, 2026, 1:00 PM JST". Prelims = opening-fight start.
#
# Each rule: (zone, prelim "HH:MM", main "HH:MM", day_offset). day_offset
# shifts the wall-clock date from the Wikipedia date (unused today, kept for
# venues whose Wikipedia date is not the local show date).
# ---------------------------------------------------------------------------
UFC_RULES = {
    "na_numbered": (ET, "17:00", "21:00", 0),  # early prelims
    "na_fightnight": (ET, "17:00", "20:00", 0),
    "australia": ("Australia/Sydney", "09:00", "12:00", 0),
    "uk": ("Europe/London", "17:00", "20:00", 0),
    "europe": ("Europe/Paris", "18:00", "21:00", 0),
    "gulf": ("Asia/Dubai", "20:00", "22:00", 0),
    "asia": ("Asia/Shanghai", "18:00", "21:00", 0),
}
BKFC_RULES = {
    "us_east": (ET, "19:00", "21:00", 0),
    "us_west": ("America/Los_Angeles", "18:00", "20:00", 0),
    "uk": ("Europe/London", "19:00", "21:00", 0),
    "europe": ("Europe/Paris", "19:00", "21:00", 0),
    "australia": ("Australia/Sydney", "19:00", "21:00", 0),
}
RAF_RULE = (ET, "20:00", "20:00", 0)
RIZIN_RULES = {
    "regular": ("Asia/Tokyo", "14:00", "16:00", 0),
    "super": ("Asia/Tokyo", "13:00", "15:00", 0),  # big NYE / Super RIZIN shows
}

WEST_US = ("California", "Nevada", "Arizona", "Oregon", "Washington", "Utah",
           "Idaho", "Las Vegas", "Palm Desert", "Fresno")
EUROPE = ("France", "Paris", "Germany", "Spain", "Italy", "Netherlands",
          "Poland", "Serbia", "Belgrade", "Czech", "Prague", "Sweden",
          "Stockholm", "Portugal", "Belgium", "Switzerland", "Austria",
          "Croatia", "Hungary", "Ireland", "Dublin")
UK = ("England", "Scotland", "Wales", "United Kingdom", "U.K.", "London",
      "Manchester", "Sheffield", "Glasgow", "Cardiff", "Birmingham", "Newcastle",
      "Liverpool", "Leeds", "Nottingham", "Belfast")
GULF = ("Abu Dhabi", "United Arab Emirates", "UAE", "Dubai", "Saudi", "Riyadh",
        "Qatar", "Doha", "Kuwait", "Bahrain")
ASIA = ("China", "Macau", "Shanghai", "Singapore", "Japan", "Tokyo",
        "Korea", "Seoul", "Philippines", "Manila", "Thailand", "Bangkok")
OCEANIA = ("Australia", "Sydney", "Melbourne", "Perth", "Brisbane", "Adelaide",
           "New Zealand", "Auckland")


def _has(loc, words):
    return any(w.lower() in loc.lower() for w in words)


def time_rule(promotion, name, location):
    loc = location or ""
    if promotion == "UFC":
        if _has(loc, OCEANIA):
            return UFC_RULES["australia"]
        if _has(loc, UK):
            return UFC_RULES["uk"]
        if _has(loc, EUROPE):
            return UFC_RULES["europe"]
        if _has(loc, GULF):
            return UFC_RULES["gulf"]
        if _has(loc, ASIA):
            return UFC_RULES["asia"]
        if re.match(r"UFC \d+\b", name):
            return UFC_RULES["na_numbered"]
        return UFC_RULES["na_fightnight"]
    if promotion == "BKFC":
        if _has(loc, UK):
            return BKFC_RULES["uk"]
        if _has(loc, EUROPE):
            return BKFC_RULES["europe"]
        if _has(loc, OCEANIA):
            return BKFC_RULES["australia"]
        if _has(loc, WEST_US):
            return BKFC_RULES["us_west"]
        return BKFC_RULES["us_east"]
    if promotion == "RAF":
        return RAF_RULE
    if promotion == "RIZIN":
        return RIZIN_RULES["super" if "super" in name.lower() else "regular"]
    raise ValueError(promotion)


def to_utc(date, zone, hhmm, day_offset=0):
    h, m = map(int, hhmm.split(":"))
    d = date + dt.timedelta(days=day_offset)
    local = dt.datetime(d.year, d.month, d.day, h, m, tzinfo=ZoneInfo(zone))
    return local.astimezone(UTC)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Wikipedia API (batched, cached)
# ---------------------------------------------------------------------------
_last_request = [0.0]


def fetch_pages(titles, use_cache):
    """Return {requested_title: (resolved_title, wikitext or None)} in ONE request."""
    titles = list(dict.fromkeys(titles))
    if not titles:
        return {}
    params = {
        "action": "query", "prop": "revisions", "rvprop": "content",
        "rvslots": "main", "titles": "|".join(titles), "redirects": 1,
        "format": "json", "formatversion": 2, "maxlag": 5,
    }
    key = hashlib.sha1("|".join(sorted(titles)).encode()).hexdigest()[:16]
    path = os.path.join(CACHE_DIR, "api-%s.json" % key)
    if use_cache and os.path.exists(path):
        with open(path) as f:
            data = json.load(f)
    else:
        wait = 2 - (time.time() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(API + "?" + urllib.parse.urlencode(params),
                                     headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        _last_request[0] = time.time()
        if "error" in data:
            raise RuntimeError("Wikipedia API error: %s" % data["error"])
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(path, "w") as f:
            json.dump(data, f)
    q = data.get("query", {})
    alias = {}
    for k in ("normalized", "redirects"):
        for x in q.get(k, []):
            alias[x["from"]] = x["to"]
    pages = {}
    for p in q.get("pages", []):
        text = None
        if not p.get("missing") and p.get("revisions"):
            text = p["revisions"][0]["slots"]["main"]["content"]
        pages[p["title"]] = text
    out = {}
    for t in titles:
        r = t
        while r in alias:
            r = alias[r]
        out[t] = (r, pages.get(r))
    return out


# ---------------------------------------------------------------------------
# Wikitext helpers
# ---------------------------------------------------------------------------
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
     "nov", "dec"], 1)}


def split_top(s, sep="|"):
    """Split on sep, ignoring separators inside {{ }} and [[ ]]."""
    parts, depth, cur, i = [], 0, [], 0
    while i < len(s):
        two = s[i:i + 2]
        if two in ("{{", "[["):
            depth += 1
            cur.append(two)
            i += 2
            continue
        if two in ("}}", "]]"):
            depth = max(0, depth - 1)
            cur.append(two)
            i += 2
            continue
        if s[i] == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(s[i])
        i += 1
    parts.append("".join(cur))
    return parts


def templates(text, name):
    """Yield (start, inner) for each {{name ...}} template, braces matched."""
    pat = re.compile(r"\{\{\s*" + re.escape(name) + r"\s*(?=[|}\n])", re.I)
    for m in pat.finditer(text):
        depth, i = 0, m.start()
        while i < len(text):
            if text.startswith("{{", i):
                depth += 1
                i += 2
            elif text.startswith("}}", i):
                depth -= 1
                i += 2
                if depth == 0:
                    yield m.start(), text[m.start() + 2:i - 2]
                    break
            else:
                i += 1


def parse_date(s):
    """Parse {{dts|...}}, {{start date|...}} or 'January 23, 2027'."""
    if not s:
        return None
    m = re.search(r"\{\{\s*(?:dts|start date|date)\s*\|([^}]*)\}\}", s, re.I)
    if m:
        bits = [b.strip() for b in m.group(1).split("|") if "=" not in b]
        bits = [b for b in bits if b]
        if len(bits) >= 3:
            y, mo, d = bits[:3]
            try:
                mo = int(mo) if mo.isdigit() else MONTHS[mo[:3].lower()]
                return dt.date(int(y), mo, int(d))
            except (KeyError, ValueError):
                return None
    s = strip(s)
    m = re.search(r"([A-Z][a-z]+)\s+(\d{1,2}),\s*(\d{4})", s)
    if m and m.group(1)[:3].lower() in MONTHS:
        return dt.date(int(m.group(3)), MONTHS[m.group(1)[:3].lower()],
                       int(m.group(2)))
    m = re.search(r"(\d{1,2})\s+([A-Z][a-z]+)\s+(\d{4})", s)
    if m and m.group(2)[:3].lower() in MONTHS:
        return dt.date(int(m.group(3)), MONTHS[m.group(2)[:3].lower()],
                       int(m.group(1)))
    return None


def strip(s):
    """Wikitext -> plain text (good enough for names, venues, cities)."""
    if s is None:
        return ""
    s = re.sub(r"<ref[^>]*/>", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<br\s*/?>", " ", s)
    s = re.sub(r"<[^>]+>", "", s)
    # Templates: drop flags/refs, keep the visible text of a few common ones.
    for _ in range(3):
        s = re.sub(r"\{\{\s*(?:flagicon|flagcountry|flag|in lang|efn|refn|"
                   r"citation needed|cn|small|nowrap)\s*\|?[^{}]*\}\}",
                   lambda m: _keep_visible(m.group(0)), s, flags=re.I)
        s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", s)
    s = re.sub(r"'{2,}", "", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", s).strip(" ,")


def _keep_visible(t):
    inner = t[2:-2].split("|")
    name = inner[0].strip().lower()
    if name in ("small", "nowrap") and len(inner) > 1:
        return inner[1]
    return ""


def link_target(cell):
    m = re.search(r"\[\[([^\]|#]+)(?:\|[^\]]*)?\]\]", cell)
    return m.group(1).strip() if m else None


def section(text, heading):
    """Return the body under a heading (any level) up to the next heading of
    the same or higher level."""
    m = re.search(r"^(=+)\s*" + re.escape(heading) + r"\s*\1\s*$", text,
                  re.M | re.I)
    if not m:
        return ""
    level = len(m.group(1))
    rest = text[m.end():]
    n = re.search(r"^={1,%d}[^=].*?=+\s*$" % level, rest, re.M)
    return rest[:n.start()] if n else rest


def level2_sections(text):
    """[(heading, body)] for every == level-2 == section."""
    parts = re.split(r"^==([^=].*?)==\s*$", text, flags=re.M)
    return [(parts[i].strip(), parts[i + 1]) for i in range(1, len(parts) - 1, 2)]


def table_rows(text):
    """Parse the first wikitable in text into rows of raw cell strings,
    expanding rowspan so each row has every column."""
    start = text.find("{|")
    if start < 0:
        return []
    end = text.find("\n|}", start)
    body = text[start:end if end > 0 else len(text)]
    rows, spans = [], {}
    for chunk in re.split(r"\n\|-[^\n]*", body)[1:]:
        cells = []
        for line in chunk.split("\n"):
            if line.startswith("!"):
                cells = None
                break
            if line.startswith("|") and not line.startswith("|}"):
                for c in re.split(r"\|\|", line[1:]):
                    cells.append(c)
            elif cells and line.strip():
                cells[-1] += "\n" + line  # continuation line
        if not cells:
            continue
        row, col, it = [], 0, iter(cells)
        while True:
            if col in spans and spans[col][0] > 0:
                row.append(spans[col][1])
                spans[col][0] -= 1
                col += 1
                continue
            try:
                c = next(it)
            except StopIteration:
                break
            attrs, val = _cell_attrs(c)
            m = re.search(r"rowspan\s*=\s*\"?(\d+)", attrs)
            if m and int(m.group(1)) > 1:
                spans[col] = [int(m.group(1)) - 1, val]
            row.append(val)
            col += 1
        rows.append(row)
    return rows


def _cell_attrs(c):
    """'rowspan=2|value' -> ('rowspan=2', 'value'); ignore pipes in links."""
    parts = split_top(c)
    if len(parts) > 1 and re.search(r"(rowspan|colspan|align|style|scope|class)"
                                    r"\s*=", parts[0]):
        return parts[0], "|".join(parts[1:])
    return "", c


def infobox(text):
    for _, inner in templates(text, "Infobox MMA event"):
        fields = {}
        for p in split_top(inner)[1:]:
            if "=" in p:
                k, v = p.split("=", 1)
                fields[k.strip().lower()] = v.strip()
        return fields
    return None


def parse_card(text):
    """Fight card from {{MMAevent bout}} templates or a plain wikitable."""
    fights = []
    seg = None
    marks = [(s, "card", i) for s, i in templates(text, "MMAevent card")]
    marks += [(s, "bout", i) for s, i in templates(text, "MMAevent bout")]
    for _, kind, inner in sorted(marks, key=lambda x: x[0]):
        p = split_top(inner)
        if kind == "card":
            seg = strip(p[1]) if len(p) > 1 else None
            continue
        p += [""] * 9
        a, b = strip(p[2]), strip(p[4])
        if not a or not b:
            continue
        fights.append(_fight(strip(p[1]), a, b, strip(p[8]), seg))
    if fights:
        return fights
    # Plain table (BKFC style): weight | A | vs. | B | method | round | time | notes
    seg = None
    for row in table_rows(text):
        cells = [strip(c) for c in row]
        if len(cells) == 1 and cells[0]:
            seg = cells[0]
            continue
        if len(cells) >= 4 and cells[2].lower().startswith(("vs", "def")):
            notes = cells[7] if len(cells) > 7 else ""
            fights.append(_fight(cells[0], cells[1], cells[3], notes, seg))
    return fights


def _fight(weight, a, b, notes, seg):
    a = re.sub(r"\s*\(c\)", "", a).strip()
    b = re.sub(r"\s*\(c\)", "", b).strip()
    title = bool(re.search(r"\bfor the\b.*championship", notes, re.I)) or \
        "grand prix final" in notes.lower()
    f = {"weight": weight, "a": a, "b": b, "title": title}
    if seg:
        f["segment"] = seg
    if notes:
        f["notes"] = notes
    return f


def main_event_from_name(name):
    if ":" in name and " vs" in name:
        return name.split(":", 1)[1].strip()
    return None


# ---------------------------------------------------------------------------
# Per-promotion readers. Each returns a list of partial event dicts with
# name, date, venue, location, source, and optionally page (to fetch) or card.
# ---------------------------------------------------------------------------
def read_list_table(text, heading, source_title, has_number_col=False):
    """UFC/RAF 'Scheduled events' table -> events (needs Event, Date, Venue, Location)."""
    body = section(text, heading)
    out = []
    for row in table_rows(body):
        if has_number_col:
            row = row[1:]
        if len(row) < 4:
            continue
        ev, date, venue, loc = row[:4]
        d = parse_date(date)
        if not d:
            continue
        out.append({"name": strip(ev), "date": d, "venue": strip(venue),
                    "location": strip(loc), "page": link_target(ev),
                    "source": WIKI + source_title.replace(" ", "_")})
    return out


def read_year_page(text, source_title):
    """'YYYY in BKFC/RIZIN': each event has its own == section == with an
    Infobox MMA event and a fight card. Also returns the list-table rows so
    events with no section yet are not missed."""
    out, seen = [], set()
    url = WIKI + source_title.replace(" ", "_")
    for heading, body in level2_sections(text):
        box = infobox(body)
        if not box:
            continue
        d = parse_date(box.get("date", ""))
        if not d:
            continue
        name = strip(box.get("name") or heading)
        heading_name = strip(heading)
        card = parse_card(section(body, "Fight card") or
                          section(body, "Results") or body)
        out.append({"name": heading_name or name, "full_name": name, "date": d,
                    "venue": strip(box.get("venue", "")),
                    "location": strip(box.get("city", "")), "card": card,
                    "source": url + "#" + heading.replace(" ", "_")})
        seen.add((heading_name.lower(), d))
    # Table rows that have no section (BKFC's table is incomplete and vice versa).
    for heading in ("List of events", "Scheduled events", "Events list",
                    "Event list", "List of events in 2026", "Events"):
        body = section(text, heading)
        if not body:
            continue
        for row in table_rows(body):
            cells = row[1:] if row and strip(row[0]).isdigit() else row
            if len(cells) < 4:
                continue
            d = parse_date(cells[1])
            nm = strip(cells[0])
            if not d or not nm:
                continue
            if any(nm.lower() == s[0] or nm.lower() in s[0] or s[0] in nm.lower()
                   for s in seen if abs((s[1] - d).days) <= 2):
                continue
            out.append({"name": nm, "date": d, "venue": strip(cells[2]),
                        "location": strip(cells[3]), "card": [], "source": url})
            seen.add((nm.lower(), d))
        break
    return out


def event_page_details(text):
    """Infobox + card from an individual event page (UFC 336, RAF 16, ...)."""
    box = infobox(text) or {}
    card = parse_card(section(text, "Fight card") or section(text, "Results")
                      or section(text, "Card") or "")
    return box, card


# ---------------------------------------------------------------------------
# Hand-kept corrections (see the _note in corrections.json)
# ---------------------------------------------------------------------------
def load_corrections():
    try:
        with open(CORRECTIONS) as f:
            return json.load(f)["corrections"]
    except FileNotFoundError:
        return []


def apply_corrections(events, corrections):
    """Fix dates, note exact ET times, and add missing cards, in place."""
    for c in corrections:
        good = dt.date.fromisoformat(c["date"])
        prefix = re.compile(re.escape(c["name_starts"]) + r"(?!\w)", re.I)
        hits = [e for e in events
                if e["promotion"] == c["promotion"] and prefix.match(e["name"])]
        if not hits and c.get("add"):
            hits = [dict(c["add"], promotion=c["promotion"], date=good, card=[])]
            events.extend(hits)
        for e in hits:
            if e["date"].isoformat() == c.get("wrong_date"):
                e["date"] = good
                e["date_corrected"] = True
            if e["date"] == good:
                e["times_et"] = (c.get("start_et"), c.get("main_et"))


# ---------------------------------------------------------------------------
def build(use_cache=False, now=None):
    now = now or dt.datetime.now(UTC)
    year = now.year
    list_titles = {
        "UFC": ["List of UFC events"],
        "RAF": ["Real American Freestyle"],
        "BKFC": ["%d in Bare Knuckle Fighting Championship" % y
                 for y in (year, year + 1)],
        "RIZIN": ["%d in Rizin Fighting Federation" % y for y in (year, year + 1)],
    }
    all_titles = [t for ts in list_titles.values() for t in ts]
    pages = fetch_pages(all_titles, use_cache)
    warnings = []

    events = []
    for promo, titles in list_titles.items():
        found = 0
        for t in titles:
            resolved, text = pages[t]
            if text is None:
                warnings.append("%s: page '%s' does not exist yet" % (promo, t))
                continue
            if promo == "UFC":
                evs = read_list_table(text, "Scheduled events", resolved)
            elif promo == "RAF":
                evs = read_list_table(text, "Scheduled events", resolved,
                                      has_number_col=True)
            else:
                evs = read_year_page(text, resolved)
            for e in evs:
                e["promotion"] = promo
            events.extend(evs)
            found += len(evs)
        if not found:
            warnings.append("%s: no events parsed (page layout changed?)" % promo)

    apply_corrections(events, load_corrections())

    # Add start times, then keep only events that haven't finished yet.
    upcoming = []
    for e in events:
        zone, pre, main, off = time_rule(e["promotion"], e["name"], e["location"])
        e["prelims_utc"] = to_utc(e["date"], zone, pre, off)
        e["main_card_utc"] = to_utc(e["date"], zone, main, off)
        start_et, main_et = e.pop("times_et", (None, None))
        if start_et:
            e["prelims_utc"] = to_utc(e["date"], ET, start_et)
        if main_et:
            e["main_card_utc"] = to_utc(e["date"], ET, main_et)
        # "Today or later": keep until ~8 h after prelims start.
        if e["prelims_utc"] + dt.timedelta(hours=8) >= now:
            upcoming.append(e)

    # Second (and last) request: individual UFC/RAF event pages for the card.
    want = [e["page"] for e in upcoming if e.get("page")]
    details = fetch_pages(want, use_cache) if want else {}
    for e in upcoming:
        p = e.pop("page", None)
        if p and details.get(p, (None, None))[1]:
            resolved, text = details[p]
            box, card = event_page_details(text)
            e["card"] = card
            e["source"] = WIKI + resolved.replace(" ", "_")
            if box.get("name") and strip(box["name"]) != e["name"]:
                e["full_name"] = strip(box["name"])
            bd = parse_date(box.get("date", ""))
            if bd and bd != e["date"] and not e.get("date_corrected"):
                warnings.append("%s: list says %s, event page says %s"
                                % (e["name"], e["date"], bd))
        e.setdefault("card", [])

    # Year pages occasionally disagree with their own table; flag same-name dupes.
    upcoming.sort(key=lambda e: (e["prelims_utc"], e["promotion"]))
    out = []
    for e in upcoming:
        card = e.get("card") or []
        main = None
        if card:
            main = "%s vs. %s" % (card[0]["a"], card[0]["b"])
        main = main or main_event_from_name(e.get("full_name") or e["name"])
        item = {
            "id": re.sub(r"[^a-z0-9]+", "-", ("%s %s" % (e["date"], e["name"])
                                               ).lower()).strip("-"),
            "name": e["name"],
            "promotion": e["promotion"],
            "date": e["date"].isoformat(),
            "prelims_utc": iso(e["prelims_utc"]),
            "main_card_utc": iso(e["main_card_utc"]),
            "approx": True,
            "venue": e["venue"] or None,
            "location": e["location"] or None,
            "main_event": main,
            "title_fight": any(f.get("title") for f in card),
            "card": card,
            "source": e["source"],
        }
        if e.get("full_name") and e["full_name"] != e["name"]:
            item["full_name"] = e["full_name"]
        out.append(item)

    return {
        "generated_utc": iso(now),
        "note": ("Start times are typical times for each promotion, not "
                 "confirmed per event (approx: true)."),
        "credit": ("Event data from Wikipedia (CC BY-SA 4.0), "
                   "https://en.wikipedia.org"),
        "warnings": warnings,
        "events": out,
    }


def main():
    use_cache = "--cache" in sys.argv
    data = build(use_cache=use_cache)
    with open(OUT, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    for w in data["warnings"]:
        print("warning:", w, file=sys.stderr)
    for e in data["events"]:
        t = dt.datetime.strptime(e["prelims_utc"], "%Y-%m-%dT%H:%M:%SZ")
        et = t.replace(tzinfo=UTC).astimezone(ZoneInfo(ET))
        print("%-5s %s  prelims %s ET  %-45s %2d fights  %s" % (
            e["promotion"], e["date"], et.strftime("%a %b %d %I:%M %p"),
            e["name"][:45], len(e["card"]), e["main_event"] or "-"))
    print("%d events -> %s" % (len(data["events"]), OUT))


if __name__ == "__main__":
    main()
