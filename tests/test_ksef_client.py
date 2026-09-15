import pytest

from src.ksef_client import (
    KSeFAuthError,
    KSeFClient,
    KSeFError,
    parse_api_error,
)


def test_tryb_demo_bez_tokena(monkeypatch):
    monkeypatch.delenv("KSEF_TOKEN", raising=False)
    c = KSeFClient(env="test")
    assert c.demo is True
    assert c.base_url.endswith("/api/v2")


def test_env_prod_url():
    c = KSeFClient(token="x", env="prod")
    assert "ksef.mf.gov.pl" in c.base_url
    assert c.demo is False


def test_env_niepoprawne():
    with pytest.raises(ValueError):
        KSeFClient(token="x", env="staging")


def test_demo_pelny_przeplyw():
    from src.fa3_builder import Faktura, Podmiot, Pozycja, build_xml
    from datetime import date
    from decimal import Decimal

    c = KSeFClient(token=None, env="test")
    c.open_session()
    assert c._session.demo

    f = Faktura(
        numer="FV/1",
        data_wystawienia=date(2026, 9, 15),
        sprzedawca=Podmiot(nip="7831827728", nazwa="FluxLab"),
        nabywca=Podmiot(nip="5252248481", nazwa="Klient"),
        pozycje=[
            Pozycja(
                nazwa="X",
                ilosc=Decimal("1"),
                cena_netto=Decimal("100"),
                stawka_vat=Decimal("23"),
            )
        ],
    )
    wynik = c.send_invoice(build_xml(f))
    assert wynik.demo
    assert wynik.status == "ACCEPTED_DEMO"

    upo = c.get_upo(wynik.element_reference)
    assert upo["status"] == "OK"
    assert upo["demo"] is True


def test_demo_query_i_fetch():
    c = KSeFClient(token=None, env="test")
    faktury = c.query_invoices()
    assert len(faktury) == 3
    ref = faktury[0]["ksefReferenceNumber"]
    xml = c.fetch_invoice(ref)
    assert "<Faktura>" in xml
    assert faktury[0]["invoiceNumber"] in xml


def test_fetch_nieznana_faktura_demo():
    c = KSeFClient(token=None, env="test")
    with pytest.raises(KSeFError):
        c.fetch_invoice("NIEISTNIEJE")


def test_parse_api_error_ksef_format():
    body = {
        "exception": {
            "exceptionDetailList": [
                {"exceptionCode": 21001, "exceptionDescription": "Nieprawidlowy token"}
            ]
        }
    }
    err = parse_api_error(403, body)
    assert isinstance(err, KSeFAuthError)
    assert err.code == "21001"
    assert "token" in str(err).lower()


def test_parse_api_error_500():
    err = parse_api_error(500, "Internal error")
    assert isinstance(err, KSeFError)
    assert not isinstance(err, KSeFAuthError)
    assert err.status == 500


def test_context_manager_demo():
    with KSeFClient(token=None, env="test") as c:
        assert c._session is not None
    assert c._session is None
