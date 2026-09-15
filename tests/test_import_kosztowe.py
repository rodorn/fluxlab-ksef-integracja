import csv
import io

from src.import_kosztowe import CSV_KOLUMNY, do_csv, pobierz_i_eksportuj
from src.ksef_client import KSeFClient


def test_do_csv_naglowek_i_wiersze():
    faktury = [
        {
            "ksefReferenceNumber": "111-DEMO",
            "invoiceNumber": "FV/1",
            "issueDate": "2026-01-10",
            "sellerNip": "5252248481",
            "sellerName": "Dostawca",
            "net": "100.00",
            "vat": "23.00",
            "gross": "123.00",
            "currency": "PLN",
        }
    ]
    tresc = do_csv(faktury)
    reader = list(csv.DictReader(io.StringIO(tresc), delimiter=";"))
    assert list(reader[0].keys()) == CSV_KOLUMNY
    assert reader[0]["numer_faktury"] == "FV/1"
    assert reader[0]["brutto"] == "123.00"


def test_eksport_demo_do_pliku(tmp_path):
    out = tmp_path / "koszty.csv"
    c = KSeFClient(token=None, env="test")
    liczba, sciezka = pobierz_i_eksportuj(str(out), days=30, client=c)
    assert liczba == 3
    assert out.exists()
    tresc = out.read_text(encoding="utf-8")
    reader = list(csv.DictReader(io.StringIO(tresc), delimiter=";"))
    assert len(reader) == 3
    assert all(w["nip_sprzedawcy"] for w in reader)
