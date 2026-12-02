from datetime import datetime, timezone
import io
import json
import pandas as pd
import requests

import config
from src.extract import get_access_token

PVP_RULESET_ID = 1
PVP_HOUSES = {
    110: "Alliance PvP",
    113: "Horde PvP",
    116: "Blackwater PvP",
}

TIME_LEFT_MAP = {
    "SHORT": 0,
    "MEDIUM": 1,
    "LONG": 2,
    "VERY_LONG": 3,
}

HOURS_PER_MONTH = 720
FREE_TIER_MB = 512.0


def _parquet_size_bytes(df: pd.DataFrame) -> int:
    """Mide el peso exacto en bytes de un DataFrame en Parquet con compresión ZSTD."""
    if df.empty:
        return 0
    buf = io.BytesIO()
    df.to_parquet(buf, index=False, compression="zstd")
    return buf.tell()


def _aggregate_by_item(
    df: pd.DataFrame, price_col: str, snapshot_ts: datetime
) -> pd.DataFrame:
    """
    Agrega por (house_id, item_id) calculando mínimo, mediana ponderada por unidad,
    volumen total y número de lotes sin expandir memoria RAM.
    """
    valid = df[df[price_col] > 0].sort_values(["house_id", "item_id", price_col]).copy()
    if valid.empty:
        return pd.DataFrame()

    valid["cum_qty"] = valid.groupby(["house_id", "item_id"])["quantity"].cumsum()

    totals = (
        valid.groupby(["house_id", "item_id"], as_index=False)
        .agg(
            min_price=(price_col, "min"),
            total_quantity=("quantity", "sum"),
            num_auctions=(price_col, "count"),
        )
    )

    merged = valid.merge(
        totals[["house_id", "item_id", "total_quantity"]],
        on=["house_id", "item_id"],
    )
    medians = (
        merged[merged["cum_qty"] >= (merged["total_quantity"] / 2.0)]
        .groupby(["house_id", "item_id"], as_index=False)[price_col]
        .first()
        .rename(columns={price_col: "median_price"})
    )

    agg = totals.merge(medians, on=["house_id", "item_id"])
    agg["timestamp_utc"] = pd.to_datetime(snapshot_ts, utc=True)
    agg["house_id"] = agg["house_id"].astype("int16")
    agg["item_id"] = agg["item_id"].astype("int32")
    agg["min_price"] = agg["min_price"].astype("int64")
    agg["median_price"] = agg["median_price"].astype("int64")
    agg["total_quantity"] = agg["total_quantity"].astype("int32")
    agg["num_auctions"] = agg["num_auctions"].astype("int32")

    return agg[
        [
            "timestamp_utc",
            "house_id",
            "item_id",
            "min_price",
            "median_price",
            "total_quantity",
            "num_auctions",
        ]
    ]


def run_pvp_benchmark() -> None:
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
    params = {"namespace": config.DYNAMIC_NAMESPACE}
    now_utc = datetime.now(timezone.utc)

    comm_raw_bytes = 0
    auct_raw_bytes = 0
    comm_rows = []
    auct_rows = []

    print("Descargando en memoria las 3 casas PvP (110, 113, 116)...")
    for hid, label in PVP_HOUSES.items():
        # 1. Endpoint /commodities
        c_url = f"{config.API_BASE_URL}/data/wow/ruleset/{PVP_RULESET_ID}/auctions/{hid}/commodities"
        c_resp = requests.get(c_url, headers=headers, params=params, timeout=30)
        c_resp.raise_for_status()
        comm_raw_bytes += len(c_resp.content)
        c_auctions = c_resp.json().get("auctions", [])

        for a in c_auctions:
            if "unit_price" in a:
                comm_rows.append(
                    (
                        hid,
                        a["item"]["id"],
                        a["unit_price"],
                        a["quantity"],
                        TIME_LEFT_MAP.get(a.get("time_left"), -1),
                    )
                )

        # 2. Endpoint /auctions (full)
        a_url = f"{config.API_BASE_URL}/data/wow/ruleset/{PVP_RULESET_ID}/auctions/{hid}"
        a_resp = requests.get(a_url, headers=headers, params=params, timeout=30)
        a_resp.raise_for_status()
        auct_raw_bytes += len(a_resp.content)
        a_auctions = a_resp.json().get("auctions", [])

        for a in a_auctions:
            qty = max(int(a.get("quantity", 1)), 1)
            buyout = int(a.get("buyout", 0))
            bid = int(a.get("bid", 0))
            unit_buyout = buyout // qty if buyout > 0 else 0
            auct_rows.append(
                (
                    hid,
                    a["item"]["id"],
                    unit_buyout,
                    bid,
                    qty,
                    TIME_LEFT_MAP.get(a.get("time_left"), -1),
                )
            )

        print(
            f"  - House {hid} ({label}): "
            f"{len(c_auctions):,} lotes commodities | {len(a_auctions):,} lotes full"
        )

    # Construcción de DataFrames tipados (Nivel 2: Lotes limitados)
    df_comm = pd.DataFrame(
        comm_rows,
        columns=["house_id", "item_id", "unit_price", "quantity", "time_left"],
    )
    df_comm["timestamp_utc"] = pd.to_datetime(now_utc, utc=True)
    df_comm["house_id"] = df_comm["house_id"].astype("int16")
    df_comm["item_id"] = df_comm["item_id"].astype("int32")
    df_comm["unit_price"] = df_comm["unit_price"].astype("int64")
    df_comm["quantity"] = df_comm["quantity"].astype("int32")
    df_comm["time_left"] = df_comm["time_left"].astype("int8")

    df_auct = pd.DataFrame(
        auct_rows,
        columns=["house_id", "item_id", "unit_buyout", "bid", "quantity", "time_left"],
    )
    df_auct["timestamp_utc"] = pd.to_datetime(now_utc, utc=True)
    df_auct["house_id"] = df_auct["house_id"].astype("int16")
    df_auct["item_id"] = df_auct["item_id"].astype("int32")
    df_auct["unit_buyout"] = df_auct["unit_buyout"].astype("int64")
    df_auct["bid"] = df_auct["bid"].astype("int64")
    df_auct["quantity"] = df_auct["quantity"].astype("int32")
    df_auct["time_left"] = df_auct["time_left"].astype("int8")

    # Nivel 3: Agregados completos por item_id (3 casas PvP)
    agg_comm_all = _aggregate_by_item(df_comm, "unit_price", now_utc)
    agg_auct_all = _aggregate_by_item(df_auct, "unit_buyout", now_utc)

    # Nivel 4: Agregado estricto ITEM_WHITELIST (Proyecto 1 en 3 casas PvP)
    agg_comm_wl = agg_comm_all[
        agg_comm_all["item_id"].isin(config.ITEM_WHITELIST.keys())
    ].copy()

    # Recopilación de métricas
    scenarios = [
        ("1. Crudo JSON | Commodities (3 PvP)", len(df_comm), comm_raw_bytes),
        ("1. Crudo JSON | Full Auctions (3 PvP)", len(df_auct), auct_raw_bytes),
        ("2. Lotes Limitados Parquet | Commodities", len(df_comm), _parquet_size_bytes(df_comm)),
        ("2. Lotes Limitados Parquet | Full Auctions", len(df_auct), _parquet_size_bytes(df_auct)),
        ("3. Agregado TODOS los ítems | Commodities", len(agg_comm_all), _parquet_size_bytes(agg_comm_all)),
        ("3. Agregado TODOS los ítems | Full Auctions", len(agg_auct_all), _parquet_size_bytes(agg_auct_all)),
        ("4. Agregado WHITELIST (MVP) | Commodities", len(agg_comm_wl), _parquet_size_bytes(agg_comm_wl)),
    ]

    report = []
    for name, rows, size_b in scenarios:
        kb_hour = size_b / 1024
        mb_month = (size_b * HOURS_PER_MONTH) / (1024 * 1024)
        pct_free = (mb_month / FREE_TIER_MB) * 100
        report.append(
            {
                "Escenario (Casas PvP: 110, 113, 116)": name,
                "Filas/hora": f"{rows:,}",
                "Peso/hora (KB)": round(kb_hour, 1),
                "1 Mes (MB)": round(mb_month, 2),
                "% de 512MB": f"{pct_free:.1f}%",
            }
        )

    print("\n--- Benchmark Real de Almacenamiento (Casas PvP: Alianza + Horda + Blackwater) ---")
    print(pd.DataFrame(report).to_string(index=False))

    # Totales combinados útiles para tomar la decisión
    total_n3_mb = (
        (_parquet_size_bytes(agg_comm_all) + _parquet_size_bytes(agg_auct_all))
        * HOURS_PER_MONTH
        / (1024 * 1024)
    )
    print(
        f"\nNota: La proyección '1 Mes (MB)' multiplica x720 un archivo individual "
        f"(cota superior conservadora; al apilar horas en un mismo Parquet la compresión mejora aún más).\n"
        f"-> Guardar Nivel 3 (TODOS los ítems agregados de Commodities + Full en las 3 casas PvP) "
        f"pesaría máximo ~{total_n3_mb:.2f} MB al mes."
    )


if __name__ == "__main__":
    run_pvp_benchmark()