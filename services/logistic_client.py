"""services/logistic_client.py — giacenze lette da MasterLogistic-WMS (sola lettura).

Il codice articolo di MasterBuy deve essere uguale allo SKU del WMS."""
import requests
from flask import current_app


class LogisticError(Exception):
    """Sollevata per qualunque problema nel parlare con MasterLogistic-WMS."""
    pass


def _base_url():
    url = current_app.config.get("MASTERLOGISTIC_URL", "")
    if not url:
        raise LogisticError(
            "MASTERLOGISTIC_URL non configurato. Aggiungilo nelle variabili d'ambiente "
            "(su Railway: Variables) per collegare MasterBuy a MasterLogistic-WMS."
        )
    return url


def get_magazzino(timeout=8):
    """
    Ritorna l'intera giacenza da MasterLogistic-WMS: {sku: {stock, ordinati,
    impegnato, dispo_netta, scorta_minima, stato_scorta, ...}}.
    """
    url = f"{_base_url()}/get_magazzino_wms"
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise LogisticError(f"MasterLogistic-WMS non raggiungibile ({url}): {e}")

    dati = resp.json()
    if isinstance(dati, dict) and "__errore__" in dati:
        raise LogisticError(f"MasterLogistic-WMS ha risposto con un errore: {dati['__errore__']}")
    return dati


def get_stock(sku, timeout=8):
    """
    Ritorna il dict di giacenza per UN sku (vedi get_magazzino per i campi),
    oppure None se lo sku non esiste in MasterLogistic-WMS.
    """
    magazzino = get_magazzino(timeout=timeout)
    return magazzino.get(sku)


def get_bom(sku, timeout=8):
    """
    Ritorna la distinta base (primo livello) per lo sku dato: lista di
    {codice_figlio, quantita, desc_figlio, stock_figlio, livello, note}.
    Lista vuota se lo sku non ha una distinta base registrata.
    """
    url = f"{_base_url()}/api/distinta_base"
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise LogisticError(f"MasterLogistic-WMS non raggiungibile ({url}): {e}")

    dati = resp.json()
    voce = dati.get(sku)
    if not voce:
        return []
    return voce.get("figli", [])


def get_fabbisogni_acquisto(timeout=8):
    """Ritorna solo i materiali WMS con fabbisogno di acquisto positivo."""
    magazzino = get_magazzino(timeout=timeout)
    if not isinstance(magazzino, dict):
        raise LogisticError("Risposta magazzino WMS non valida.")
    needs = []
    for sku, row in magazzino.items():
        if not isinstance(row, dict):
            continue
        try:
            qty = float(row.get("fabbisogno_netto", 0) or 0)
        except (TypeError, ValueError):
            continue
        if qty > 0:
            needs.append({"sku": sku, **row, "fabbisogno_netto": qty})
    return sorted(needs, key=lambda r: (r.get("stato_scorta") != "esaurito", r["sku"]))
