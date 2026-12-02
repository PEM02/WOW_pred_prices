import requests
import config
from src.extract import get_access_token


def verify_all() -> None:
    token = get_access_token()
    headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}

    # 1. Verificar cero solapamiento entre /commodities y /auctions en house_id=110
    comm_url = f"{config.API_BASE_URL}/data/wow/ruleset/1/auctions/110/commodities"
    auct_url = f"{config.API_BASE_URL}/data/wow/ruleset/1/auctions/110"
    params_dyn = {"namespace": config.DYNAMIC_NAMESPACE}

    comm_data = requests.get(comm_url, headers=headers, params=params_dyn, timeout=30).json()
    auct_data = requests.get(auct_url, headers=headers, params=params_dyn, timeout=30).json()

    comm_ids = {a["item"]["id"] for a in comm_data.get("auctions", [])}
    auct_ids = {a["item"]["id"] for a in auct_data.get("auctions", [])}
    overlap = comm_ids & auct_ids

    print(f"1. Ítems únicos en /commodities: {len(comm_ids)}")
    print(f"   Ítems únicos en /auctions:    {len(auct_ids)}")
    print(f"   Ítems en ambos endpoints:     {len(overlap)}")

    # 2. Probar static-forever-us para obtener metadatos fijos del Copper Ore (2770)
    item_url = f"{config.API_BASE_URL}/data/wow/item/2770"
    item_resp = requests.get(
        item_url,
        headers=headers,
        params={"namespace": config.STATIC_NAMESPACE, "locale": "es_MX"},
        timeout=15,
    )
    if item_resp.ok:
        item_json = item_resp.json()
        print(
            f"\n2. Static Namespace (ID 2770): Nombre='{item_json.get('name')}' | "
            f"Clase='{item_json.get('item_class', {}).get('name')}' | "
            f"Precio NPC={item_json.get('sell_price')} cobres"
        )

    # 3. Escalera exacta de precios (top 3 niveles) para confirmar 110 vs 111
    print("\n3. Escalera actual de Copper Ore (2770) para empatar con el juego:")
    for hid in (110, 111):
        data = (
            comm_data
            if hid == 110
            else requests.get(
                f"{config.API_BASE_URL}/data/wow/ruleset/1/auctions/{hid}/commodities",
                headers=headers,
                params=params_dyn,
                timeout=30,
            ).json()
        )
        ladder: dict[int, int] = {}
        for a in data.get("auctions", []):
            if a.get("item", {}).get("id") == 2770:
                p = a["unit_price"]
                ladder[p] = ladder.get(p, 0) + a["quantity"]
        top3 = sorted(ladder.items())[:3]
        print(f"   - House {hid} -> Top 3 (precio_cobre, cantidad_exacta): {top3}")


if __name__ == "__main__":
    verify_all()