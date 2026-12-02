from datetime import datetime, timezone
import json
from pathlib import Path
import pandas as pd
import requests

import config

STATE_FILE = config.RAW_DATA_DIR / "last_modified_state.json"


def get_access_token() -> str:
    """Obtiene un token OAuth2 mediante el flujo Client Credentials."""
    if not config.CLIENT_ID or not config.CLIENT_SECRET:
        raise ValueError("Faltan BLIZZARD_CLIENT_ID o BLIZZARD_CLIENT_SECRET en .env")

    response = requests.post(
        config.OAUTH_URL,
        data={"grant_type": "client_credentials"},
        auth=(config.CLIENT_ID, config.CLIENT_SECRET),
        timeout=15,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def _load_state() -> dict:
    if not STATE_FILE.exists():
        return {}
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_state(state: dict) -> None:
    tmp_path = STATE_FILE.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    tmp_path.replace(STATE_FILE)


def _build_variant_key(item: dict) -> str:
    """Compacta context, bonus_lists y modifiers en una llave determinista por variante."""
    ctx = item.get("context")
    bonuses = item.get("bonus_lists")
    mods = item.get("modifiers")
    if ctx is None and not bonuses and not mods:
        return ""

    parts = []
    if ctx is not None:
        parts.append(f"c{ctx}")
    if bonuses:
        parts.append("b" + ",".join(str(b) for b in sorted(bonuses)))
    if mods:
        mod_pairs = []
        for m in mods:
            if isinstance(m, dict):
                mod_pairs.append((int(m.get("type", 0)), int(m.get("value", 0))))
            else:
                mod_pairs.append((0, str(m)))
        mod_pairs.sort()
        parts.append("m" + ",".join(f"{t}:{v}" for t, v in mod_pairs))
    return "|".join(parts)


def _aggregate_market_df(
    df: pd.DataFrame,
    group_cols: list[str],
    snapshot_ts: datetime,
    include_bids: bool = False,
) -> pd.DataFrame:
    """
    Agrega en memoria RAM conservando curva de precios ponderada (min, p10, p25,
    mediana, p75, media, qty_at_min), distribución de time_left y métricas de bid.
    """
    if df.empty:
        return pd.DataFrame()

    # 1. Contadores vectorizados de expiración (time_left)
    df["qty_short"] = df["quantity"].where(df["time_left"] == "SHORT", 0)
    df["qty_medium"] = df["quantity"].where(df["time_left"] == "MEDIUM", 0)
    df["qty_long"] = df["quantity"].where(df["time_left"] == "LONG", 0)
    df["qty_very_long"] = df["quantity"].where(df["time_left"] == "VERY_LONG", 0)

    agg_spec: dict[str, tuple[str, str]] = {
        "total_quantity": ("quantity", "sum"),
        "num_auctions": ("quantity", "count"),
        "qty_short": ("qty_short", "sum"),
        "qty_medium": ("qty_medium", "sum"),
        "qty_long": ("qty_long", "sum"),
        "qty_very_long": ("qty_very_long", "sum"),
    }

    if include_bids:
        df["bid_nonzero"] = df["bid"].where(df["bid"] > 0)
        df["is_bid_only"] = (df["price"] == 0).astype("int32")
        df["qty_bid_only_c"] = df["quantity"].where(df["price"] == 0, 0)
        agg_spec["min_bid"] = ("bid_nonzero", "min")
        agg_spec["num_bid_only"] = ("is_bid_only", "sum")
        agg_spec["qty_bid_only"] = ("qty_bid_only_c", "sum")

    base = df.groupby(group_cols, as_index=False, sort=False).agg(**agg_spec)

    # 2. Curva de precios ponderada por cantidad (solo lotes con precio directo > 0)
    priced = df[df["price"] > 0].sort_values(group_cols + ["price"]).copy()
    price_cols = [
        "min_price",
        "p10_price",
        "p25_price",
        "median_price",
        "p75_price",
        "mean_price",
        "qty_at_min",
    ]

    if not priced.empty:
        grp_p = priced.groupby(group_cols, sort=False)
        priced["cum_qty"] = grp_p["quantity"].cumsum()
        priced["priced_qty"] = grp_p["quantity"].transform("sum")
        priced["min_p_row"] = grp_p["price"].transform("min")
        priced["qty_at_min_c"] = priced["quantity"].where(
            priced["price"] == priced["min_p_row"], 0
        )
        priced["weighted_val"] = (
            priced["price"].astype("float64") * priced["quantity"].astype("float64")
        )

        p_stats = priced.groupby(group_cols, as_index=False, sort=False).agg(
            min_price=("price", "min"),
            qty_at_min=("qty_at_min_c", "sum"),
            priced_qty=("quantity", "sum"),
            weighted_sum=("weighted_val", "sum"),
        )
        p_stats["mean_price"] = (
            (p_stats["weighted_sum"] / p_stats["priced_qty"]).round().astype("int64")
        )
        p_stats = p_stats.drop(columns=["priced_qty", "weighted_sum"])

        for col_name, q in (
            ("p10_price", 0.10),
            ("p25_price", 0.25),
            ("median_price", 0.50),
            ("p75_price", 0.75),
        ):
            q_df = (
                priced.loc[priced["cum_qty"] >= priced["priced_qty"] * q]
                .groupby(group_cols, as_index=False, sort=False)["price"]
                .first()
                .rename(columns={"price": col_name})
            )
            p_stats = p_stats.merge(q_df, on=group_cols, how="left")

        result = base.merge(p_stats, on=group_cols, how="left")
    else:
        result = base
        for c in price_cols:
            result[c] = 0

    # 3. Tipado estricto para compresión máxima en Parquet
    result["timestamp_utc"] = pd.to_datetime(snapshot_ts, utc=True)
    result["house_id"] = result["house_id"].astype("int16")
    result["item_id"] = result["item_id"].astype("int32")

    int64_cols = [
        "min_price",
        "p10_price",
        "p25_price",
        "median_price",
        "p75_price",
        "mean_price",
    ]
    int32_cols = [
        "qty_at_min",
        "total_quantity",
        "num_auctions",
        "qty_short",
        "qty_medium",
        "qty_long",
        "qty_very_long",
    ]

    if include_bids:
        int64_cols.append("min_bid")
        int32_cols.extend(["num_bid_only", "qty_bid_only"])

    for c in int64_cols:
        result[c] = result[c].fillna(0).astype("int64")
    for c in int32_cols:
        result[c] = result[c].fillna(0).astype("int32")

    ordered_cols = (
        ["timestamp_utc"]
        + group_cols
        + [
            "min_price",
            "p10_price",
            "p25_price",
            "median_price",
            "p75_price",
            "mean_price",
            "qty_at_min",
            "total_quantity",
            "num_auctions",
            "qty_short",
            "qty_medium",
            "qty_long",
            "qty_very_long",
        ]
    )
    if include_bids:
        ordered_cols.extend(["min_bid", "num_bid_only", "qty_bid_only"])

    return result[ordered_cols]


def _append_to_daily_parquet(
    new_df: pd.DataFrame, endpoint: str, key_cols: list[str]
) -> Path:
    """Guarda o anexa en data/processed/pvp_archive/YYYY-MM/{endpoint}_YYYY-MM-DD.parquet."""
    ts = new_df["timestamp_utc"].iloc[0]
    month_dir = config.ARCHIVE_DIR / ts.strftime("%Y-%m")
    month_dir.mkdir(parents=True, exist_ok=True)
    out_path = month_dir / f"{endpoint}_{ts.strftime('%Y-%m-%d')}.parquet"

    if out_path.exists():
        existing_df = pd.read_parquet(out_path)
        combined = pd.concat([existing_df, new_df], ignore_index=True)
        combined = combined.drop_duplicates(
            subset=["timestamp_utc"] + key_cols, keep="last"
        )
    else:
        combined = new_df

    combined = combined.sort_values(key_cols + ["timestamp_utc"]).reset_index(drop=True)

    tmp_path = out_path.with_suffix(".parquet.tmp")
    combined.to_parquet(tmp_path, index=False, compression="zstd")
    tmp_path.replace(out_path)
    return out_path


def _fetch_and_store_endpoint(
    session: requests.Session,
    token: str,
    state: dict,
    ruleset_id: int,
    house_id: int,
    endpoint: str,
) -> bool:
    suffix = "/commodities" if endpoint == "commodities" else ""
    url = f"{config.API_BASE_URL}/data/wow/ruleset/{ruleset_id}/auctions/{house_id}{suffix}"
    state_key = f"r{ruleset_id}_h{house_id}_{endpoint}"
    last_modified = state.get(state_key)

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept-Encoding": "gzip",
    }
    if last_modified:
        headers["If-Modified-Since"] = last_modified

    resp = session.get(
        url,
        headers=headers,
        params={"namespace": config.DYNAMIC_NAMESPACE},
        timeout=30,
    )

    if resp.status_code == 304:
        print(f"  [304] House {house_id} | {endpoint:<11} sin cambios.")
        return False

    resp.raise_for_status()
    new_last_mod = resp.headers.get("Last-Modified")
    snapshot_ts = (
        pd.to_datetime(new_last_mod, utc=True).to_pydatetime()
        if new_last_mod
        else datetime.now(timezone.utc)
    )

    raw_auctions = resp.json().get("auctions", [])

    if endpoint == "commodities":
        rows = [
            (
                house_id,
                int(entry["item"]["id"]),
                int(entry["unit_price"]),
                int(entry.get("quantity", 1)),
                entry.get("time_left", ""),
            )
            for entry in raw_auctions
            if entry.get("item", {}).get("id") is not None and "unit_price" in entry
        ]
        raw_df = pd.DataFrame(
            rows, columns=["house_id", "item_id", "price", "quantity", "time_left"]
        )
        key_cols = ["house_id", "item_id"]
        agg_df = _aggregate_market_df(raw_df, key_cols, snapshot_ts, include_bids=False)
    else:
        rows = []
        for entry in raw_auctions:
            item = entry.get("item", {})
            item_id = item.get("id")
            if item_id is None:
                continue
            qty = max(int(entry.get("quantity", 1)), 1)
            buyout = int(entry.get("buyout", 0) or 0)
            bid = int(entry.get("bid", 0) or 0)
            unit_buyout = buyout // qty if buyout > 0 else 0
            unit_bid = bid // qty if bid > 0 else 0
            rows.append(
                (
                    house_id,
                    int(item_id),
                    _build_variant_key(item),
                    unit_buyout,
                    unit_bid,
                    qty,
                    entry.get("time_left", ""),
                )
            )
        raw_df = pd.DataFrame(
            rows,
            columns=[
                "house_id",
                "item_id",
                "variant_key",
                "price",
                "bid",
                "quantity",
                "time_left",
            ],
        )
        key_cols = ["house_id", "item_id", "variant_key"]
        agg_df = _aggregate_market_df(raw_df, key_cols, snapshot_ts, include_bids=True)

    if agg_df.empty:
        print(f"  [WARN] House {house_id} | {endpoint:<11} sin registros válidos.")
        return False

    out_path = _append_to_daily_parquet(agg_df, endpoint, key_cols)
    if new_last_mod:
        state[state_key] = new_last_mod

    size_kb = out_path.stat().st_size / 1024
    print(
        f"  [OK]  House {house_id} | {endpoint:<11} | "
        f"{len(agg_df):>6,} grupos -> {out_path.name} ({size_kb:.1f} KB)"
    )
    return True


def ingest_pvp_snapshots(
    ruleset_id: int = config.DEFAULT_RULESET_ID,
    house_ids: tuple[int, ...] = config.PVP_HOUSE_IDS,
) -> None:
    """Ingesta horaria enriquecida de las 3 casas PvP (commodities + auctions)."""
    token = get_access_token()
    state = _load_state()
    updated = False

    print(f"Iniciando ingesta PvP enriquecida (Ruleset {ruleset_id} | Casas {house_ids})...")
    with requests.Session() as session:
        for hid in house_ids:
            for endpoint in ("commodities", "auctions"):
                try:
                    if _fetch_and_store_endpoint(
                        session, token, state, ruleset_id, hid, endpoint
                    ):
                        updated = True
                except requests.RequestException as exc:
                    print(f"  [ERROR] House {hid} | {endpoint}: {exc}")

    if updated:
        _save_state(state)


if __name__ == "__main__":
    ingest_pvp_snapshots()