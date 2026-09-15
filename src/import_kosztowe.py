"""Import faktur kosztowych z KSeF i eksport do CSV.

Przyklad uzycia klienta: pobiera faktury zakupowe (kosztowe) z KSeF
i zapisuje je do pliku CSV gotowego do zaimportowania w ksiegowosci
lub arkuszu. Dziala od reki w trybie demo (bez KSEF_TOKEN).

Uruchomienie:
    python -m src.import_kosztowe                  # zapis do faktury_kosztowe.csv
    python -m src.import_kosztowe --output out.csv --days 60
"""

from __future__ import annotations

import argparse
import csv
import io
from datetime import date, timedelta
from typing import Iterable, Optional

try:
    from .ksef_client import KSeFClient
except ImportError:  # uruchomienie jako skrypt
    from ksef_client import KSeFClient  # type: ignore


CSV_KOLUMNY = [
    "numer_ksef",
    "numer_faktury",
    "data_wystawienia",
    "nip_sprzedawcy",
    "nazwa_sprzedawcy",
    "netto",
    "vat",
    "brutto",
    "waluta",
]


def _mapuj(faktura: dict) -> dict:
    """Znormalizuj rekord faktury KSeF do wierszy CSV."""
    return {
        "numer_ksef": faktura.get("ksefReferenceNumber", ""),
        "numer_faktury": faktura.get("invoiceNumber", ""),
        "data_wystawienia": faktura.get("issueDate", ""),
        "nip_sprzedawcy": faktura.get("sellerNip", ""),
        "nazwa_sprzedawcy": faktura.get("sellerName", ""),
        "netto": faktura.get("net", ""),
        "vat": faktura.get("vat", ""),
        "brutto": faktura.get("gross", ""),
        "waluta": faktura.get("currency", "PLN"),
    }


def do_csv(faktury: Iterable[dict]) -> str:
    """Zbuduj tresc CSV (string) z listy faktur."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_KOLUMNY, delimiter=";")
    writer.writeheader()
    for f in faktury:
        writer.writerow(_mapuj(f))
    return buf.getvalue()


def pobierz_i_eksportuj(
    output: str = "faktury_kosztowe.csv",
    days: int = 30,
    client: Optional[KSeFClient] = None,
) -> tuple[int, str]:
    """Pobierz faktury kosztowe i zapisz do CSV.

    Zwraca (liczba_faktur, sciezka_pliku).
    """
    owner = client is None
    client = client or KSeFClient()
    if owner:
        client.open_session()
    try:
        date_to = date.today()
        date_from = date_to - timedelta(days=days)
        faktury = client.query_invoices(
            date_from=date_from, date_to=date_to, subject_type="subject2"
        )
    finally:
        if owner:
            client.close_session()

    tresc = do_csv(faktury)
    with open(output, "w", encoding="utf-8", newline="") as fh:
        fh.write(tresc)
    return len(faktury), output


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import faktur kosztowych z KSeF do CSV"
    )
    parser.add_argument(
        "--output", default="faktury_kosztowe.csv", help="Plik wyjsciowy CSV"
    )
    parser.add_argument("--days", type=int, default=30, help="Zakres wstecz w dniach")
    args = parser.parse_args(argv)

    client = KSeFClient()
    tryb = "DEMO (brak KSEF_TOKEN)" if client.demo else f"REALNY ({client.env})"
    print(f"Tryb: {tryb}")

    liczba, sciezka = pobierz_i_eksportuj(args.output, args.days, client=client)
    print(f"Pobrano faktur kosztowych: {liczba}")
    print(f"Zapisano do: {sciezka}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
