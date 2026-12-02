import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Rutas del proyecto
BASE_DIR = Path(__file__).resolve().parent
RAW_DATA_DIR = BASE_DIR / "data" / "raw"
PROCESSED_DATA_DIR = BASE_DIR / "data" / "processed"

RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)

# Credenciales y región (NA -> 'us')
CLIENT_ID = os.getenv("BLIZZARD_CLIENT_ID")
CLIENT_SECRET = os.getenv("BLIZZARD_CLIENT_SECRET")
REGION = os.getenv("BLIZZARD_REGION", "us").lower()

OAUTH_URL = "https://oauth.battle.net/token"
API_BASE_URL = f"https://{REGION}.api.blizzard.com"
DYNAMIC_NAMESPACE = f"dynamic-forever-{REGION}"
STATIC_NAMESPACE = f"static-forever-{REGION}"

# Configuración de mercado en WoW: Forever
# Fuente: https://us.forums.blizzard.com/en/blizzard/t/wow-forever-auction-api-what-do-the-5-sets-of-auction-house/60822/2
# Rulesets: 1 = PvP, 2 = Normal (PvE), 3 = Role play, 4 = Hardcore, 15 = Roleplay PvP
DEFAULT_RULESET_ID = 1
# House IDs de PVP: 110 (Alianza), 113 (Horda), 116 (Blackwater)
DEFAULT_HOUSE_ID = 110

# Las 3 casas del servidor PvP (NA) para captura histórica completa
PVP_HOUSE_IDS = (110, 113, 116)  # Alianza PvP, Horda PvP, Blackwater PvP

# Carpeta de archivo histórico particionado por mes/día
ARCHIVE_DIR = PROCESSED_DATA_DIR / "pvp_archive"
ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)

# Lista blanca de materiales base de recolección (MVP Fase 1)
# Mapeo: item_id -> (nombre_referencia, categoria_cerrada)
ITEM_WHITELIST: dict[int, tuple[str, str]] = {
    # Minerales básicos (ore)
    2770: ("Copper Ore", "ore"),
    2771: ("Tin Ore", "ore"),
    2835: ("Rough Stone", "ore"),
    2836: ("Coarse Stone", "ore"),
    # Hierbas básicas (herb)
    2447: ("Peacebloom", "herb"),
    765: ("Silverleaf", "herb"),
    2449: ("Earthroot", "herb"),
    785: ("Mageroyal", "herb"),
    2450: ("Briarthorn", "herb"),
    # Cuero ligero (leather)
    2934: ("Ruined Leather Scraps", "leather"),
    2318: ("Light Leather", "leather"),
    2319: ("Medium Leather", "leather"),
    # Madera / Leña base (wood)
    4470: ("Simple Wood", "wood"),
}