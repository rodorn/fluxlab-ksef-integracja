"""Klient KSeF 2.0 API v2 (Krajowy System e-Faktur).

Obsluguje:
  - uwierzytelnianie tokenem (env KSEF_TOKEN, KSEF_ENV = test/prod),
  - sesje interaktywna: init -> send invoice -> get UPO,
  - pobieranie faktur (query + fetch pojedynczej faktury),
  - retry, timeout, jednolita obsluge bledow API.

Bez ustawionego KSEF_TOKEN klient dziala w trybie DEMO na wbudowanych
przykladach, dzieki czemu repo mozna uruchomic bez konta w KSeF.

Uwaga: KSeF wystawia rozne wersje API na przestrzeni czasu. URL-e i
sciezki sa zebrane w KSEF_ENDPOINTS i latwe do aktualizacji.
"""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Optional

try:
    import requests
except ImportError:  # pragma: no cover - requests jest w requirements
    requests = None  # type: ignore


KSEF_ENDPOINTS = {
    "test": "https://ksef-test.mf.gov.pl/api/v2",
    "prod": "https://ksef.mf.gov.pl/api/v2",
}

DEFAULT_TIMEOUT = 30
MAX_RETRIES = 3
RETRY_BACKOFF = 1.5
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class KSeFError(Exception):
    """Blad zwrocony przez API KSeF lub warstwe transportu."""

    def __init__(
        self, message: str, *, status: Optional[int] = None, code: Optional[str] = None
    ):
        super().__init__(message)
        self.status = status
        self.code = code


class KSeFAuthError(KSeFError):
    """Blad uwierzytelniania (brak/niepoprawny token)."""


def parse_api_error(status: int, body: Any) -> KSeFError:
    """Zmapuj odpowiedz bledu KSeF na wyjatek KSeFError.

    KSeF zwraca zwykle strukture:
        {"exception": {"exceptionDetailList": [{"exceptionCode": ...,
                                                "exceptionDescription": ...}]}}
    """
    code = None
    message = f"HTTP {status}"
    if isinstance(body, dict):
        exc = body.get("exception") or {}
        details = exc.get("exceptionDetailList") or []
        if details:
            first = details[0]
            code = str(first.get("exceptionCode", "")) or None
            message = first.get("exceptionDescription", message)
        elif "message" in body:
            message = body["message"]
    elif isinstance(body, str) and body:
        message = body

    if status in (401, 403):
        return KSeFAuthError(message, status=status, code=code)
    return KSeFError(message, status=status, code=code)


# ---------------------------------------------------------------------------
# Dane DEMO (uzywane gdy brak KSEF_TOKEN)
# ---------------------------------------------------------------------------

_DEMO_FAKTURY_KOSZTOWE = [
    {
        "ksefReferenceNumber": "1111111111-20260110-DEMO01-AB",
        "invoiceNumber": "FV/2026/01/017",
        "issueDate": "2026-01-10",
        "sellerNip": "5252248481",
        "sellerName": "Dostawca Chmury Sp. z o.o.",
        "buyerNip": "7831827728",
        "buyerName": "FluxLab Paweł Iwanek",
        "net": "820.00",
        "vat": "188.60",
        "gross": "1008.60",
        "currency": "PLN",
    },
    {
        "ksefReferenceNumber": "2222222222-20260118-DEMO02-CD",
        "invoiceNumber": "2026/FS/455",
        "issueDate": "2026-01-18",
        "sellerNip": "1132316278",
        "sellerName": "Hosting i Serwery S.A.",
        "buyerNip": "7831827728",
        "buyerName": "FluxLab Paweł Iwanek",
        "net": "300.00",
        "vat": "69.00",
        "gross": "369.00",
        "currency": "PLN",
    },
    {
        "ksefReferenceNumber": "3333333333-20260129-DEMO03-EF",
        "invoiceNumber": "F/0091/2026",
        "issueDate": "2026-01-29",
        "sellerNip": "9512334886",
        "sellerName": "Biuro Rachunkowe Kontuar",
        "buyerNip": "7831827728",
        "buyerName": "FluxLab Paweł Iwanek",
        "net": "500.00",
        "vat": "115.00",
        "gross": "615.00",
        "currency": "PLN",
    },
]


@dataclass
class Session:
    """Aktywna sesja KSeF."""

    token: str
    reference: str
    created_at: datetime = field(default_factory=datetime.now)
    demo: bool = False


@dataclass
class SendResult:
    """Wynik wyslania faktury."""

    ksef_reference: str
    element_reference: str
    status: str
    demo: bool = False


class KSeFClient:
    """Klient KSeF API v2."""

    def __init__(
        self,
        token: Optional[str] = None,
        env: Optional[str] = None,
        *,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = MAX_RETRIES,
        session: Optional["requests.Session"] = None,
    ):
        self.token = token if token is not None else os.environ.get("KSEF_TOKEN")
        self.env = (env or os.environ.get("KSEF_ENV") or "test").lower()
        if self.env not in KSEF_ENDPOINTS:
            raise ValueError(
                f"Nieznane srodowisko KSEF_ENV={self.env!r}, dozwolone: {list(KSEF_ENDPOINTS)}"
            )
        self.base_url = KSEF_ENDPOINTS[self.env]
        self.timeout = timeout
        self.max_retries = max_retries
        self.demo = not bool(self.token)
        self._http = session or (requests.Session() if requests else None)
        self._session: Optional[Session] = None

    # -- warstwa transportu -------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        *,
        headers: Optional[dict] = None,
        json: Any = None,
        data: Any = None,
        params: Optional[dict] = None,
    ) -> Any:
        if self._http is None:
            raise KSeFError("Biblioteka requests nie jest dostepna")

        url = f"{self.base_url}{path}"
        hdrs = {"Accept": "application/json"}
        if self._session:
            hdrs["Authorization"] = f"Bearer {self._session.token}"
        if headers:
            hdrs.update(headers)

        last_exc: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self._http.request(
                    method,
                    url,
                    headers=hdrs,
                    json=json,
                    data=data,
                    params=params,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:  # timeout, connection
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(RETRY_BACKOFF**attempt)
                    continue
                raise KSeFError(f"Blad polaczenia z KSeF: {exc}") from exc

            if resp.status_code in RETRYABLE_STATUS and attempt < self.max_retries:
                time.sleep(RETRY_BACKOFF**attempt)
                continue

            if resp.status_code >= 400:
                try:
                    body = resp.json()
                except ValueError:
                    body = resp.text
                raise parse_api_error(resp.status_code, body)

            if not resp.content:
                return None
            try:
                return resp.json()
            except ValueError:
                return resp.content

        if last_exc:
            raise KSeFError(f"Wyczerpano proby: {last_exc}")
        raise KSeFError("Wyczerpano proby polaczenia z KSeF")

    # -- uwierzytelnianie / sesja ------------------------------------------

    def open_session(self) -> Session:
        """Otworz sesje interaktywna (init session).

        W trybie demo zwraca sztuczna sesje bez wywolan sieciowych.
        """
        if self.demo:
            self._session = Session(token="DEMO", reference="DEMO-SESSION", demo=True)
            return self._session

        if not self.token:
            raise KSeFAuthError("Brak KSEF_TOKEN")

        payload = {"token": self.token}
        resp = self._request(
            "POST",
            "/auth/token",
            json=payload,
            headers={"Authorization": f"Bearer {self.token}"},
        )
        access = (
            resp.get("accessToken") or resp.get("token")
            if isinstance(resp, dict)
            else None
        )
        reference = resp.get("referenceNumber", "") if isinstance(resp, dict) else ""
        if not access:
            raise KSeFAuthError("KSeF nie zwrocil tokenu sesji")
        self._session = Session(token=access, reference=reference)
        return self._session

    def close_session(self) -> None:
        """Zamknij sesje (terminate)."""
        if self._session and not self._session.demo:
            try:
                self._request("POST", "/sessions/terminate")
            except KSeFError:
                pass
        self._session = None

    def _ensure_session(self) -> Session:
        if self._session is None:
            self.open_session()
        assert self._session is not None
        return self._session

    # -- wysylka faktury ----------------------------------------------------

    def send_invoice(self, xml: str) -> SendResult:
        """Wyslij fakture (XML FA(3)) do KSeF.

        Zwraca SendResult z numerem referencyjnym elementu, ktory sluzy
        pozniej do pobrania UPO.
        """
        session = self._ensure_session()
        if session.demo:
            ref = "DEMO-" + datetime.now().strftime("%Y%m%d%H%M%S")
            return SendResult(
                ksef_reference="",
                element_reference=ref,
                status="ACCEPTED_DEMO",
                demo=True,
            )

        encoded = base64.b64encode(xml.encode("utf-8")).decode("ascii")
        payload = {"invoiceBody": encoded}
        resp = self._request("POST", "/sessions/online/invoices", json=payload)
        if not isinstance(resp, dict):
            raise KSeFError("Nieoczekiwana odpowiedz przy wysylce faktury")
        return SendResult(
            ksef_reference=resp.get("ksefReferenceNumber", ""),
            element_reference=resp.get("referenceNumber", ""),
            status=resp.get("status", "PENDING"),
        )

    def get_upo(
        self, element_reference: str, *, wait: bool = True, max_wait: int = 60
    ) -> dict:
        """Pobierz UPO (Urzedowe Poswiadczenie Odbioru) dla wyslanej faktury."""
        session = self._ensure_session()
        if session.demo:
            return {
                "status": "OK",
                "demo": True,
                "referenceNumber": element_reference,
                "ksefReferenceNumber": element_reference.replace(
                    "DEMO-", "1111111111-"
                ),
                "upo": "<UPO>DEMO potwierdzenie odbioru faktury</UPO>",
                "acquisitionTimestamp": datetime.now().isoformat(),
            }

        deadline = time.time() + max_wait
        while True:
            resp = self._request(
                "GET", f"/sessions/online/invoices/{element_reference}/upo"
            )
            if isinstance(resp, dict):
                status = resp.get("status", "")
                if status in ("OK", "ACCEPTED", "200") or resp.get("upo"):
                    return resp
                if not wait or time.time() > deadline:
                    return resp
            if not wait or time.time() > deadline:
                return resp if isinstance(resp, dict) else {"status": "TIMEOUT"}
            time.sleep(2)

    # -- pobieranie faktur --------------------------------------------------

    def query_invoices(
        self,
        *,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        subject_type: str = "subject2",
    ) -> list[dict]:
        """Wyszukaj faktury w zadanym zakresie dat.

        subject_type:
            'subject1' = faktury sprzedazowe (jestesmy sprzedawca),
            'subject2' = faktury zakupowe/kosztowe (jestesmy nabywca).
        """
        session = self._ensure_session()
        if session.demo:
            return list(_DEMO_FAKTURY_KOSZTOWE)

        if date_to is None:
            date_to = date.today()
        if date_from is None:
            date_from = date_to - timedelta(days=30)

        payload = {
            "queryCriteria": {
                "subjectType": subject_type,
                "invoicingDateFrom": date_from.strftime("%Y-%m-%dT00:00:00Z"),
                "invoicingDateTo": date_to.strftime("%Y-%m-%dT23:59:59Z"),
            }
        }
        wyniki: list[dict] = []
        offset = 0
        while True:
            resp = self._request(
                "POST",
                "/invoices/query",
                json=payload,
                params={"pageOffset": offset, "pageSize": 100},
            )
            if not isinstance(resp, dict):
                break
            paczka = resp.get("invoiceHeaderList") or resp.get("invoices") or []
            wyniki.extend(paczka)
            if len(paczka) < 100:
                break
            offset += 1
        return wyniki

    def fetch_invoice(self, ksef_reference: str) -> str:
        """Pobierz tresc (XML) pojedynczej faktury po numerze KSeF."""
        session = self._ensure_session()
        if session.demo:
            for f in _DEMO_FAKTURY_KOSZTOWE:
                if f["ksefReferenceNumber"] == ksef_reference:
                    return _demo_invoice_xml(f)
            raise KSeFError(f"Brak faktury demo: {ksef_reference}")

        resp = self._request("GET", f"/invoices/{ksef_reference}")
        if isinstance(resp, (bytes, bytearray)):
            return resp.decode("utf-8")
        if isinstance(resp, dict) and "invoiceBody" in resp:
            return base64.b64decode(resp["invoiceBody"]).decode("utf-8")
        if isinstance(resp, str):
            return resp
        raise KSeFError("Nie udalo sie pobrac tresci faktury")

    def __enter__(self) -> "KSeFClient":
        self.open_session()
        return self

    def __exit__(self, *exc) -> None:
        self.close_session()


def _demo_invoice_xml(f: dict) -> str:
    """Minimalny XML faktury demo (do fetch_invoice w trybie demo)."""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<Faktura>\n"
        f"  <Numer>{f['invoiceNumber']}</Numer>\n"
        f"  <DataWystawienia>{f['issueDate']}</DataWystawienia>\n"
        f'  <Sprzedawca nip="{f["sellerNip"]}">{f["sellerName"]}</Sprzedawca>\n'
        f'  <Nabywca nip="{f["buyerNip"]}">{f["buyerName"]}</Nabywca>\n'
        f"  <Netto>{f['net']}</Netto>\n"
        f"  <VAT>{f['vat']}</VAT>\n"
        f"  <Brutto>{f['gross']}</Brutto>\n"
        f"</Faktura>\n"
    )
