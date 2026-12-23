import pytest


@pytest.mark.parametrize("path", [
    "/", "/mm/rfq", "/mm/rfq?azienda=IRSE", "/mm/purchase-orders", "/mm/goods-receipts",
    "/mm/invoice-verification", "/materials/", "/soggetti-economici/", "/soggetti-economici/termini-pagamento",
    "/logistics/magazzino", "/logistics/magazzino-wood", "/logistics/ordini-fornitori"])
def test_ogni_pagina_si_apre(login, path):
    assert login.get(path).status_code == 200


def test_senza_accesso_si_va_al_login(client):
    assert "/auth/login" in client.get("/").location


def test_vendite_e_contabilita_non_ci_sono(login):
    for path in ("/sd/orders", "/gl/journal_entry", "/ar/customer_payment", "/paghe/"):
        assert login.get(path).status_code == 404
