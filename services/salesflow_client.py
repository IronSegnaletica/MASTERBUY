"""services/salesflow_client.py — parametri di riordino degli articoli, scritti in SalesFlow."""
import requests
from flask import current_app


class SalesFlowError(Exception):
    pass


def configurato():
    return bool(current_app.config["SALESFLOW_URL"] and current_app.config["SALESFLOW_API_TOKEN"])


def get_parametri(piva):
    """{CODICE: {min_stock, reorder_point, reorder_min, reorder_lot, supply_days, …}}"""
    try:
        r = requests.get(current_app.config["SALESFLOW_URL"] + "/api/acquisti/articoli", params={"vat": piva}, timeout=15,
                         headers={"Authorization": f"Bearer {current_app.config['SALESFLOW_API_TOKEN']}"}, allow_redirects=False)
        if r.status_code != 200:
            raise SalesFlowError(f"SalesFlow ha risposto {r.status_code}")
        return {str(a["sku"]).strip().upper(): a for a in r.json()}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise SalesFlowError("SalesFlow non risponde") from None
