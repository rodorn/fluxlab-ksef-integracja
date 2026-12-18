# FluxLab KSeF Integracja (KSeF 2.0, API v2 + FA(3))

Klient i zestaw narzedzi do integracji z polskim Krajowym Systemem e-Faktur (KSeF 2.0).
Obsluguje API v2 oraz budowanie faktur w schemacie FA(3). Repo dziala od razu w trybie
DEMO, bez konta w KSeF, dzieki wbudowanym przykladowym danym.

## Bez instalacji

Dwa darmowe narzędzia w przeglądarce, bez rejestracji, zbudowane na tej samej wiedzy o KSeF:

- [Sprawdzenie numeru KSeF](https://fluxlab.pl/numer-ksef): suma kontrolna CRC-8, NIP sprzedawcy i data przyjęcia, także dla listy numerów z tytułów przelewów (od 2027 numer KSeF trafia do przelewu).
- [Integracja KSeF dla firm](https://fluxlab.pl/ksef-integracja): wdrożenie i integracja z KSeF.
- [KSeF od 1 stycznia 2027](https://fluxlab.pl/ksef-2027): lista zmian po końcu przepisów przejściowych, do odhaczenia, z gotową wiadomością dla klientów biura rachunkowego.

## Co to jest

- `src/ksef_client.py`, klient KSeF API v2: uwierzytelnianie tokenem, sesja
  (init, wysylka faktury, pobranie UPO), wyszukiwanie i pobieranie faktur.
  Ma retry, timeout i jednolita obsluge bledow API. Bez tokena przechodzi w tryb demo.
- `src/fa3_builder.py`, budowanie XML faktury w schemacie FA(3) z obiektow Python
  (pozycje, sprzedawca, nabywca, VAT) wraz z walidacja struktury i numeru NIP.
- `src/import_kosztowe.py`, przyklad koncowy: pobiera faktury kosztowe (zakupowe)
  i eksportuje je do pliku CSV.

## Wymagania

- Python 3.12+
- `requests` (patrz `requirements.txt`)

## Uruchomienie demo

Bez ustawionego tokena wszystko dziala na wbudowanych danych przykladowych.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# import faktur kosztowych do CSV (tryb demo)
python -m src.import_kosztowe --output faktury_kosztowe.csv --days 60
```

Budowanie faktury FA(3) z poziomu Pythona:

```python
from datetime import date
from decimal import Decimal
from src.fa3_builder import Faktura, Podmiot, Pozycja, build_xml

f = Faktura(
    numer="FV/2026/09/001",
    data_wystawienia=date(2026, 9, 15),
    sprzedawca=Podmiot(nip="7831827728", nazwa="FluxLab Pawel Iwanek"),
    nabywca=Podmiot(nip="5252248481", nazwa="Klient Sp. z o.o."),
    pozycje=[
        Pozycja(nazwa="Wdrozenie KSeF", ilosc=Decimal("1"),
                cena_netto=Decimal("5000.00"), stawka_vat=Decimal("23")),
    ],
)
print(build_xml(f))
```

Wysylka faktury i pobranie UPO (w trybie demo bez sieci):

```python
from src.ksef_client import KSeFClient

with KSeFClient() as ksef:            # brak KSEF_TOKEN => tryb demo
    wynik = ksef.send_invoice(build_xml(f))
    upo = ksef.get_upo(wynik.element_reference)
    print(wynik.status, upo["status"])
```

## Testy

```bash
pytest -q
```

CI (GitHub Actions, Python 3.12) uruchamia testy przy kazdym push i pull requescie,
patrz `.github/workflows/ci.yml`.

## Jak podpiac realny token KSeF

Klient czyta konfiguracje wylacznie ze zmiennych srodowiskowych, w kodzie nie ma
zadnych sekretow.

```bash
export KSEF_TOKEN="twoj-token-autoryzacyjny-ksef"
export KSEF_ENV="test"     # 'test' (domyslnie) albo 'prod'
python -m src.import_kosztowe --output faktury_kosztowe.csv
```

- `KSEF_ENV=test`, srodowisko testowe Ministerstwa Finansow.
- `KSEF_ENV=prod`, srodowisko produkcyjne.

Token generuje sie w aplikacji podatnika KSeF (uprawnienia do wystawiania i
przegladania faktur). URL-e bazowe API sa zebrane w `KSEF_ENDPOINTS`
w `src/ksef_client.py` i latwe do aktualizacji, gdy Ministerstwo zmieni sciezki.

## Uwaga o zgodnosci

Struktura FA(3) generowana jest zgodnie z ukladem schematu FA(3). Pelna walidacja
wzgledem oficjalnego XSD wymaga plikow schematu Ministerstwa Finansow. Modul realizuje
walidacje strukturalna (wymagane pola, poprawnosc NIP, spojnosc kwot VAT), ktora
wychwytuje typowe bledy przed wyslaniem do KSeF.

---

Zbudowane przez Pawel Iwanek, FluxLab, https://fluxlab.pl
