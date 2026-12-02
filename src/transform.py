import pandas as pd

import config

CLEAN_GRID_PARQUET = config.PROCESSED_DATA_DIR / "hourly_market_grid.parquet"
VALID_CATEGORIES = ["herb", "ore", "leather", "wood"]


def _load_mvp_commodities(house_id: int) -> pd.DataFrame:
    """
    Lee únicamente la casa objetivo y la whitelist del Proyecto 1 desde el archivo
    histórico particionado, evitando cargar en RAM el resto del servidor PvP.
    """
    files = sorted(config.ARCHIVE_DIR.glob("*/commodities_*.parquet"))
    if not files:
        raise FileNotFoundError(
            f"No hay archivos en {config.ARCHIVE_DIR}. Ejecuta 'uv run python -m src.extract'."
        )

    whitelist_ids = set(config.ITEM_WHITELIST.keys())
    chunks = []
    for path in files:
        df_day = pd.read_parquet(
            path,
            engine="pyarrow",
            columns=[
                "timestamp_utc",
                "house_id",
                "item_id",
                "min_price",
                "median_price",
                "total_quantity",
                "num_auctions",
            ],
            filters=[("house_id", "==", house_id)],
        )
        df_day = df_day[df_day["item_id"].isin(whitelist_ids)]
        if not df_day.empty:
            chunks.append(df_day)

    if not chunks:
        raise ValueError(
            f"No se encontraron materiales de ITEM_WHITELIST para house_id={house_id}."
        )

    df = pd.concat(chunks, ignore_index=True)
    df = df.rename(
        columns={
            "min_price": "min_buyout_copper",
            "median_price": "median_buyout_copper",
        }
    )
    return df


def build_hourly_grid(
    house_id: int = config.DEFAULT_HOUSE_ID,
    output_path=CLEAN_GRID_PARQUET,
    ffill_limit: int = 3,
) -> pd.DataFrame:
    """
    Construye la rejilla horaria uniforme (1h) para los materiales del Proyecto 1
    en la casa seleccionada, con forward-fill acotado hacia el pasado (sin data leakage).
    """
    df = _load_mvp_commodities(house_id=house_id)

    df["hour_utc"] = pd.to_datetime(df["timestamp_utc"], utc=True).dt.floor("h")
    df = (
        df.sort_values("timestamp_utc")
        .drop_duplicates(subset=["item_id", "hour_utc"], keep="last")
        .copy()
    )

    min_hour = df["hour_utc"].min()
    max_hour = df["hour_utc"].max()
    full_hours = pd.date_range(start=min_hour, end=max_hour, freq="1h", tz="UTC")

    metric_cols = [
        "min_buyout_copper",
        "median_buyout_copper",
        "total_quantity",
        "num_auctions",
    ]

    grid_frames = []
    for item_id, (_, category) in config.ITEM_WHITELIST.items():
        item_df = df[df["item_id"] == item_id].set_index("hour_utc")[metric_cols]
        if item_df.empty:
            continue

        reindexed = item_df.reindex(full_hours)
        reindexed.index.name = "timestamp_utc"
        reindexed["is_observed"] = reindexed["min_buyout_copper"].notna().astype("int8")

        reindexed[metric_cols] = reindexed[metric_cols].ffill(limit=ffill_limit)
        reindexed["item_id"] = item_id
        reindexed["category"] = category
        grid_frames.append(reindexed.reset_index())

    grid_df = pd.concat(grid_frames, ignore_index=True)
    grid_df = grid_df.dropna(subset=["min_buyout_copper"]).copy()

    grid_df["item_id"] = grid_df["item_id"].astype("int32")
    grid_df["category"] = pd.Categorical(
        grid_df["category"], categories=VALID_CATEGORIES
    )
    grid_df["min_buyout_copper"] = grid_df["min_buyout_copper"].astype("int64")
    grid_df["median_buyout_copper"] = grid_df["median_buyout_copper"].astype("int64")
    grid_df["total_quantity"] = grid_df["total_quantity"].astype("int32")
    grid_df["num_auctions"] = grid_df["num_auctions"].astype("int32")

    cols = [
        "timestamp_utc",
        "item_id",
        "category",
        "min_buyout_copper",
        "median_buyout_copper",
        "total_quantity",
        "num_auctions",
        "is_observed",
    ]
    grid_df = (
        grid_df[cols].sort_values(["item_id", "timestamp_utc"]).reset_index(drop=True)
    )

    grid_df.to_parquet(output_path, index=False, compression="zstd")
    print(
        f"[OK] Rejilla horaria (House {house_id}): {len(grid_df)} filas | "
        f"Rango: {min_hour.isoformat()} -> {max_hour.isoformat()} | "
        f"Guardado en {output_path.name}"
    )
    return grid_df


if __name__ == "__main__":
    build_hourly_grid()