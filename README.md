# WoW Auction House Price Forecasting (MVP)

🌎 **Language / Idioma:** English | [Leer en Español](README.es.md)

Lightweight, leak-free time-series ETL and feature engineering pipeline for **World of Warcraft: Forever Auction House** markets (NA region), powered by the official Blizzard Game Data API.

---

## 🎯 Project Scope & Roadmap

To avoid over-engineering and ensure reliable econometric modeling, development is structured into three progressive phases. **This repository is currently focused on Phase 1 (Lightweight MVP):**

* **Phase 1 — Data Ingestion, ETL & Lightweight MVP (Current):**
  * ✅ **Implemented:** Empirical API audit, enriched hourly ingestion with partitioned archiving across all 3 PvP houses (`src/extract.py`), leak-free uniform hourly grid construction (`src/transform.py`), and 39-column feature matrix generation (`src/features.py`).
  * 🔜 **Next step:** Out-of-time baseline model training and evaluation (LightGBM / scikit-learn) for the **13 base gathering materials** on `house_id = 110` (Alliance PvP).
* **Phase 2 — Multi-Category & Supply Modeling (Planned):** Expansion to consumables, refined materials, and gear (leveraging the full historical `/commodities` and `/auctions` archive), integrating drop rates and encounter difficulty metrics to quantify farming effort.
* **Phase 3 — Causal Inference System (Planned):** Sequential deep learning and Causal ML to simulate how shifts in player meta and build demand alter market equilibrium.

---

## 🔬 Empirical API Findings (*WoW: Forever* — NA Region)

Before launching continuous ingestion and modeling, a direct empirical audit against the Blizzard Game Data API (cross-checked with the live game client and developer community references) shaped the ETL pipeline architecture.

### 1. Namespaces & Realm Architecture
* **Operational namespaces:** `dynamic-forever-us` (live auction snapshots) and `static-forever-us` (fixed item catalog, names, categories, and NPC vendor sell price).
* **Realm decoupling:** Standard `/data/wow/realm/index` and `/data/wow/connected-realm/index` endpoints return `404` under `dynamic-forever-us`. The API does not expose server names on auction payloads.
* **`ruleset_id` behavior:** Regardless of the `ruleset_id` queried (`1`, `2`, `3`, or `15`), the API returns the same global catalog of 15 auction houses. Actual market separation is encoded exclusively in `house_id`.

### 2. Verified Rulesets & `house_id` Map (NA)
Empirically confirmed via price ladders against the live game client (`src/inspect_houses.py` and `src/verify_api_behavior.py`) and cross-referenced with Erorus's mapping on the official Blizzard API forums:

| Mode (`ruleset_id`) | Alliance | Horde | Blackwater (Neutral) | Observed State |
| :--- | :---: | :---: | :---: | :--- |
| **PvP (`1`)** | **`110`** | **`113`** | **`116`** | High population (**project focus**) |
| **Normal / PvE (`2`)** | `111` | `114` | `117` | High population |
| **Hardcore (`4`)** | `112` | `115` | `118` | Empty (0 listings — reserved) |
| **RP (`3`)** | `119` | `120` | `121` | Medium population |
| **RP-PvP (`15`)** | `123` | `124` | `125` | Medium population |

* **Cross-mode isolation:** PvP and PvE operate as completely independent economies (in validation sampling, *Copper Ore* traded at `147c` with `3,228` units on `110` PvP vs. `108c` with `11,484` units on `111` PvE; *Peacebloom* at `133c` vs. `66c`).
* **Intra-server linkage:** Within the PvP server, Alliance (`110`) and Horde (`113`) maintain separate order books, yet are economically linked by cross-faction arbitrage through Blackwater (`116`).

### 3. Endpoint Separation & Observed Schema
Auditing 100% of records in `house_id = 110` confirmed that both endpoints are **mutually exclusive** sets (intersection = `0` `item_id`s):

* **`/commodities` (stackable raw materials and consumables):**
  * Per-auction keys: `id`, `item` (`id`), `quantity`, `time_left`, `unit_price`.
  * Supports unit buyout only (no bidding).
* **`/auctions` (gear, bags, recipes, and non-stackable items):**
  * Per-auction keys: `id`, `bid`, `buyout`, `quantity`, `time_left`, `item` (`id`, `bonus_lists`, `context`, `modifiers`).
  * Includes stat/item variants via `bonus_lists`, `context`, and `modifiers`.

### 4. Sampling Constraints & Econometric Definition
* **Update cadence:** Blizzard regenerates snapshots synchronously roughly once per hour (observed around minute `:04` UTC) and exposes the `Last-Modified` header. The extractor sends `If-Modified-Since` (persisted in `data/raw/last_modified_state.json`) to receive `304 Not Modified` (0 bytes transferred) when unchanged.
* **Interval censoring:** The API does not expose closed transaction history or seller identities; instant purchases occurring between two snapshots are unobserved. Accordingly, the Phase 1 model forecasts the **observable supply-equilibrium price** (`min_buyout_copper`) at horizon $t + h$, capturing the net effect of demand on price and order-book depth.

### 5. Storage Benchmark & Compression Strategy (3 PvP Houses)
Across all 3 PvP houses (`110`, `113`, `116` — ~473,000 total listings per hourly snapshot), storing raw JSON responses is unfeasible on free-tier storage (~44.3 MB/hour; ~31.2 GB/month). Measured with `src/benchmark_pvp_storage.py`, the pipeline uses a **decoupled capture-vs-modeling strategy**:

| Stage / Format (PvP Houses `110`, `113`, `116`) | Rows / hour | Size / hour | Monthly projection |
| :--- | :---: | :---: | :---: |
| Raw JSON (`/commodities` + `/auctions`) | ~473,302 | ~44.3 MB | ~31.2 GB |
| Individual listings in Parquet (`zstd`, strict dtypes) | ~473,302 | ~1.84 MB | ~1.29 GB |
| **Enriched `/commodities` aggregate** (Parquet `zstd`) | ~3,770 groups | **111.8 KB** | **~35–45 MB** (daily file) |
| **Enriched `/auctions` aggregate** (with `variant_key`) | ~82,530 groups | **1.41 MB** | **~450–650 MB** (daily file) |
| **Filtered MVP matrix** (`house_id = 110`, 13 materials) | 13 rows/h | **< 1 KB/h** | **< 1 MB** |

* **Historical archive (`src/extract.py`):** Aggregates in RAM while preserving the quantity-weighted price curve (`min`, `p10`, `p25`, `median`, `p75`, `mean`, `qty_at_min`), `time_left` distribution (`SHORT`, `MEDIUM`, `LONG`, `VERY_LONG`), `bid` metrics, and deterministic variant keys (`variant_key`) in daily partitions (`data/processed/pvp_archive/YYYY-MM/`), keeping full history ready for later phases.
* **MVP pipeline (`src/transform.py` & `src/features.py`):** Reads only `house_id = 110` and the 13 base gathering materials using PyArrow column projection and predicate pushdown, builds a uniform `1h` grid with bounded forward-fill (`limit=3`, zero data leakage), and computes 39 columns covering microstructure, lags (`1h` to `24h`), causal rolling windows, and UTC calendar features.

---

## 🏗️ Architecture & Repository Structure

```text
WOW_PPP/
├── config.py                        # API config (Forever NA), PvP houses & 13-item whitelist
├── data/
│   ├── raw/                         # If-Modified-Since state & test raw dumps (ignored by Git)
│   └── processed/                   # Clean ZSTD Parquet outputs (ignored by Git)
│       ├── pvp_archive/YYYY-MM/     # Daily enriched archive (commodities & auctions, houses 110/113/116)
│       ├── hourly_market_grid.parquet # Uniform 1h MVP grid (house_id=110)
│       └── market_features.parquet  # MVP feature matrix (39 columns)
├── src/
│   ├── extract.py                   # Hourly PvP ingestion, weighted curves & ZSTD Parquet archiving
│   ├── transform.py                 # PyArrow-filtered read, cleaning & uniform 1h grid
│   ├── features.py                  # Microstructure, lags, causal rolling windows & t+h target
│   ├── inspect_houses.py            # Realm endpoint audit & faction benchmark prices
│   ├── verify_api_behavior.py       # Zero-overlap validation, static namespace & price ladder check
│   └── benchmark_pvp_storage.py     # JSON vs. ZSTD Parquet storage benchmark across 3 PvP houses
├── .env                             # Local Blizzard OAuth2 credentials (ignored by Git)
├── .gitignore                       # Excludes secrets, .venv, cache & heavy data
├── .python-version                  # Pinned Python version (3.11)
├── pyproject.toml                   # Project metadata & dependencies (uv)
├── uv.lock                          # Locked dependency tree
├── README.md                        # Documentation (English)
└── README.es.md                     # Documentación (Español)
```

### MVP Whitelist (`ITEM_WHITELIST` in `config.py`)
13 base gathering materials grouped into 4 categories (`ore`, `herb`, `leather`, `wood`):
* **`ore`:** *Copper Ore* (`2770`), *Tin Ore* (`2771`), *Rough Stone* (`2835`), *Coarse Stone* (`2836`)
* **`herb`:** *Peacebloom* (`2447`), *Silverleaf* (`765`), *Earthroot* (`2449`), *Mageroyal* (`785`), *Briarthorn* (`2450`)
* **`leather`:** *Ruined Leather Scraps* (`2934`), *Light Leather* (`2318`), *Medium Leather* (`2319`)
* **`wood`:** *Simple Wood* (`4470`)

---

## 📊 Data Schemas

All prices are stored as integers in **copper** to avoid floating-point inaccuracies and maximize Parquet compression.

### 1. Enriched Historical Archive (`data/processed/pvp_archive/YYYY-MM/`)
* **`commodities_YYYY-MM-DD.parquet` (16 columns):** `timestamp_utc`, `house_id` (`int16`), `item_id` (`int32`), quantity-weighted price curve (`min_price`, `p10_price`, `p25_price`, `median_price`, `p75_price`, `mean_price` as `int64`), `qty_at_min`, `total_quantity`, `num_auctions`, and expiration distribution (`qty_short`, `qty_medium`, `qty_long`, `qty_very_long` as `int32`).
* **`auctions_YYYY-MM-DD.parquet` (20 columns):** Same columns as above plus `variant_key` (`string`), `min_bid` (`int64`), `num_bid_only` (`int32`), and `qty_bid_only` (`int32`).

### 2. MVP Hourly Grid (`data/processed/hourly_market_grid.parquet`, 8 columns)

| Column | Dtype | Description |
| :--- | :--- | :--- |
| `timestamp_utc` | `datetime64[ns, UTC]` | Uniform `1h` timestamp in UTC. |
| `item_id` | `int32` | Unique Blizzard item identifier. |
| `category` | `category` | Resource family (`herb`, `ore`, `leather`, `wood`). |
| `min_buyout_copper` | `int64` | Lowest active unit buyout price at capture time. |
| `median_buyout_copper` | `int64` | Quantity-weighted median unit buyout price. |
| `total_quantity` | `int32` | Total active units listed on the market. |
| `num_auctions` | `int32` | Total number of active auctions (supply concentration). |
| `is_observed` | `int8` | `1` if an actual snapshot existed for that hour; `0` if forward-filled (`limit=3`). |

### 3. MVP Feature Matrix (`data/processed/market_features.parquet`, 39 columns)
Generated by `src/features.py` from the hourly grid (default horizon `h = 1`):
* **Base grid columns (8):** `timestamp_utc`, `item_id`, `category`, `min_buyout_copper`, `median_buyout_copper`, `total_quantity`, `num_auctions`, `is_observed`.
* **Order-book microstructure at $t$ (2):** `undercut_spread_ratio`, `avg_lot_size`.
* **Autoregressive lags $t - k$ (18):** `min_price_lag_{k}h`, `median_price_lag_{k}h`, `qty_lag_{k}h` for $k \in \{1, 2, 3, 6, 12, 24\}$.
* **Recent returns (2):** `price_pct_change_1h`, `price_pct_change_6h`.
* **Strictly causal rolling windows (5):** `min_price_roll_mean_6h`, `min_price_roll_std_6h`, `min_price_roll_mean_24h`, `qty_roll_mean_24h`, `qty_vs_24h_mean`.
* **UTC calendar features (3):** `hour_utc`, `day_of_week`, `is_weekend`.
* **Target variable (1):** `target_min_buyout_t1h` (`min_buyout_copper` shifted $t + h$).

---

## 🛡️ Methodological Principles

1. **Zero Temporal Data Leakage:** All feature transformations (lags, returns, rolling statistics) look strictly backward in time ($\le t$). Missing hourly intervals are handled via bounded forward-fill (`limit=3`)—never future interpolation.
2. **Strict Out-of-Time Validation:** Models will be evaluated exclusively on future chronological splits rather than randomized cross-validation.
3. **Low-Memory Footprint:** Vectorized in-RAM aggregation at extraction time, PyArrow column projection / predicate pushdown, and `zstd`-compressed `.parquet` storage keep execution lightweight.

---

## 🚀 Quickstart

### 1. Prerequisites
* [`uv`](https://docs.astral.sh/uv/) (automatically provisions Python `3.11` from `.python-version` and manages `.venv`).
* A Blizzard Developer account and OAuth2 client credentials (`Client ID` and `Client Secret`) from the [Battle.net Developer Portal](https://develop.battle.net/).

### 2. Installation
```bash
git clone https://github.com/PEM02/WOW_pred_prices
cd WOW_PPP

uv sync
```

### 3. Environment Configuration
Create a `.env` file in the project root with your Blizzard OAuth2 credentials:
```env
BLIZZARD_CLIENT_ID=your_client_id_here
BLIZZARD_CLIENT_SECRET=your_client_secret_here
BLIZZARD_REGION=us
```

### 4. Running the Pipeline & Audit Scripts
Run each stage inside the `uv`-managed environment:
```bash
# 1. Hourly ingestion (updates data/processed/pvp_archive/YYYY-MM/)
uv run python -m src.extract

# 2. Uniform 1h MVP grid construction (house_id=110)
uv run python -m src.transform

# 3. Feature matrix & t+1h target generation
uv run python -m src.features
```

Auxiliary verification and benchmarking scripts:
```bash
uv run python -m src.inspect_houses        # Benchmark faction/ruleset prices
uv run python -m src.verify_api_behavior   # Zero-overlap check & price ladder audit
uv run python -m src.benchmark_pvp_storage # JSON vs. ZSTD Parquet storage benchmark
```

---

## 🛠️ Tech Stack (Phase 1)
* **Environment & Packaging:** `uv` (Python `3.11`)
* **Data Processing:** `pandas`, `pyarrow` (Parquet `zstd`)
* **Modeling & Validation (upcoming):** `scikit-learn`, `LightGBM`
* **API Ingestion:** `requests`, `python-dotenv`
