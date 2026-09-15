from datetime import date
from decimal import Decimal

import pytest

from src.fa3_builder import (
    Faktura,
    Podmiot,
    Pozycja,
    WalidacjaError,
    build_xml,
    parse_xml,
    validate_nip,
)


def przyklad_faktura() -> Faktura:
    return Faktura(
        numer="FV/2026/09/001",
        data_wystawienia=date(2026, 9, 15),
        miejsce_wystawienia="Grodzisk Mazowiecki",
        sprzedawca=Podmiot(nip="7831827728", nazwa="FluxLab Paweł Iwanek"),
        nabywca=Podmiot(nip="5252248481", nazwa="Klient Sp. z o.o."),
        pozycje=[
            Pozycja(
                nazwa="Wdrozenie KSeF",
                ilosc=Decimal("1"),
                cena_netto=Decimal("5000.00"),
                stawka_vat=Decimal("23"),
            ),
            Pozycja(
                nazwa="Szkolenie",
                ilosc=Decimal("2"),
                cena_netto=Decimal("500.00"),
                stawka_vat=Decimal("23"),
            ),
        ],
    )


def test_validate_nip():
    assert validate_nip("7831827728")
    assert validate_nip("525-224-84-81")
    assert not validate_nip("1234567890")
    assert not validate_nip("123")
    assert not validate_nip("")


def test_sumy_faktury():
    f = przyklad_faktura()
    assert f.suma_netto() == Decimal("6000.00")
    assert f.suma_vat() == Decimal("1380.00")
    assert f.suma_brutto() == Decimal("7380.00")


def test_pozycja_kwoty():
    p = Pozycja(
        nazwa="X",
        ilosc=Decimal("3"),
        cena_netto=Decimal("10.00"),
        stawka_vat=Decimal("23"),
    )
    assert p.wartosc_netto == Decimal("30.00")
    assert p.kwota_vat == Decimal("6.90")
    assert p.wartosc_brutto == Decimal("36.90")


def test_build_xml_struktura():
    f = przyklad_faktura()
    xml = build_xml(f)
    assert xml.startswith("<?xml")
    assert "FA (3)" in xml
    assert "FV/2026/09/001" in xml
    assert "7831827728" in xml
    assert "<P_15>7380.00</P_15>" in xml
    assert xml.count("<FaWiersz>") == 2


def test_build_xml_roundtrip_parse():
    f = przyklad_faktura()
    xml = build_xml(f)
    dane = parse_xml(xml)
    assert dane["numer"] == "FV/2026/09/001"
    assert dane["sprzedawca_nip"] == "7831827728"
    assert dane["nabywca_nazwa"] == "Klient Sp. z o.o."
    assert dane["brutto"] == "7380.00"


def test_walidacja_brak_pozycji():
    f = przyklad_faktura()
    f.pozycje = []
    with pytest.raises(WalidacjaError):
        build_xml(f)


def test_walidacja_zly_nip():
    f = przyklad_faktura()
    f.sprzedawca = Podmiot(nip="1234567890", nazwa="Zly NIP")
    with pytest.raises(WalidacjaError):
        validate_zly(f)


def validate_zly(f):
    from src.fa3_builder import validate

    validate(f)


def test_podsumowanie_vat_grupy():
    f = przyklad_faktura()
    f.pozycje.append(
        Pozycja(
            nazwa="Ksiazka",
            ilosc=Decimal("1"),
            cena_netto=Decimal("100.00"),
            stawka_vat=Decimal("5"),
        )
    )
    grupy = f.podsumowanie_vat()
    assert grupy["23.00"]["netto"] == Decimal("6000.00")
    assert grupy["5.00"]["netto"] == Decimal("100.00")
    assert grupy["5.00"]["vat"] == Decimal("5.00")
