# Predicción de Precios en la Casa de Subastas de WoW (MVP)

🌎 **Idioma / Language:** [Read in English](README.md) | Español

Pipeline ligero de extracción, transformación (ETL) e ingeniería de características para series temporales en la **Casa de Subastas de *World of Warcraft: Forever*** (región NA), alimentado por la API oficial de datos de Blizzard.

---

## 🎯 Alcance y Hoja de Ruta

Para evitar la sobreingeniería y garantizar rigor econométrico, el desarrollo se divide en tres fases progresivas. **Este repositorio está enfocado en la Fase 1 (MVP Ligero):**

* **Fase 1 — Ingesta de Datos, ETL y MVP Ligero (Actual):**
  * ✅ **Implementado:** Auditoría empírica de la API, ingesta enriquecida con archivado particionado de las 3 casas PvP (`src/extract.py`), construcción de rejilla horaria uniforme sin fuga de datos (`src/transform.py`) y generación de la matriz de características de 39 columnas (`src/features.py`).
  * 🔜 **Siguiente paso:** Entrenamiento y validación fuera de tiempo (*out-of-time*) de modelos base (LightGBM / scikit-learn) para los **13 materiales base de recolección** en `house_id = 110` (Alianza PvP).
* **Fase 2 — Multi-categoría y Modelado de Oferta (Planificada):** Expansión a consumibles, materiales refinados y equipo (aprovechando el archivo histórico completo de `/commodities` y `/auctions`), integrando tasas de caída (*drop rates*) y dificultad de encuentros para cuantificar el esfuerzo real de farmeo.
* **Fase 3 — Sistema de Inferencia Causal (Planificada):** Aprendizaje profundo secuencial y *Causal ML* para simular cómo los cambios en el *meta* y las *builds* alteran el equilibrio de precios.

---

## 🔬 Hallazgos Empíricos de la API (*WoW: Forever* — Región NA)

Antes de iniciar la ingesta continua y el modelado, se realizó una auditoría empírica directa contra la Game Data API de Blizzard (contrastada con el cliente del juego y referencias de la comunidad de desarrolladores) que definió la arquitectura del pipeline ETL.

### 1. Arquitectura de Namespaces y Reinos
* **Namespaces operativos:** `dynamic-forever-us` (fotografías de subastas en vivo) y `static-forever-us` (catálogo fijo de objetos, nombres, categorías y precio de venta a NPC).
* **Desacoplamiento de reinos:** Los endpoints tradicionales `/data/wow/realm/index` y `/data/wow/connected-realm/index` devuelven `404` en `dynamic-forever-us`. La API no expone nombres de servidores en las subastas.
* **Comportamiento de `ruleset_id`:** Sin importar el `ruleset_id` consultado (`1`, `2`, `3` o `15`), la API devuelve el mismo catálogo global de 15 casas de subastas. La separación real de mercados está codificada exclusivamente en el `house_id`.

### 2. Mapa Verificado de Rulesets y `house_id` (NA)
Confirmado empíricamente mediante escaleras de precios contra el cliente del juego (`src/inspect_houses.py` y `src/verify_api_behavior.py`) y validado con el mapeo de Erorus en los foros oficiales de la API de Blizzard:

| Modalidad (`ruleset_id`) | Alianza | Horda | Blackwater (Neutral) | Estado observado |
| :--- | :---: | :---: | :---: | :--- |
| **PvP (`1`)** | **`110`** | **`113`** | **`116`** | Alta población (**foco del proyecto**) |
| **Normal / PvE (`2`)** | `111` | `114` | `117` | Alta población |
| **Hardcore (`4`)** | `112` | `115` | `118` | Vacío (0 lotes — reservado) |
| **RP (`3`)** | `119` | `120` | `121` | Población media |
| **RP-PvP (`15`)** | `123` | `124` | `125` | Población media |

* **Aislamiento entre modalidades:** PvP y PvE operan como economías completamente independientes (en el muestreo de validación, *Copper Ore* cotizaba a `147c` con `3,228` uds. en `110` PvP frente a `108c` con `11,484` uds. en `111` PvE; *Peacebloom* a `133c` vs. `66c`).
* **Vínculo intraserver:** Dentro del servidor PvP, Alianza (`110`) y Horda (`113`) tienen libros de órdenes separados, pero están económicamente conectados por arbitraje a través de Blackwater (`116`).

### 3. Separación de Endpoints y Esquema Real
La auditoría sobre el 100 % de los registros de `house_id = 110` confirmó que ambos endpoints son conjuntos **mutuamente excluyentes** (intersección = `0` `item_id`):

* **`/commodities` (materias primas apilables y consumibles):**
  * Llaves por subasta: `id`, `item` (`id`), `quantity`, `time_left`, `unit_price`.
  * Solo opera por compra directa unitaria (sin pujas).
* **`/auctions` (equipo, bolsas, recetas y objetos no apilables):**
  * Llaves por subasta: `id`, `bid`, `buyout`, `quantity`, `time_left`, `item` (`id`, `bonus_lists`, `context`, `modifiers`).
  * Incluye variantes de estadísticas mediante `bonus_lists`, `context` y `modifiers`.

### 4. Limitaciones de Muestreo y Definición Econométrica
* **Cadencia de actualización:** Blizzard regenera los *snapshots* de forma sincronizada aproximadamente cada hora (observado alrededor del minuto `:04` UTC) exponiendo la cabecera `Last-Modified`. El extractor utiliza `If-Modified-Since` (persistido en `data/raw/last_modified_state.json`) para recibir `304 Not Modified` (0 bytes transferidos) cuando no hay cambios.
* **Censura por intervalo (*Interval Censoring*):** La API no entrega historial de transacciones cerradas ni nombres de vendedores; las compras instantáneas ocurridas entre dos cortes son invisibles. En consecuencia, el modelo del Proyecto 1 predice el **precio observable de equilibrio de oferta** (`min_buyout_copper`) en el horizonte $t + h$, capturando el efecto neto de la demanda sobre precio y profundidad del libro.

### 5. Benchmark de Almacenamiento y Estrategia de Compresión (3 Casas PvP)
Para las 3 casas PvP (`110`, `113`, `116` — ~473,000 lotes totales por corte horario), guardar respuestas crudas es inviable en capas gratuitas (~44.3 MB/hora; ~31.2 GB/mes). Medido mediante `src/benchmark_pvp_storage.py`, se diseñó una estrategia de **desacoplamiento entre captura y modelado**:

| Etapa / Formato (Casas PvP `110`, `113`, `116`) | Filas / hora | Peso / hora | Proyección mensual |
| :--- | :---: | :---: | :---: |
| JSON crudo (`/commodities` + `/auctions`) | ~473,302 | ~44.3 MB | ~31.2 GB |
| Lotes individuales en Parquet (`zstd`, tipado estricto) | ~473,302 | ~1.84 MB | ~1.29 GB |
| **Agregado enriquecido `/commodities`** (Parquet `zstd`) | ~3,770 grupos | **111.8 KB** | **~35–45 MB** (archivo diario) |
| **Agregado enriquecido `/auctions`** (con `variant_key`) | ~82,530 grupos | **1.41 MB** | **~450–650 MB** (archivo diario) |
| **Matriz MVP filtrada** (`house_id = 110`, 13 materiales) | 13 filas/h | **< 1 KB/h** | **< 1 MB** |

* **Archivo histórico (`src/extract.py`):** Agrega en RAM conservando la curva de precios ponderada (`min`, `p10`, `p25`, `median`, `p75`, `mean`, `qty_at_min`), distribución de `time_left` (`SHORT`, `MEDIUM`, `LONG`, `VERY_LONG`), métricas de `bid` y llave determinista de variante (`variant_key`) en particiones diarias (`data/processed/pvp_archive/YYYY-MM/`), dejando el histórico listo para fases posteriores.
* **Pipeline MVP (`src/transform.py` y `src/features.py`):** Lee únicamente `house_id = 110` y los 13 materiales base de recolección mediante *predicate pushdown* y proyección de columnas en PyArrow, genera una rejilla uniforme de `1h` con *forward-fill* acotado (`limit=3`, sin *data leakage*) y construye 39 columnas de microestructura, rezagos (`1h` a `24h`), ventanas móviles causales y calendario UTC.

---

## 🏗️ Arquitectura y Estructura del Repositorio

```text
WOW_PPP/
├── config.py                        # Configuración API (Forever NA), casas PvP y lista blanca (13 ítems)
├── data/
│   ├── raw/                         # Estado If-Modified-Since y capturas crudas de prueba (ignorado por Git)
│   └── processed/                   # Salidas procesadas en Parquet ZSTD (ignorado por Git)
│       ├── pvp_archive/YYYY-MM/     # Archivo diario enriquecido (commodities & auctions, casas 110/113/116)
│       ├── hourly_market_grid.parquet # Rejilla horaria uniforme MVP (house_id=110)
│       └── market_features.parquet  # Matriz de características MVP (39 columnas)
├── src/
│   ├── extract.py                   # Ingesta horaria PvP, curvas ponderadas y archivado Parquet ZSTD
│   ├── transform.py                 # Lectura filtrada por PyArrow, limpieza y rejilla horaria (1h)
│   ├── features.py                  # Microestructura, rezagos, ventanas móviles causales y target t+h
│   ├── inspect_houses.py            # Auditoría de endpoints de reinos y precios testigo por facción
│   ├── verify_api_behavior.py       # Validación de solapamiento 0, static namespace y escalera de precios
│   └── benchmark_pvp_storage.py     # Benchmark de compresión y peso mensual en las 3 casas PvP
├── .env                             # Credenciales locales de Blizzard OAuth2 (ignorado por Git)
├── .gitignore                       # Excluye secretos, .venv, caché y datos pesados
├── .python-version                  # Versión fijada de Python (3.11)
├── pyproject.toml                   # Metadatos del proyecto y dependencias (uv)
├── uv.lock                          # Árbol de dependencias bloqueado
├── README.md                        # Documentation (English)
└── README.es.md                     # Documentación (Español)
```

### Lista Blanca MVP (`ITEM_WHITELIST` en `config.py`)
13 materiales base de recolección agrupados en 4 categorías (`ore`, `herb`, `leather`, `wood`):
* **`ore`:** *Copper Ore* (`2770`), *Tin Ore* (`2771`), *Rough Stone* (`2835`), *Coarse Stone* (`2836`)
* **`herb`:** *Peacebloom* (`2447`), *Silverleaf* (`765`), *Earthroot* (`2449`), *Mageroyal* (`785`), *Briarthorn* (`2450`)
* **`leather`:** *Ruined Leather Scraps* (`2934`), *Light Leather* (`2318`), *Medium Leather* (`2319`)
* **`wood`:** *Simple Wood* (`4470`)

---

## 📊 Esquemas de Datos

Todos los precios se almacenan como enteros en **cobre** para evitar errores de punto flotante y maximizar la compresión.

### 1. Archivo Histórico Enriquecido (`data/processed/pvp_archive/YYYY-MM/`)
* **`commodities_YYYY-MM-DD.parquet` (16 columnas):** `timestamp_utc`, `house_id` (`int16`), `item_id` (`int32`), curva de precios ponderada (`min_price`, `p10_price`, `p25_price`, `median_price`, `p75_price`, `mean_price` en `int64`), `qty_at_min`, `total_quantity`, `num_auctions` y distribución de expiración (`qty_short`, `qty_medium`, `qty_long`, `qty_very_long` en `int32`).
* **`auctions_YYYY-MM-DD.parquet` (20 columnas):** Mismas columnas anteriores más `variant_key` (`string`), `min_bid` (`int64`), `num_bid_only` (`int32`) y `qty_bid_only` (`int32`).

### 2. Rejilla Horaria MVP (`data/processed/hourly_market_grid.parquet`, 8 columnas)

| Columna | Tipo | Descripción |
| :--- | :--- | :--- |
| `timestamp_utc` | `datetime64[ns, UTC]` | Marca horaria uniforme (`1h`) en UTC. |
| `item_id` | `int32` | Identificador numérico único del objeto en Blizzard. |
| `category` | `category` | Familia del recurso (`herb`, `ore`, `leather`, `wood`). |
| `min_buyout_copper` | `int64` | Precio unitario mínimo de compra directa (*buyout*) activo. |
| `median_buyout_copper` | `int64` | Mediana ponderada por cantidad del precio unitario. |
| `total_quantity` | `int32` | Total de unidades activas publicadas en el mercado. |
| `num_auctions` | `int32` | Número total de subastas activas (concentración de oferta). |
| `is_observed` | `int8` | `1` si hubo snapshot real en esa hora; `0` si fue rellenado con *forward-fill* (`limit=3`). |

### 3. Matriz de Características MVP (`data/processed/market_features.parquet`, 39 columnas)
Construida en `src/features.py` a partir de la rejilla horaria (horizonte por defecto `h = 1`):
* **Columnas base de la rejilla (8):** `timestamp_utc`, `item_id`, `category`, `min_buyout_copper`, `median_buyout_copper`, `total_quantity`, `num_auctions`, `is_observed`.
* **Microestructura en $t$ (2):** `undercut_spread_ratio`, `avg_lot_size`.
* **Rezagos autoregresivos $t - k$ (18):** `min_price_lag_{k}h`, `median_price_lag_{k}h`, `qty_lag_{k}h` para $k \in \{1, 2, 3, 6, 12, 24\}$.
* **Retornos recientes (2):** `price_pct_change_1h`, `price_pct_change_6h`.
* **Ventanas móviles estrictamente causales (5):** `min_price_roll_mean_6h`, `min_price_roll_std_6h`, `min_price_roll_mean_24h`, `qty_roll_mean_24h`, `qty_vs_24h_mean`.
* **Calendario UTC (3):** `hour_utc`, `day_of_week`, `is_weekend`.
* **Variable objetivo (1):** `target_min_buyout_t1h` (`min_buyout_copper` desplazado $t + h$).

---

## 🛡️ Principios Metodológicos

1. **Cero Fuga de Datos (*Data Leakage*):** Todas las variables (*lags*, retornos, medias móviles) se calculan estrictamente hacia el pasado ($\le t$). Los huecos horarios se rellenan mediante *forward-fill* acotado (`limit=3`), nunca con interpolaciones futuras.
2. **Validación Estricta Fuera de Tiempo (*Out-of-Time*):** Los modelos se evaluarán exclusivamente sobre cortes cronológicos futuros, evitando particiones aleatorias.
3. **Bajo Consumo de Recursos:** Agregación vectorizada en RAM durante la captura, lectura selectiva con *predicate pushdown* en PyArrow y almacenamiento columnar `.parquet` comprimido con `zstd`.

---

## 🚀 Inicio Rápido

### 1. Requisitos previos
* [`uv`](https://docs.astral.sh/uv/) (gestiona automáticamente Python `3.11` según `.python-version` y el entorno `.venv`).
* Una cuenta de desarrollador de Blizzard y credenciales OAuth2 (`Client ID` y `Client Secret`) generadas en el [Portal de Desarrolladores de Battle.net](https://develop.battle.net/).

### 2. Instalación
```bash
git clone https://github.com/PEM02/WOW_pred_prices
cd WOW_PPP

uv sync
```

### 3. Configuración de Variables de Entorno
Crea un archivo `.env` en la raíz del proyecto con tus credenciales de la API de Blizzard:
```env
BLIZZARD_CLIENT_ID=tu_client_id_aqui
BLIZZARD_CLIENT_SECRET=tu_client_secret_aqui
BLIZZARD_REGION=us
```

### 4. Ejecución del Pipeline y Scripts de Auditoría
Ejecuta el pipeline completo paso a paso dentro del entorno gestionado por `uv`:
```bash
# 1. Ingesta horaria (actualiza data/processed/pvp_archive/YYYY-MM/)
uv run python -m src.extract

# 2. Construcción de rejilla horaria uniforme MVP (house_id=110)
uv run python -m src.transform

# 3. Generación de matriz de características y variable objetivo t+1h
uv run python -m src.features
```

Scripts auxiliares de verificación y benchmarking:
```bash
uv run python -m src.inspect_houses        # Precios testigo por facción/ruleset
uv run python -m src.verify_api_behavior   # Verificación de solapamiento 0 y escalera de precios
uv run python -m src.benchmark_pvp_storage # Benchmark de peso JSON vs. Parquet ZSTD
```

---

## 🛠️ Stack Tecnológico (Fase 1)
* **Gestión de Entorno y Paquetes:** `uv` (Python `3.11`)
* **Procesamiento de Datos:** `pandas`, `pyarrow` (Parquet `zstd`)
* **Modelado y Validación (en curso):** `scikit-learn`, `LightGBM`
* **Ingesta de API:** `requests`, `python-dotenv`
