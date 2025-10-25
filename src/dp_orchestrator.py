import os, sys, json, hashlib, yaml, requests
from typing import List, Dict
from bs4 import BeautifulSoup
from src import oceanside
from src.validators import validate_rows, COLUMNS
from src.dp_state import State
from src.dp_publish import publish_rows
from urllib.parse import urlparse

# Profiles:
# - light: first 8 seeds, 120 rows cap
# - full: all seeds, 220 rows cap

def content_hash_from_response(r: requests.Response) -> str:
    soup = BeautifulSoup(r.text, "html.parser")
    text = soup.get_text(" ", strip=True)[:2000]
    return hashlib.sha1(text.encode("utf-8")).hexdigest()

def load_seeds(path="seeds.yml"):
    with open(path, "r", encoding="utf-8") as f:
        y = yaml.safe_load(f) or {}
    return y.get("seeds") or []

def run(profile: str = "full", out="data/out/ca_projects.xlsx") -> int:
    seeds = load_seeds()
    if profile == "light":
        seeds = seeds[:8]
        max_rows = 120
    else:
        max_rows = 220

    os.makedirs("data/out", exist_ok=True)
    os.makedirs("data/logs", exist_ok=True)
    os.makedirs("data", exist_ok=True)

    st = State("data/state.db")
    session = requests.Session()

    UA = getattr(oceanside, "USER_AGENT",
                 "Mozilla/5.0 (compatible; TaiyoCAProjects/1.4; +https://taiyo.example)")
    session.headers.update({"User-Agent": UA})

    all_rows: List[Dict] = []
    rp_cache = {}
    PER_SEED_PROCESS_LIMIT = 80  # optional guardrail

    for seed in seeds:
        landing = seed["url"]
        buyer = seed.get("buyer", "")
        sector_hint = seed.get("sector", "COFOG:04")
        try:
            links = oceanside.discover_links(session, landing)
            seed_host = urlparse(landing).netloc.lower()
        except Exception as e:
            print(json.dumps({"level": "error", "seed": landing, "msg": str(e)}))
            continue

        kept_here = 0
        processed_here = 0

        for link in links:
            if len(all_rows) >= max_rows:
                break
            if processed_here >= PER_SEED_PROCESS_LIMIT:
                break
            processed_here += 1

            # keep only same-domain pages as the seed to avoid external promos
            if urlparse(link).netloc.lower() != seed_host:
                continue

            r = oceanside.request_with_robots(session, link, rp_cache)
            if not r:
                continue

            h = content_hash_from_response(r)
            prev = st.get(link)
            if prev and prev[3] == h:
                st.upsert_meta(link, buyer_hint=buyer, sector_hint=sector_hint)
                continue

            try:
                row = oceanside.extract_project(session, link, buyer, sector_hint)
            except Exception as e:
                print(json.dumps({"level": "warn", "url": link, "msg": str(e)}))
                continue

            if not row:
                continue

            all_rows.append(row)
            kept_here += 1
            st.update_after_success(link, h, r.headers)

        print(f"[seed-done] {landing} -> kept {kept_here}, total {len(all_rows)}")
        if len(all_rows) >= max_rows:
            break

    # de-dupe: primary by URL, secondary by (title,buyer)
    uniq, seen_urls, seen_tb = [], set(), set()
    for r in all_rows:
        u = (r["url"] or "").strip().lower()
        if u in seen_urls:
            continue
        seen_urls.add(u)

        key_tb = ((r["title"] or "").strip().lower(), (r["buyer"] or "").strip().lower())
        if key_tb in seen_tb:
            continue
        seen_tb.add(key_tb)

        uniq.append(r)
    all_rows = uniq

    ok, errors = validate_rows(all_rows)
    if not ok:
        print("VALIDATION FAILED")
        for e in errors[:100]:
            print(" -", e)
        return 2

    out_dir = os.path.dirname(out) or "."
    filename = os.path.basename(out) or "ca_projects.xlsx"
    written, latest = publish_rows([{k: r[k] for k in COLUMNS} for r in all_rows], out_dir, filename)
    print("WROTE", written, "LATEST", latest, "ROWS", len(all_rows))
    return 0

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="full", choices=["full", "light"])
    ap.add_argument("--out", default="data/out/ca_projects.xlsx")
    args = ap.parse_args()
    sys.exit(run(args.profile, args.out))
