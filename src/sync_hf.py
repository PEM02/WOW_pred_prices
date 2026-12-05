from datetime import datetime, timedelta, timezone
import os
import sys
from pathlib import Path
from huggingface_hub import HfApi, snapshot_download

import config  


def _get_hf_config() -> tuple[HfApi, str]:
    token = os.getenv("HF_TOKEN")
    repo_id = os.getenv("HF_DATASET_REPO")
    if not token or not repo_id:
        raise ValueError("Faltan HF_TOKEN o HF_DATASET_REPO en las variables de entorno.")
    return HfApi(token=token), repo_id


def pull_today() -> None:
    """
    Descarga de Hugging Face el estado If-Modified-Since y los archivos Parquet
    de ayer y hoy (UTC) para evitar cortes al cruzar medianoche.
    """
    api, repo_id = _get_hf_config()
    config.RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
    config.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

    now_utc = datetime.now(timezone.utc)
    dates_to_check = [now_utc - timedelta(days=1), now_utc]

    targets: list[tuple[str, Path]] = [
        ("raw/last_modified_state.json", config.RAW_DATA_DIR.parent),
    ]
    for dt in dates_to_check:
        month_str = dt.strftime("%Y-%m")
        day_str = dt.strftime("%Y-%m-%d")
        for endpoint in ("commodities", "auctions"):
            remote_file = f"pvp_archive/{month_str}/{endpoint}_{day_str}.parquet"
            targets.append((remote_file, config.PROCESSED_DATA_DIR))

    for remote_path, local_base in targets:
        try:
            api.hf_hub_download(
                repo_id=repo_id,
                repo_type="dataset",
                filename=remote_path,
                local_dir=local_base,
            )
            print(f"  [HF PULL] Descargado: {remote_path}")
        except Exception as exc:
            # Es normal que un archivo aún no exista en el primer día o al cambiar de día
            if "404" in str(exc) or "EntryNotFound" in type(exc).__name__:
                print(f"  [HF PULL] Aún no existe en remoto (se creará): {remote_path}")
            else:
                raise


def push_today() -> None:
    """Sube a Hugging Face el estado actualizado y los Parquet presentes en disco."""
    api, repo_id = _get_hf_config()

    state_path = config.RAW_DATA_DIR / "last_modified_state.json"
    if state_path.exists():
        api.upload_file(
            path_or_fileobj=state_path,
            path_in_repo="raw/last_modified_state.json",
            repo_id=repo_id,
            repo_type="dataset",
            commit_message="chore: update last_modified_state",
        )
        print("  [HF PUSH] Subido: raw/last_modified_state.json")

    parquet_files = sorted(config.ARCHIVE_DIR.glob("*/*.parquet"))
    for local_file in parquet_files:
        rel_path = local_file.relative_to(config.PROCESSED_DATA_DIR).as_posix()
        api.upload_file(
            path_or_fileobj=local_file,
            path_in_repo=rel_path,
            repo_id=repo_id,
            repo_type="dataset",
            commit_message=f"data: update {local_file.name}",
        )
        print(f"  [HF PUSH] Subido: {rel_path}")


def download_all() -> None:
    """Descarga todo el historial pvp_archive desde Hugging Face a tu PC local."""
    _, repo_id = _get_hf_config()
    token = os.getenv("HF_TOKEN")
    config.PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Descargando historial completo desde {repo_id}...")
    snapshot_download(
        repo_id=repo_id,
        repo_type="dataset",
        token=token,
        allow_patterns="pvp_archive/**",
        local_dir=config.PROCESSED_DATA_DIR,
    )
    print(f"[OK] Historial sincronizado en {config.ARCHIVE_DIR}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Uso: python -m src.sync_hf [pull-today | push-today | download-all]")

    command = sys.argv[1]
    if command == "pull-today":
        pull_today()
    elif command == "push-today":
        push_today()
    elif command == "download-all":
        download_all()
    else:
        raise SystemExit(f"Comando desconocido: {command}")