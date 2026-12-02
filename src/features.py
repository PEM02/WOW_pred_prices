import numpy as np
import pandas as pd

import config

CLEAN_GRID_PARQUET = config.PROCESSED_DATA_DIR / "hourly_market_grid.parquet"
FEATURES_PARQUET = config.PROCESSED_DATA_DIR / "market_features.parquet"


def build_feature_matrix(
    input_path=CLEAN_GRID_PARQUET,
    output_path=FEATURES_PARQUET,
    forecast_horizon_hours: int = 1,
) -> pd.DataFrame:
    """
    Genera la matriz de características (X) mirando estrictamente hacia el pasado
    y la variable objetivo (y) desplazada hacia el futuro (t + h) por cada item_id.
    """
    if not input_path.exists():
        raise FileNotFoundError(
            f"No existe {input_path}. Ejecuta primero 'uv run python -m src.transform'."
        )

    df = pd.read_parquet(input_path)
    df = df.sort_values(["item_id", "timestamp_utc"]).reset_index(drop=True)

    grp = df.groupby("item_id", observed=True)

    # 1. Microestructura instantánea del libro de órdenes (en t)
    df["undercut_spread_ratio"] = (
        df["median_buyout_copper"] / df["min_buyout_copper"].replace(0, np.nan)
    ).astype("float32")
    df["avg_lot_size"] = (
        df["total_quantity"] / df["num_auctions"].replace(0, np.nan)
    ).astype("float32")

    # 2. Rezagos autoregresivos (estrictamente hacia el pasado: t - k)
    for lag in (1, 2, 3, 6, 12, 24):
        df[f"min_price_lag_{lag}h"] = grp["min_buyout_copper"].shift(lag).astype("float32")
        df[f"median_price_lag_{lag}h"] = grp["median_buyout_copper"].shift(lag).astype("float32")
        df[f"qty_lag_{lag}h"] = grp["total_quantity"].shift(lag).astype("float32")

    # 3. Retornos / momentum reciente (hacia el pasado)
    df["price_pct_change_1h"] = (
        (df["min_buyout_copper"] - df["min_price_lag_1h"])
        / df["min_price_lag_1h"].replace(0, np.nan)
    ).astype("float32")
    df["price_pct_change_6h"] = (
        (df["min_buyout_copper"] - df["min_price_lag_6h"])
        / df["min_price_lag_6h"].replace(0, np.nan)
    ).astype("float32")

    # 4. Ventanas móviles estrictamente causales (solo datos <= t)
    df["min_price_roll_mean_6h"] = grp["min_buyout_copper"].transform(
        lambda s: s.rolling(window=6, min_periods=1).mean()
    ).astype("float32")
    df["min_price_roll_std_6h"] = grp["min_buyout_copper"].transform(
        lambda s: s.rolling(window=6, min_periods=2).std()
    ).astype("float32")
    df["min_price_roll_mean_24h"] = grp["min_buyout_copper"].transform(
        lambda s: s.rolling(window=24, min_periods=1).mean()
    ).astype("float32")
    df["qty_roll_mean_24h"] = grp["total_quantity"].transform(
        lambda s: s.rolling(window=24, min_periods=1).mean()
    ).astype("float32")

    df["qty_vs_24h_mean"] = (
        df["total_quantity"] / df["qty_roll_mean_24h"].replace(0, np.nan)
    ).astype("float32")

    # 5. Variables de calendario y ciclos de actividad (UTC)
    ts = pd.to_datetime(df["timestamp_utc"], utc=True)
    df["hour_utc"] = ts.dt.hour.astype("int8")
    df["day_of_week"] = ts.dt.day_of_week.astype("int8")
    df["is_weekend"] = (df["day_of_week"] >= 5).astype("int8")

    # 6. Variable objetivo (Target y): precio mínimo observable en t + h horas
    target_col = f"target_min_buyout_t{forecast_horizon_hours}h"
    df[target_col] = grp["min_buyout_copper"].shift(-forecast_horizon_hours).astype("float32")

    df.to_parquet(output_path, index=False, compression="zstd")

    trainable_rows = int(df[target_col].notna().sum())
    size_kb = output_path.stat().st_size / 1024
    print(
        f"[OK] Matriz de features generada: {len(df)} filas totales "
        f"({trainable_rows} filas entrenables para horizonte +{forecast_horizon_hours}h) | "
        f"{len(df.columns)} columnas | {size_kb:.1f} KB en disco."
    )
    return df


if __name__ == "__main__":
    build_feature_matrix()