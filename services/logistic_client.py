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


def get_magazzino(timeout=25):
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

    try:
        dati = resp.json()
    except ValueError:
        dati = None
    if not isinstance(dati, dict):
        raise LogisticError("MasterLogistic-WMS ha risposto in un formato inatteso.")
    if "__errore__" in dati:
        raise LogisticError(f"MasterLogistic-WMS ha risposto con un errore: {dati['__errore__']}")
    return dati


def get_lista_fabbisogni(timeout=25):
    """Articoli con ordini clienti o sotto scorta: esistenza, ordinato, e per
    ogni cliente quantità e data, con le distinte base già esplose."""
    url = f"{_base_url()}/api/lista_fabbisogni"
    try:
        resp = requests.get(url, params={"tutti": "1"}, timeout=timeout)
        resp.raise_for_status()
        return [r for r in resp.json()["righe"] if r.get("codice")]
    except requests.exceptions.RequestException as e:
        raise LogisticError(f"MasterLogistic-WMS non raggiungibile: {e}")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise LogisticError("MasterLogistic-WMS ha risposto in un formato inatteso.")
