import pandas as pd
import requests

import config
from src.extract import get_access_token


def check_realms_and_prices(faction: str = "Alliance") -> None:
    """
    1. Consulta si los endpoints de reinos exponen nombres y reglas (PvP/PvE).
    2. Muestra precios testigo en las casas activas de tu facción para hacer match con el juego.
    """
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
    params_static = {"namespace": config.DYNAMIC_NAMESPACE, "locale": "en_US"}

    # 1. Revisar catálogo de reinos en dynamic-forever-us
    realm_url = f"{config.API_BASE_URL}/data/wow/realm/index"
    r_resp = requests.get(realm_url, headers=headers, params=params_static, timeout=15)
    print("--- Reinos registrados en dynamic-forever-us ---")
    if r_resp.ok:
        for realm in r_resp.json().get("realms", []):
            print(f"  - ID {realm.get('id')}: {realm.get('name')} (slug: {realm.get('slug')})")
    else:
        print(f"  No disponible ({r_resp.status_code})")

    # 2. Casas activas por facción (excluyendo las vacías 112, 115, 118)
    faction_houses = {
        "Alliance": [110, 111, 119, 123],
        "Horde": [113, 114, 120, 124],
    }
    target_ids = faction_houses.get(faction, [110, 111, 119, 123])

    rows = []
    for hid in target_ids:
        url = f"{config.API_BASE_URL}/data/wow/ruleset/1/auctions/{hid}/commodities"
        resp = requests.get(
            url, headers=headers, params={"namespace": config.DYNAMIC_NAMESPACE}, timeout=30
        )
        if not resp.ok:
            continue

        auctions = resp.json().get("auctions", [])
        copper = [a for a in auctions if a.get("item", {}).get("id") == 2770]
        peacebloom = [a for a in auctions if a.get("item", {}).get("id") == 2447]

        rows.append(
            {
                "house_id": hid,
                "faction": faction,
                "copper_ore_min_copper": min((a["unit_price"] for a in copper), default=None),
                "copper_ore_total_qty": sum(a["quantity"] for a in copper),
                "peacebloom_min_copper": min((a["unit_price"] for a in peacebloom), default=None),
                "peacebloom_total_qty": sum(a["quantity"] for a in peacebloom),
            }
        )

    print(f"\n--- Precios testigo actuales ({faction}) ---")
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    # Cambia a "Horde" si juegas en la Horda
    check_realms_and_prices(faction="Alliance")