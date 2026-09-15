"""Budowanie i walidacja faktury w schemacie KSeF FA(3).

Moduł tworzy XML zgodny ze strukturą FA(3) (wersja schematu 1-0E)
na podstawie prostych obiektow Python (dataclasses). Nie jest zalezny
od zadnych bibliotek zewnetrznych, uzywa wylacznie stdlib.

Uwaga: pelna walidacja wzgledem oficjalnego XSD wymaga pliku schematu
Ministerstwa Finansow. Tutaj realizujemy walidacje strukturalna
(obecnosc wymaganych pol, poprawnosc NIP, spojnosc kwot VAT), ktora
wychwytuje typowe bledy przed wyslaniem do KSeF.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import xml.etree.ElementTree as ET

FA3_NAMESPACE = "http://crd.gov.pl/wzor/2025/06/25/13775/"
SYSTEM_INFO = "FluxLab KSeF Client"


class WalidacjaError(ValueError):
    """Blad walidacji struktury faktury FA(3)."""


def _grosze(wartosc) -> Decimal:
    """Zaokraglij do 2 miejsc po przecinku (regula groszy)."""
    return Decimal(str(wartosc)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def validate_nip(nip: str) -> bool:
    """Walidacja polskiego NIP z suma kontrolna."""
    nip = (nip or "").replace("-", "").replace(" ", "")
    if not nip.isdigit() or len(nip) != 10:
        return False
    wagi = [6, 5, 7, 2, 3, 4, 5, 6, 7]
    suma = sum(int(c) * w for c, w in zip(nip[:9], wagi))
    kontrolna = suma % 11
    if kontrolna == 10:
        return False
    return kontrolna == int(nip[9])


@dataclass
class Podmiot:
    """Sprzedawca lub nabywca faktury."""

    nip: str
    nazwa: str
    kod_kraju: str = "PL"
    adres: str = ""
    kod_pocztowy: str = ""
    miejscowosc: str = ""


@dataclass
class Pozycja:
    """Pozycja (wiersz) faktury."""

    nazwa: str
    ilosc: Decimal
    cena_netto: Decimal  # cena jednostkowa netto
    stawka_vat: Decimal  # np. 23, 8, 5, 0
    jednostka: str = "szt"

    @property
    def wartosc_netto(self) -> Decimal:
        return _grosze(Decimal(str(self.ilosc)) * Decimal(str(self.cena_netto)))

    @property
    def kwota_vat(self) -> Decimal:
        return _grosze(
            self.wartosc_netto * Decimal(str(self.stawka_vat)) / Decimal("100")
        )

    @property
    def wartosc_brutto(self) -> Decimal:
        return _grosze(self.wartosc_netto + self.kwota_vat)


@dataclass
class Faktura:
    """Model faktury FA(3)."""

    numer: str
    data_wystawienia: date
    sprzedawca: Podmiot
    nabywca: Podmiot
    pozycje: list[Pozycja] = field(default_factory=list)
    waluta: str = "PLN"
    miejsce_wystawienia: str = ""
    data_sprzedazy: Optional[date] = None

    def suma_netto(self) -> Decimal:
        return _grosze(sum((p.wartosc_netto for p in self.pozycje), Decimal("0")))

    def suma_vat(self) -> Decimal:
        return _grosze(sum((p.kwota_vat for p in self.pozycje), Decimal("0")))

    def suma_brutto(self) -> Decimal:
        return _grosze(self.suma_netto() + self.suma_vat())

    def podsumowanie_vat(self) -> dict[str, dict[str, Decimal]]:
        """Zwroc kwoty netto/vat pogrupowane po stawce VAT."""
        grupy: dict[str, dict[str, Decimal]] = {}
        for p in self.pozycje:
            klucz = str(_grosze(p.stawka_vat))
            g = grupy.setdefault(klucz, {"netto": Decimal("0"), "vat": Decimal("0")})
            g["netto"] += p.wartosc_netto
            g["vat"] += p.kwota_vat
        for g in grupy.values():
            g["netto"] = _grosze(g["netto"])
            g["vat"] = _grosze(g["vat"])
        return grupy


def validate(faktura: Faktura) -> None:
    """Walidacja strukturalna faktury. Rzuca WalidacjaError przy bledzie."""
    bledy: list[str] = []

    if not faktura.numer:
        bledy.append("Brak numeru faktury")
    if not isinstance(faktura.data_wystawienia, (date, datetime)):
        bledy.append("Data wystawienia musi byc typu date")
    if not faktura.pozycje:
        bledy.append("Faktura musi miec co najmniej jedna pozycje")

    for podmiot, rola in (
        (faktura.sprzedawca, "sprzedawca"),
        (faktura.nabywca, "nabywca"),
    ):
        if not podmiot.nazwa:
            bledy.append(f"Brak nazwy dla: {rola}")
        if podmiot.kod_kraju == "PL" and not validate_nip(podmiot.nip):
            bledy.append(f"Niepoprawny NIP ({rola}): {podmiot.nip}")

    for i, p in enumerate(faktura.pozycje, start=1):
        if not p.nazwa:
            bledy.append(f"Pozycja {i}: brak nazwy")
        if Decimal(str(p.ilosc)) <= 0:
            bledy.append(f"Pozycja {i}: ilosc musi byc dodatnia")
        if Decimal(str(p.cena_netto)) < 0:
            bledy.append(f"Pozycja {i}: cena netto nie moze byc ujemna")
        if Decimal(str(p.stawka_vat)) < 0:
            bledy.append(f"Pozycja {i}: stawka VAT nie moze byc ujemna")

    if bledy:
        raise WalidacjaError("; ".join(bledy))


def _fmt(kwota: Decimal) -> str:
    return f"{_grosze(kwota):.2f}"


def build_xml(faktura: Faktura, *, pretty: bool = True) -> str:
    """Zbuduj XML FA(3). Zwraca string XML zakodowany UTF-8-friendly."""
    validate(faktura)

    ns = FA3_NAMESPACE
    root = ET.Element("Faktura", {"xmlns": ns})

    # Naglowek
    naglowek = ET.SubElement(root, "Naglowek")
    kod = ET.SubElement(
        naglowek, "KodFormularza", {"kodSystemowy": "FA (3)", "wersjaSchemy": "1-0E"}
    )
    kod.text = "FA"
    ET.SubElement(naglowek, "WariantFormularza").text = "3"
    ET.SubElement(naglowek, "DataWytworzeniaFa").text = datetime.now().strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    ET.SubElement(naglowek, "SystemInfo").text = SYSTEM_INFO

    # Podmiot1 (sprzedawca)
    p1 = ET.SubElement(root, "Podmiot1")
    dane1 = ET.SubElement(p1, "DaneIdentyfikacyjne")
    ET.SubElement(dane1, "NIP").text = faktura.sprzedawca.nip.replace("-", "").replace(
        " ", ""
    )
    ET.SubElement(dane1, "Nazwa").text = faktura.sprzedawca.nazwa
    adr1 = ET.SubElement(p1, "Adres")
    ET.SubElement(adr1, "KodKraju").text = faktura.sprzedawca.kod_kraju
    ET.SubElement(adr1, "AdresL1").text = (
        faktura.sprzedawca.adres or faktura.sprzedawca.nazwa
    )

    # Podmiot2 (nabywca)
    p2 = ET.SubElement(root, "Podmiot2")
    dane2 = ET.SubElement(p2, "DaneIdentyfikacyjne")
    if faktura.nabywca.kod_kraju == "PL":
        ET.SubElement(dane2, "NIP").text = faktura.nabywca.nip.replace("-", "").replace(
            " ", ""
        )
    else:
        ET.SubElement(dane2, "NrID").text = faktura.nabywca.nip
    ET.SubElement(dane2, "Nazwa").text = faktura.nabywca.nazwa
    adr2 = ET.SubElement(p2, "Adres")
    ET.SubElement(adr2, "KodKraju").text = faktura.nabywca.kod_kraju
    ET.SubElement(adr2, "AdresL1").text = faktura.nabywca.adres or faktura.nabywca.nazwa

    # Fa (czesc glowna)
    fa = ET.SubElement(root, "Fa")
    ET.SubElement(fa, "KodWaluty").text = faktura.waluta
    ET.SubElement(fa, "P_1").text = faktura.data_wystawienia.strftime("%Y-%m-%d")
    if faktura.miejsce_wystawienia:
        ET.SubElement(fa, "P_1M").text = faktura.miejsce_wystawienia
    ET.SubElement(fa, "P_2").text = faktura.numer
    if faktura.data_sprzedazy:
        ET.SubElement(fa, "P_6").text = faktura.data_sprzedazy.strftime("%Y-%m-%d")

    # Podsumowanie po stawkach VAT (pola P_13_x / P_14_x wg stawki)
    grupy = faktura.podsumowanie_vat()
    mapowanie = {
        "23": ("P_13_1", "P_14_1"),
        "23.00": ("P_13_1", "P_14_1"),
        "8": ("P_13_2", "P_14_2"),
        "8.00": ("P_13_2", "P_14_2"),
        "5": ("P_13_3", "P_14_3"),
        "5.00": ("P_13_3", "P_14_3"),
        "0": ("P_13_6_1", None),
        "0.00": ("P_13_6_1", None),
    }
    for stawka, kwoty in sorted(grupy.items(), key=lambda x: -float(x[0])):
        pola = mapowanie.get(stawka)
        if pola:
            netto_tag, vat_tag = pola
            ET.SubElement(fa, netto_tag).text = _fmt(kwoty["netto"])
            if vat_tag:
                ET.SubElement(fa, vat_tag).text = _fmt(kwoty["vat"])

    ET.SubElement(fa, "P_15").text = _fmt(faktura.suma_brutto())
    ET.SubElement(fa, "RodzajFaktury").text = "VAT"

    # Wiersze faktury
    for i, p in enumerate(faktura.pozycje, start=1):
        w = ET.SubElement(fa, "FaWiersz")
        ET.SubElement(w, "NrWierszaFa").text = str(i)
        ET.SubElement(w, "P_7").text = p.nazwa
        ET.SubElement(w, "P_8A").text = p.jednostka
        ET.SubElement(w, "P_8B").text = _fmt(p.ilosc)
        ET.SubElement(w, "P_9A").text = _fmt(p.cena_netto)
        ET.SubElement(w, "P_11").text = _fmt(p.wartosc_netto)
        ET.SubElement(w, "P_12").text = _fmt(p.stawka_vat)

    if pretty:
        ET.indent(root, space="  ")
    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")


def parse_xml(xml_text: str) -> dict:
    """Sparsuj XML FA(3) do slownika (uproszczone, do importu/testow)."""
    root = ET.fromstring(xml_text)
    ns = {"fa": FA3_NAMESPACE}

    def find_text(el, path, default=""):
        found = el.find(path, ns)
        return found.text if found is not None and found.text else default

    fa = root.find("fa:Fa", ns)
    p1 = root.find("fa:Podmiot1/fa:DaneIdentyfikacyjne", ns)
    p2 = root.find("fa:Podmiot2/fa:DaneIdentyfikacyjne", ns)

    return {
        "numer": find_text(fa, "fa:P_2") if fa is not None else "",
        "data_wystawienia": find_text(fa, "fa:P_1") if fa is not None else "",
        "waluta": find_text(fa, "fa:KodWaluty", "PLN") if fa is not None else "PLN",
        "brutto": find_text(fa, "fa:P_15", "0.00") if fa is not None else "0.00",
        "sprzedawca_nip": find_text(p1, "fa:NIP") if p1 is not None else "",
        "sprzedawca_nazwa": find_text(p1, "fa:Nazwa") if p1 is not None else "",
        "nabywca_nip": find_text(p2, "fa:NIP") if p2 is not None else "",
        "nabywca_nazwa": find_text(p2, "fa:Nazwa") if p2 is not None else "",
    }
