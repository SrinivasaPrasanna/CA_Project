# Paste your full oceanside.py here (the one you shared), including the earlier date patches.

"""
oceanside.py — California Civil Projects Harvester (Taiyo schema + validation)

- Crawls real CA agencies (seed list).
- Discovers likely project detail pages.
- Extracts & infers fields; normalizes to your 21-column schema.
- Validates against your Data Standards (unique, enums, ISO dates, URLs, GeoJSON, COFOG, ISO-4217).
- Writes CSV/XLSX only if validation passes (or use --allow-partial).

USAGE
-----
python oceanside.py --max-rows 220 --out ca_projects.xlsx
python oceanside.py --max-rows 200 --sector COFOG:06 --status under_construction --out water_uc.csv
python oceanside.py --seeds-only "https://www.metro.net/projects/" "https://www.vta.org/projects" --max-rows 140 --out transit.xlsx
python oceanside.py --allow-partial --max-rows 300 --out all.csv
"""

import argparse, csv, hashlib, json, os, re, sys, time, uuid, random
from typing import List, Dict, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
import urllib.robotparser as robotparser
from datetime import datetime
import calendar
from urllib.parse import urlparse  # at top if missing
# =========================
# CONFIG / CONSTANTS
# =========================
USER_AGENT = "Mozilla/5.0 (compatible; TaiyoCAProjects/1.4; +https://taiyo.example)"
REQUEST_TIMEOUT = 15
RETRIES = 2
SLEEP_RANGE = (0.25, 0.60)      # politeness delay
PER_SEED_LIMIT = 60             # cap project links per seed
DISCOVER_LIMIT_GLOBAL = 1500    # safety ceiling

# Schema columns (exact order required)
COLUMNS = [
    "original_id","aug_id","country_name","country_code","map_coordinates","url",
    "region_name","region_code","title","description","status","stages","date",
    "procurementMethod","budget","currency","buyer","sector","subsector","source_name","source_url"
]

# Fixed geography
REGION_NAME = "North America"
REGION_CODE = "NAC"
COUNTRY_NAME = "United States"
COUNTRY_CODE = "USA"

# Closed sets / enums
STATUSES = {"planning","procurement","under_construction","completed"}
STAGES = {"Planning","Design","Design/Build","Build","Operations","Pre-construction"}
PROC_METHODS = {"DB","DBB","CM/GC","P3/DBFOM","Progressive DB"}
CURRENCIES = {"USD"}
SECTOR_CODES = {"COFOG:04","COFOG:06"}  # 04=Transport (Economic affairs), 06=Water/Utilities (Housing & community amenities)

# Generic/listy slugs we should ignore as detail pages
GENERIC_SLUGS = {
    "projects","project","reports","report","programs","program",
    "initiatives","initiative","planning","transportation-planning",
    "capital-improvement-program","cip","news","about","services",
    "departments","department","default","index","home","overview"
}

# Keyword heuristics for discovery
KEYWORDS_INCLUDE = [
    "project","projects","bridge","viaduct","tunnel","dam","reservoir","sewer","wastewater","water",
    "pipeline","treatment","rail","station","subway","transit","airport","runway","taxiway",
    "harbor","port","freeway","highway","interchange","culvert","levee","flood","stormwater",
    "roadway","streetscape","utility","berth","complete-streets"
]
KEYWORDS_EXCLUDE = ["contact","careers","privacy","terms","calendar","news","press","events","rss","mailto:","javascript:","bidder","login","search"]

# Default seeds (real public pages). Add/remove freely.
DEFAULT_SEEDS = [
    {"url":"https://www.vta.org/projects","buyer":"Santa Clara Valley Transportation Authority (VTA)","sector":"COFOG:04"},
    {"url":"https://dot.ca.gov/caltrans-near-me/district-7/d7-projects","buyer":"Caltrans District 7","sector":"COFOG:04"},
    {"url":"https://dot.ca.gov/caltrans-near-me/district-4/d4-projects","buyer":"Caltrans District 4","sector":"COFOG:04"},
    {"url":"https://dot.ca.gov/caltrans-near-me/district-11/d11-projects","buyer":"Caltrans District 11","sector":"COFOG:04"},
    {"url":"https://sfpublicworks.org/projects","buyer":"San Francisco Public Works","sector":"COFOG:04"},
    {"url":"https://www.sandiego.gov/cip","buyer":"City of San Diego","sector":"COFOG:04"},
    {"url":"https://www.cityofsacramento.org/public-works/engineering-services/projects","buyer":"City of Sacramento","sector":"COFOG:04"},
    {"url":"https://www.oaklandca.gov/projects","buyer":"City of Oakland","sector":"COFOG:04"},
    {"url":"https://www.portoflosangeles.org/advancing/projects","buyer":"Port of Los Angeles","sector":"COFOG:04"},
    {"url":"https://polb.com/environment/maintenance-improvement/","buyer":"Port of Long Beach","sector":"COFOG:04"},
    {"url":"https://keepsandiegomoving.com/","buyer":"San Diego Association of Governments (SANDAG)","sector":"COFOG:04"},
    # Some agencies block bots via robots; keep them commented if you hit 'robots/blocked'
    # {"url":"https://www.metro.net/projects/","buyer":"LA Metro","sector":"COFOG:04"},
    # {"url":"https://www.bart.gov/about/projects","buyer":"BART","sector":"COFOG:04"},
    # {"url":"https://sfwater.org/","buyer":"SFPUC","sector":"COFOG:06"},
    # {"url":"https://www.valleywater.org/project-updates","buyer":"Valley Water","sector":"COFOG:06"},
    # {"url":"https://www.ebmud.com/about-us/projects","buyer":"EBMUD","sector":"COFOG:06"},
]

# =========================
# UTILS
# =========================
def rand_sleep():
    time.sleep(random.uniform(*SLEEP_RANGE))

def sha_uid(s: str) -> str:
    h = hashlib.sha1((s or "").encode("utf-8")).hexdigest()[:32]
    return str(uuid.UUID(h))

def clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())

def is_pdf(url: str) -> bool:
    return url.lower().endswith(".pdf")

def valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
        return p.scheme in {"http","https"} and bool(p.netloc)
    except Exception:
        return False

def url_slug(u: str) -> str:
    try:
        p = urlparse(u)
        segs = [s for s in p.path.split("/") if s]
        return segs[-1].lower() if segs else ""
    except Exception:
        return ""

def request_with_robots(session: requests.Session, url: str, rp_cache: dict) -> Optional[requests.Response]:
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    if base not in rp_cache:
        robots_url = urljoin(base, "/robots.txt")
        rp = robotparser.RobotFileParser()
        try:
            r = session.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
            rp.parse(r.text.splitlines()) if r.status_code == 200 else rp.parse([])
        except Exception:
            rp.parse([])  # permissive if robots not reachable
        rp_cache[base] = rp
    rp = rp_cache[base]
    if not rp.can_fetch(USER_AGENT, url):
        return None

    last_err = None
    for _ in range(RETRIES):
        try:
            r = session.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT)
            r.raise_for_status()
            return r
        except Exception as e:
            last_err = e
            rand_sleep()
    return None


##################################################   date extraction  ##################################################


# Accept common date string formats (Month D, YYYY; YYYY-MM-DD; MM/DD/YYYY; etc.)
DATE_FORMATS = [
    "%Y-%m-%d", "%Y/%m/%d",
    "%m/%d/%Y", "%m-%d-%Y",
    "%d/%m/%Y", "%d-%m-%Y",
    "%b %d, %Y", "%B %d, %Y",           # Jan 5, 2023 / January 5, 2023
    "%b %Y", "%B %Y",                   # Jan 2023 / January 2023 (we’ll set day=01)
]

MONTHS_RX = r"(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t)?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"

def _try_parse_date(s: str) -> Optional[str]:
    s = (s or "").strip()
    if not s:
        return None
    # quick normalize: remove double spaces, commas around hyphens, etc.
    s = re.sub(r"\s+", " ", s)
    # Try known formats
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(s, fmt)
            # If month/year only, set day=01
            if fmt in ("%b %Y", "%B %Y"):
                dt = dt.replace(day=1)
            return dt.strftime("%Y-%m-%d")
        except Exception:
            pass
    # Try to catch "YYYY-MM" or "YYYY/MM" → set day=01
    m = re.search(r"\b(20\d{2})[-/](0[1-9]|1[0-2])\b", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-01"
    # Try to catch "Month YYYY" → day=01
    m2 = re.search(rf"\b{MONTHS_RX}\s+(20\d{{2}})\b", s, re.I)
    if m2:
        month_name = m2.group(1)[:3].title()
        month_num = list(calendar.month_abbr).index(month_name)
        return f"{m2.group(2)}-{month_num:02d}-01"
    # Try to catch "YYYY-MM-DD" anywhere
    m3 = re.search(r"\b(20\d{2})[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01])\b", s)
    if m3:
        return f"{m3.group(1)}-{m3.group(2)}-{m3.group(3)}"
    return None

def _first_nonempty(*vals) -> Optional[str]:
    for v in vals:
        if v and v.strip():
            return v.strip()
    return None

def extract_page_date(soup: BeautifulSoup, url: str, response_headers: dict, page_text: str) -> str:
    """
    Returns a YYYY-MM-DD date. Order of preference:
    1) article:published_time / datePublished (meta or JSON-LD)
    2) og:updated_time / dateModified (meta or JSON-LD)
    3) visible 'Published' / 'Updated' text in page
    4) date in URL path
    5) HTTP Last-Modified header
    6) scrape date (today, UTC)
    """
    # 1) Meta tags
    meta_keys = [
        {"name": "article:published_time"},
        {"property": "article:published_time"},
        {"name": "datePublished"},
        {"property": "datePublished"},
    ]
    for sel in meta_keys:
        el = soup.find("meta", attrs=sel)
        if el and el.get("content"):
            iso = _try_parse_date(el["content"])
            if iso: return iso

    # 2) Meta updated
    meta_upd = [
        {"name": "og:updated_time"},
        {"property": "og:updated_time"},
        {"name": "dateModified"},
        {"property": "dateModified"},
    ]
    for sel in meta_upd:
        el = soup.find("meta", attrs=sel)
        if el and el.get("content"):
            iso = _try_parse_date(el["content"])
            if iso: return iso

    # 3) JSON-LD
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        try:
            import json as _json
            data = _json.loads(script.string or "")
            # handle list or single object
            candidates = data if isinstance(data, list) else [data]
            for obj in candidates:
                if not isinstance(obj, dict): continue
                # Prefer published, then modified
                iso = _first_nonempty(obj.get("datePublished"), obj.get("dateCreated"), obj.get("uploadDate"))
                if iso:
                    iso = _try_parse_date(iso)
                    if iso: return iso
                iso2 = _first_nonempty(obj.get("dateModified"), obj.get("lastReviewed"))
                if iso2:
                    iso2 = _try_parse_date(iso2)
                    if iso2: return iso2
        except Exception:
            pass

    # 4) Visible “Published/Updated …” in body text
    visible_patterns = [
        r"Published\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2},\s*20\d{2})",
        r"Updated\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2},\s*20\d{2})",
        r"Last\s+Updated\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2},\s*20\d{2})",
        r"Published\s*[:\-]?\s*(20\d{2}[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01]))",
        r"Updated\s*[:\-]?\s*(20\d{2}[-/](0[1-9]|1[0-2])[-/](0[1-9]|[12]\d|3[01]))",
    ]
    for pat in visible_patterns:
        m = re.search(pat, page_text, flags=re.I)
        if m:
            iso = _try_parse_date(m.group(1))
            if iso: return iso

    # 5) Date in URL path e.g. /2023/07/15/ or /2023-07-15/ or /2023/07/
    url_path = urlparse(url).path
    m = re.search(r"/(20\d{2})[/-](0[1-9]|1[0-2])[/-](0[1-9]|[12]\d|3[01])/", url_path)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m2 = re.search(r"/(20\d{2})[/-](0[1-9]|1[0-2])/", url_path)
    if m2:
        return f"{m2.group(1)}-{m2.group(2)}-01"

    # 6) HTTP Last-Modified
    last_mod = response_headers.get("Last-Modified") or response_headers.get("last-modified")
    if last_mod:
        iso = _try_parse_date(last_mod)
        if iso: return iso

    # 7) fallback = today's UTC date
    return datetime.utcnow().strftime("%Y-%m-%d")



# =========================
# DISCOVERY / EXTRACTION
# =========================
def discover_links(session: requests.Session, landing: str) -> List[str]:
    """Find likely project detail links from a landing page, skipping generic list pages."""
    rp_cache = discover_links._rp if hasattr(discover_links, "_rp") else {}
    discover_links._rp = rp_cache
    r = request_with_robots(session, landing, rp_cache)
    if not r:
        print(f"[seed-skip] robots/blocked {landing}")
        return []
    soup = BeautifulSoup(r.text, "html.parser")
    base = landing
    links, seen = [], set()

    def push(href: str):
        u = urljoin(base, href or "").split("#")[0]
        if not valid_url(u): return
        if is_pdf(u): return
        slug = url_slug(u)
        if slug in GENERIC_SLUGS: return             # skip listy/generic endpoints
        if u.rstrip("/") == landing.rstrip("/"): return
        if u in seen: return
        seen.add(u); links.append(u)

    # keyword-based discovery
    for a in soup.find_all("a", href=True):
        href = (a["href"] or "").strip()
        text = clean(a.get_text(" "))
        if any(k in href.lower() for k in KEYWORDS_EXCLUDE):
            continue
        hay = (href + " " + text).lower()
        if any(k in hay for k in KEYWORDS_INCLUDE):
            push(href)
        if len(links) >= PER_SEED_LIMIT: break

    # fallback selectors
    if not links:
        for sel in ["article a",".card a",".project a",".tile a",".c-project a",".projects a"]:
            for a in soup.select(sel):
                if a.get("href"):
                    push(a.get("href"))
                if len(links) >= PER_SEED_LIMIT: break
            if len(links) >= PER_SEED_LIMIT: break

    print(f"[seed] {landing} -> {len(links)} candidates")
    return links

def infer_status(text: str) -> str:
    t = text.lower()
    if any(w in t for w in ["under construction","in construction","construction underway","notice to proceed","contract awarded"]):
        return "under_construction"
    if any(w in t for w in ["procurement","rfq","rfp","request for proposals","advertised","bidding"]):
        return "procurement"
    if any(w in t for w in ["completed","substantial completion","opened","in service"]):
        return "completed"
    if any(w in t for w in ["planning","environmental","permitting","pre-construction","ceqa","nepa","design phase"]):
        return "planning"
    return "planning"

def infer_sector_subsector(text: str) -> Tuple[str, str]:
    t = text.lower()
    # Transport
    if any(w in t for w in ["rail","bart","subway","metro","station","track","train","apm"]):
        return "COFOG:04","Transport: Rail"
    if any(w in t for w in ["airport","runway","taxiway","terminal","conrac"]):
        return "COFOG:04","Transport: Airport"
    if any(w in t for w in ["bridge","viaduct"]):
        return "COFOG:04","Transport: Bridge"
    if any(w in t for w in ["freeway","highway","interchange","roadway","street","complete streets","hwy"]):
        return "COFOG:04","Transport: Highway/Road"
    if any(w in t for w in ["harbor","port","seawall","bulkhead","wharf","berth","coastal"]):
        return "COFOG:04","Transport: Port/Coastal"
    # Water
    if any(w in t for w in ["wastewater","sewer","digester","biosolids","treatment plant"]):
        return "COFOG:06","Water: Wastewater"
    if any(w in t for w in ["stormwater","flood","levee","drainage","culvert","capture"]):
        return "COFOG:06","Water: Stormwater/Flood Control"
    if any(w in t for w in ["reservoir","dam","aqueduct","pipeline","water supply","reuse","potable reuse","purification"]):
        return "COFOG:06","Water: Supply/Storage/Treatment"
    return "COFOG:04","Transport: Highway/Road"

def infer_proc_method(text: str, sector_code: str, subsector: str) -> str:
    t = text.lower()
    if "dbfom" in t or "public-private partnership" in t or "p3" in t:
        return "P3/DBFOM"
    if "progressive design-build" in t:
        return "Progressive DB"
    if "design-build" in t or "design build" in t:
        return "DB"
    if "cm/gc" in t or "cmgc" in t:
        return "CM/GC"
    # defaults by sector
    if sector_code == "COFOG:06":
        return "DBB"
    return "DB"

def pick_city_point(text: str) -> str:
    # Best-effort: map a few common city names to centroids; fallback = CA centroid
    CITY_TO_LONLAT = {
        "los angeles": (-118.24368, 34.05223),
        "san diego": (-117.16109, 32.71571),
        "san jose": (-121.88633, 37.33821),
        "san francisco": (-122.41942, 37.77493),
        "sacramento": (-121.49440, 38.58157),
        "oakland": (-122.27111, 37.80436),
        "san bernardino": (-117.28977, 34.10834),
        "san mateo": (-122.32553, 37.56300),
        "santa clara": (-121.95524, 37.35411),
        "richmond": (-122.34775, 37.93576),
        "santa barbara": (-119.69819, 34.42083),
        "oceanside": (-117.37948, 33.19587),
        "concord": (-122.03107, 37.97798),
    }
    t = text.lower()
    for city, (lon, lat) in CITY_TO_LONLAT.items():
        if city in t:
            return json.dumps({"type":"Point","coordinates":[lon, lat]})
    return json.dumps({"type":"Point","coordinates":[-119.41793, 36.77826]})  # CA centroid

def extract_project(session: requests.Session, url: str, buyer_hint: str, sector_hint: str) -> Optional[Dict]:
    rp_cache = extract_project._rp if hasattr(extract_project, "_rp") else {}
    extract_project._rp = rp_cache
    if is_pdf(url) or not valid_url(url):
        return None
    r = request_with_robots(session, url, rp_cache)
    if not r:
        print(f"[page-skip] robots/blocked {url}")
        return None
    soup = BeautifulSoup(r.text, "html.parser")

    # ---- TITLE (robust) ----
    title = ""
    for sel in ["main h1",".page-title","h1",".Title","title"]:
        el = soup.select_one(sel) if sel.startswith(".") else soup.find(sel)
        if el and clean(el.get_text(" ")):
            title = clean(el.get_text(" "))
            break
    if not title:
        og = soup.find("meta", attrs={"property":"og:title"}) or soup.find("meta", attrs={"name":"og:title"})
        if og and og.get("content"):
            title = clean(og["content"])
    if not title:
        slug = url_slug(url)
        title = (slug.replace("-", " ").replace("_", " ").title() or "Project")
        if buyer_hint:
            title = f"{title} – {buyer_hint.split('(')[0].strip()}"

    # reject generic/meaningless titles
    base_title = title.strip().lower()
    if base_title in GENERIC_SLUGS or base_title in {"projects","reports"} or len(base_title) < 6:
        slug = url_slug(url)
        title = (slug.replace("-", " ").replace("_", " ").title() or "Project")
        if buyer_hint:
            title = f"{title} – {buyer_hint.split('(')[0].strip()}"

    # ---- DESCRIPTION ----
    description = ""
    for sel in ["main p",".content p","article p","p"]:
        el = soup.select_one(sel)
        if el and len(clean(el.get_text(" "))) > 60:
            description = clean(el.get_text(" "))
            break
    if not description:
        description = f"{title}: scope includes planning/design/permits and delivery of civil works within {buyer_hint or urlparse(url).netloc}."

    # ---- Inference ----
    page_text = clean(soup.get_text(" ", strip=True))
    sector_code, subsector = infer_sector_subsector(title + " " + description + " " + page_text)
    if not sector_code and sector_hint in SECTOR_CODES:
        sector_code = sector_hint
    status = infer_status(page_text)

    # Budget
    budget = "—"
    txt = page_text.replace(",", "")
    m = re.search(r"\$?\s*([0-9]+(?:\.[0-9]+)?)\s*(billion|million)\b", txt, re.I)
    if m:
        val = float(m.group(1))
        scale = m.group(2).lower()
        budget = str(int(val * (1_000_000_000 if "billion" in scale else 1_000_000)))
    else:
        m2 = re.search(r"\$\s*([0-9]{5,})\b", txt)
        if m2:
            budget = m2.group(1)

    # Procurement method
    procurement = infer_proc_method(page_text, sector_code, subsector)
    if procurement not in PROC_METHODS:
        procurement = "DB"

    # First date-looking token (YYYY-MM-DD), optional
    date = extract_page_date(soup, url, dict(r.headers or {}), page_text)

    # Coordinates (city hint → centroid; fallback CA centroid)
    mapcoords = pick_city_point(title + " " + description + " " + buyer_hint)

    # IDs
    original_id = re.sub(r"[^a-z0-9]+","-", title.lower()).strip("-")[:120] or "project"
    aug_id = sha_uid(url)

    row = {
        "original_id": original_id,
        "aug_id": aug_id,
        "country_name": COUNTRY_NAME,
        "country_code": COUNTRY_CODE,
        "map_coordinates": mapcoords,
        "url": url,
        "region_name": REGION_NAME,
        "region_code": REGION_CODE,
        "title": title,
        "description": description,
        "status": status,
        "stages": "Design/Build" if status=="under_construction" else "Planning",
        "date": date,
        "procurementMethod": procurement,
        "budget": budget,
        "currency": "USD",
        "buyer": buyer_hint or urlparse(url).netloc,
        "sector": sector_code if sector_code in SECTOR_CODES else "COFOG:04",
        "subsector": subsector or "Transport: Highway/Road",
        "source_name": buyer_hint or urlparse(url).netloc,
        "source_url": url
    }
    return row

# =========================
# VALIDATION (Data Standards List)
# =========================
def is_valid_iso_date(s: str) -> bool:
    if not s: return True  # allow empty if not published
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", s))

def is_valid_geojson_point(s: str) -> bool:
    try:
        obj = json.loads(s)
        if obj.get("type") != "Point": return False
        coords = obj.get("coordinates")
        if not isinstance(coords, list) or len(coords)!=2: return False
        lon, lat = coords
        return isinstance(lon,(int,float)) and isinstance(lat,(int,float)) and -180<=lon<=180 and -90<=lat<=90
    except Exception:
        return False

def is_valid_uuid(s: str) -> bool:
    try:
        uuid.UUID(s); return True
    except Exception:
        return False

def validate_rows(rows: List[Dict]) -> (bool, List[str]):
    errs = []

    # 1) Columns present
    for col in COLUMNS:
        if any(col not in r for r in rows):
            errs.append(f"Missing column in some rows: {col}")

    # 2) Types / formats / enums / uniqueness
    seen_original = set()
    seen_aug = set()
    seen_title = set()
    seen_url = set()

    for i, r in enumerate(rows, 1):
        # column existence
        for col in COLUMNS:
            if col not in r: errs.append(f"[row {i}] missing '{col}'")

        # uniqueness
        if r["original_id"] in seen_original: errs.append(f"[row {i}] duplicate original_id: {r['original_id']}")
        seen_original.add(r["original_id"])

        if r["aug_id"] in seen_aug: errs.append(f"[row {i}] duplicate aug_id: {r['aug_id']}")
        seen_aug.add(r["aug_id"])

        if r["title"] in seen_title: errs.append(f"[row {i}] duplicate title: {r['title']}")
        seen_title.add(r["title"])

        if r["url"] in seen_url: errs.append(f"[row {i}] duplicate url: {r['url']}")
        seen_url.add(r["url"])

        # value sets
        if r["country_name"] != COUNTRY_NAME: errs.append(f"[row {i}] invalid country_name")
        if r["country_code"] != COUNTRY_CODE: errs.append(f"[row {i}] invalid country_code")
        if r["region_name"] != REGION_NAME: errs.append(f"[row {i}] invalid region_name")
        if r["region_code"] != REGION_CODE: errs.append(f"[row {i}] invalid region_code")
        if r["currency"] not in CURRENCIES: errs.append(f"[row {i}] invalid currency")
        if r["status"] not in STATUSES: errs.append(f"[row {i}] invalid status: {r['status']}")
        if r["stages"] not in STAGES: errs.append(f"[row {i}] invalid stages: {r['stages']}")
        if r["procurementMethod"] not in PROC_METHODS: errs.append(f"[row {i}] invalid procurementMethod: {r['procurementMethod']}")
        if r["sector"] not in SECTOR_CODES: errs.append(f"[row {i}] invalid sector: {r['sector']}")

        # formats
        if not is_valid_uuid(r["aug_id"]): errs.append(f"[row {i}] aug_id not UUID")
        if not valid_url(r["url"]): errs.append(f"[row {i}] invalid URL: {r['url']}")
        if not valid_url(r["source_url"]): errs.append(f"[row {i}] invalid source_url: {r['source_url']}")
        if not is_valid_iso_date(r["date"]): errs.append(f"[row {i}] date not ISO YYYY-MM-DD")
        if not is_valid_geojson_point(r["map_coordinates"]): errs.append(f"[row {i}] invalid GeoJSON point: {r['map_coordinates']}")

        # numeric budget or "—"
        if r["budget"] != "—" and not re.fullmatch(r"\d+", r["budget"]):
            errs.append(f"[row {i}] budget not numeric/—: {r['budget']}")

    return (len(errs)==0, errs)

def enforce_uniqueness(rows: List[Dict]) -> None:
    """Ensure original_id and title are unique. If duplicates: suffix a short hash from URL."""
    seen_ids, seen_titles = {}, {}
    for r in rows:
        oid = r["original_id"]
        ttl = r["title"]
        if oid in seen_ids:
            suffix = sha_uid(r["url"])[:6]
            r["original_id"] = f"{oid}-{suffix}"
        else:
            seen_ids[oid] = True
        if ttl in seen_titles:
            suffix = sha_uid(r["url"])[:6]
            r["title"] = f"{ttl} ({suffix})"
        else:
            seen_titles[ttl] = True

# =========================
# MAIN
# =========================
def main():
    ap = argparse.ArgumentParser(description="Harvest CA civil projects → Taiyo schema + validation")
    ap.add_argument("--out", default="ca_projects.xlsx", help="Output path (.csv or .xlsx)")
    ap.add_argument("--max-rows", type=int, default=220, help="Approximate number of rows to collect")
    ap.add_argument("--status", default=None, help="Filter by status substring (planning/procurement/under_construction/completed)")
    ap.add_argument("--sector", default=None, help="Filter by sector (COFOG:04 or COFOG:06)")
    ap.add_argument("--seeds-only", nargs="*", help="Override seeds with these URLs (optional)")
    ap.add_argument("--allow-partial", action="store_true", help="Write file even if validations fail")
    args = ap.parse_args()

    # assemble seeds
    seeds = []
    if args.seeds_only:
        for u in args.seeds_only:
            seeds.append({"url":u, "buyer":"", "sector":"COFOG:04"})
    else:
        seeds = list(DEFAULT_SEEDS)

    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    rows: List[Dict] = []
    seen_urls = set()
    discovered = 0
    rp_cache = {}

    for seed in seeds:
        if len(rows) >= args.max_rows:
            break
        landing = seed["url"]
        buyer = seed.get("buyer","")
        sector_hint = seed.get("sector","COFOG:04")

        try:
            links = discover_links(session, landing)
        except Exception as e:
            print(f"[seed-error] {landing} -> {e}")
            continue

        kept_here = 0
        for link in links:
            if len(rows) >= args.max_rows: break
            if link in seen_urls: continue
            seen_urls.add(link)
            rand_sleep()
            try:
                row = extract_project(session, link, buyer, sector_hint)
            except Exception:
                row = None
            if not row:
                continue

            # filters
            if args.status and args.status.lower() not in row["status"].lower():
                continue
            if args.sector and args.sector.lower() not in row["sector"].lower():
                continue

            rows.append(row); kept_here += 1; discovered += 1
            if discovered >= DISCOVER_LIMIT_GLOBAL: break

        print(f"[seed-done] {landing} -> kept {kept_here}, total {len(rows)}")
        if discovered >= DISCOVER_LIMIT_GLOBAL or len(rows) >= args.max_rows:
            break

    # de-dupe by (title,buyer)
    uniq = []
    seen = set()
    for r in rows:
        key = (r["title"].lower(), r["buyer"].lower())
        if key in seen:
            continue
        seen.add(key); uniq.append(r)
    rows = uniq

    # enforce uniqueness on original_id/title to avoid last-mile collisions
    enforce_uniqueness(rows)

    # enforce column order & fill missing keys
    for r in rows:
        for col in COLUMNS:
            r.setdefault(col, "")

    # VALIDATE
    ok, errors = validate_rows(rows)
    print(f"[validate] rows={len(rows)} ok={ok}")
    if not ok:
        print("---- VALIDATION ERRORS (first 200) ----")
        for e in errors[:200]:
            print(e)
        if not args.allow_partial:
            print("[abort] Validation failed. Use --allow-partial to force write.")
            sys.exit(2)

    # WRITE
    out = args.out.lower()
    if out.endswith(".csv"):
        with open(args.out, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            for r in rows:
                w.writerow({k:r[k] for k in COLUMNS})
    else:
        try:
            import pandas as pd
        except Exception:
            print("[hint] pip install pandas openpyxl OR use .csv output")
            raise
        import pandas as pd
        df = pd.DataFrame([{k:r[k] for k in COLUMNS} for r in rows], columns=COLUMNS)
        df.to_excel(args.out, index=False)

    print(f"[done] wrote {len(rows)} rows → {args.out}")

if __name__ == "__main__":
    main()
