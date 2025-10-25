from typing import List, Dict, Tuple
import re, json, uuid

COLUMNS = [
    "original_id","aug_id","country_name","country_code","map_coordinates","url",
    "region_name","region_code","title","description","status","stages","date",
    "procurementMethod","budget","currency","buyer","sector","subsector","source_name","source_url"
]

STATUSES = {"planning","procurement","under_construction","completed"}
STAGES = {"Planning","Design","Design/Build","Build","Operations","Pre-construction"}
PROC_METHODS = {"DB","DBB","CM/GC","P3/DBFOM","Progressive DB"}
CURRENCIES = {"USD"}
SECTOR_CODES = {"COFOG:04","COFOG:06"}
REGION_NAME = "North America"
REGION_CODE = "NAC"
COUNTRY_NAME = "United States"
COUNTRY_CODE = "USA"

def is_valid_iso_date(s: str) -> bool:
    if not s: return True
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

def validate_rows(rows: List[Dict]) -> Tuple[bool, List[str]]:
    errs = []
    for col in COLUMNS:
        if any(col not in r for r in rows):
            errs.append(f"Missing column in some rows: {col}")

    seen_original = set(); seen_aug=set(); seen_title=set(); seen_url=set()

    for i, r in enumerate(rows, 1):
        for col in COLUMNS:
            if col not in r: errs.append(f"[row {i}] missing '{col}'")
        if r["original_id"] in seen_original: errs.append(f"[row {i}] duplicate original_id: {r['original_id']}")
        seen_original.add(r["original_id"])
        if r["aug_id"] in seen_aug: errs.append(f"[row {i}] duplicate aug_id: {r['aug_id']}")
        seen_aug.add(r["aug_id"])
        if r["title"] in seen_title: errs.append(f"[row {i}] duplicate title: {r['title']}")
        seen_title.add(r["title"])
        if r["url"] in seen_url: errs.append(f"[row {i}] duplicate url: {r['url']}")
        seen_url.add(r["url"])

        if r["country_name"] != COUNTRY_NAME: errs.append(f"[row {i}] invalid country_name")
        if r["country_code"] != COUNTRY_CODE: errs.append(f"[row {i}] invalid country_code")
        if r["region_name"] != REGION_NAME: errs.append(f"[row {i}] invalid region_name")
        if r["region_code"] != REGION_CODE: errs.append(f"[row {i}] invalid region_code")
        if r["currency"] not in CURRENCIES: errs.append(f"[row {i}] invalid currency")
        if r["status"] not in STATUSES: errs.append(f"[row {i}] invalid status: {r['status']}")
        if r["stages"] not in STAGES: errs.append(f"[row {i}] invalid stages: {r['stages']}")
        if r["procurementMethod"] not in PROC_METHODS: errs.append(f"[row {i}] invalid procurementMethod: {r['procurementMethod']}")
        if r["sector"] not in SECTOR_CODES: errs.append(f"[row {i}] invalid sector: {r['sector']}")
        if not is_valid_uuid(r["aug_id"]): errs.append(f"[row {i}] aug_id not UUID")
        if not re.fullmatch(r"https?://.+", r["url"]): errs.append(f"[row {i}] invalid URL: {r['url']}")
        if not re.fullmatch(r"https?://.+", r["source_url"]): errs.append(f"[row {i}] invalid source_url: {r['source_url']}")
        if not is_valid_iso_date(r["date"]): errs.append(f"[row {i}] date not ISO YYYY-MM-DD")
        if not is_valid_geojson_point(r["map_coordinates"]): errs.append(f"[row {i}] invalid GeoJSON point: {r['map_coordinates']}")
        if r["budget"] != "—" and not re.fullmatch(r"\d+", r["budget"]):
            errs.append(f"[row {i}] budget not numeric/—: {r['budget']}")

    return (len(errs) == 0, errs)
