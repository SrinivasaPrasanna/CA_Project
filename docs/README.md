🏗️ California Civil Projects Harvester

Automated Data Engineering Pipeline for Taiyo.AI Trial Task

This repository automates the discovery, extraction, and standardization of public infrastructure and construction projects across California agencies.
It is designed to meet Taiyo.AI’s Data Engineering Trial Task specifications — scalable, standards-compliant, and ready for production automation.

📂 Project Structure

Construction_Scraper/
│
├── src/
│   ├── oceanside.py             # Core harvester (seed discovery + extraction + normalization)
│   ├── dp_orchestrator.py       # Main orchestrator for Light/Full profiles
│   ├── dp_state.py              # SQLite-based state tracking (ETag/content hash)
│   ├── dp_publish.py            # Writes validated datasets to dated + latest folders
│   ├── validators.py            # Validation rules for Taiyo schema (UUID, GeoJSON, ISO dates)
│
├── seeds.yml                    # Configurable list of California agency project pages
├── requirements.txt             # Python dependencies
│
├── data/
│   ├── out/                     # Output datasets (.xlsx)
│   ├── state.db                 # Local metadata DB for incremental updates
│   └── logs/                    # Runtime logs
│
├── docs/
│   ├── PROD_PLAN.md             # Cron monitoring + production deployment plan
│   ├── DATA_SOURCES.md          # Source URLs + rationales
│   └── LLM_ASSIST.md            # Use of GPT/Mistral/Llama for data sourcing
│
└── ops/
    ├── Dockerfile               # Containerized production environment
    ├── cron.d/taiyo             # Hourly/daily cron schedule with healthchecks
    ├── env/.env.example         # Sample environment file
    └── healthchecks.txt         # Ping URLs for monitoring

🚀 Quick Start (Local)
1️⃣ Setup environment
python -m venv .venv
# Windows
.\.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate
pip install -r requirements.txt

python -m venv .venv
# Windows
.\.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate
pip install -r requirements.txt

Paste your working harvester

Replace the placeholder in src/oceanside.py with your full harvester script (you already have this working).

3️⃣ Run the orchestrator
# Light run (quick, ~8 seeds)
python -m src.dp_orchestrator --profile light --out data/out/ca_projects_light.xlsx

# Full run (all seeds, ~220 rows)
python -m src.dp_orchestrator --profile full --out data/out/ca_projects.xlsx

| Path                                   | Description                             |
| -------------------------------------- | --------------------------------------- |
| `data/out/YYYY-MM-DD/ca_projects.xlsx` | Dated snapshot                          |
| `data/out/latest/ca_projects.xlsx`     | Latest clean dataset                    |
| `data/state.db`                        | SQLite state cache for incremental runs |


Continuous Automation (Production Plan)

Scheduling:
Use ops/cron.d/taiyo to trigger:

Hourly light runs (incremental updates)

Daily full runs (fresh revalidation)

Monitoring:
Integrate healthchecks.io

docker build -t taiyo-ca:latest -f ops/Dockerfile .
docker run --rm -v "$PWD/data:/app/data" taiyo-ca:latest


tate tracking:
Each URL’s hash (content_hash_from_response) and headers (ETag/Last-Modified) are stored in state.db to skip unchanged pages.


AI & LLM Integration (Part 1 Deliverable)

During research and data sourcing:

GPT-5 was used to identify and verify official agency project portals (Caltrans, VTA, SANDAG, SF Public Works, etc.).

Mistral-7B and Llama-2 were referenced for:

Generating regex patterns for date extraction.

Expanding synonym lists for project-related keywords.

LLMs accelerated the discovery of high-signal URLs and standardization rules for titles, procurement methods, and statuses.

This satisfies the “explicitly state how GPT or similar models were used” requirement.

🧾 Data Standards (Taiyo Schema)

| Field               | Example                                                   | Description                      |
| ------------------- | --------------------------------------------------------- | -------------------------------- |
| `original_id`       | `richmond-bridge-rehab`                                   | Clean, lowercase slug from title |
| `aug_id`            | `UUIDv5(url)`                                             | Deterministic SHA-UUID           |
| `country_name`      | `United States`                                           | Fixed value                      |
| `map_coordinates`   | `{"type":"Point","coordinates":[-122.27,37.80]}`          | GeoJSON Point                    |
| `status`            | `planning / procurement / under_construction / completed` | Enum                             |
| `stages`            | `Planning` / `Design/Build`                               | Enum                             |
| `date`              | `YYYY-MM-DD`                                              | ISO-8601 date                    |
| `procurementMethod` | `DB`, `P3/DBFOM`, etc.                                    | Enum                             |
| `sector`            | `COFOG:04` / `COFOG:06`                                   | Transport / Water                |
| `buyer`             | `City of San Diego`                                       | Agency name                      |


All rows are validated in validators.py. Invalid or duplicate rows abort unless --allow-partial is used.

🧰 Validation & Deduplication

All URLs must be valid, unique, and same-domain as their seed.

Duplicates by url, aug_id, or (title,buyer) are automatically filtered.

Validation ensures:

✅ UUID format

✅ ISO-date compliance

✅ GeoJSON schema

✅ Enum constraints

✅ Unique rows

🧩 Incremental Update Logic

Each page’s first 2 KB of text → hashed (content_hash_from_response).

Stored in SQLite with its headers (ETag, Last-Modified).

On next run, if hash unchanged → skipped.

If changed → re-parsed and re-validated.

This minimizes redundant scraping and supports efficient cron-based refreshes.

📊 Example Output (Excel)

| title                         | status             | date       | buyer               | budget     | sector   | subsector               |
| ----------------------------- | ------------------ | ---------- | ------------------- | ---------- | -------- | ----------------------- |
| I-880 Pavement Rehabilitation | under_construction | 2024-08-01 | Caltrans District 4 | 24 000 000 | COFOG:04 | Transport: Highway/Road |
| Mission Street Streetscape    | planning           | 2025-01-10 | SF Public Works     | 3 500 000  | COFOG:04 | Transport: Urban Road   |


💡 Scalability Notes

Modular architecture allows adding new state-specific pipelines (e.g., src/ny_projects.py, src/tx_projects.py).

Each pipeline reuses shared validators, state, and publishing logic.

Easily extendable to multi-region or multi-sector crawlers.


✅ Deliverables Checklist

| Deliverable         | File/Folder                              |
| ------------------- | ---------------------------------------- |
| **Python Scripts**  | `src/`                                   |
| **Documentation**   | `docs/` + `README.md`                    |
| **Sample Dataset**  | `data/out/latest/ca_projects.xlsx`       |
| **Production Plan** | `docs/PROD_PLAN.md` + `ops/cron.d/taiyo` |
