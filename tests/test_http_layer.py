"""Testy warstwy HTTP: retry, timeout, mapowanie bledow API."""

import requests

from src.ksef_client import KSeFAuthError, KSeFClient, KSeFError, Session


class FakeResponse:
    def __init__(self, status_code, json_data=None, text="", content=b"x"):
        self.status_code = status_code
        self._json = json_data
        self.text = text
        self.content = content if content else (b"x" if json_data else b"")

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class FakeSession:
    """Zwraca kolejne odpowiedzi/wyjatki z listy przy kazdym request()."""

    def __init__(self, kolejka):
        self.kolejka = list(kolejka)
        self.calls = 0

    def request(self, *args, **kwargs):
        self.calls += 1
        item = self.kolejka.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _klient(fake, max_retries=3):
    c = KSeFClient(token="TESTTOKEN", env="test", max_retries=max_retries, session=fake)
    c._session = Session(token="ACCESS", reference="REF")
    return c


def test_retry_na_500_potem_sukces():
    fake = FakeSession(
        [
            FakeResponse(500, text="err"),
            FakeResponse(200, json_data={"ok": True}),
        ]
    )
    c = _klient(fake)
    wynik = c._request("GET", "/coś")
    assert wynik == {"ok": True}
    assert fake.calls == 2


def test_retry_wyczerpany_rzuca():
    fake = FakeSession(
        [
            FakeResponse(503),
            FakeResponse(503),
            FakeResponse(503),
        ]
    )
    c = _klient(fake, max_retries=3)
    try:
        c._request("GET", "/x")
        assert False, "powinno rzucic"
    except KSeFError as e:
        assert e.status == 503


def test_timeout_retry_potem_blad():
    fake = FakeSession(
        [
            requests.exceptions.Timeout("timeout"),
            requests.exceptions.ConnectionError("conn"),
            requests.exceptions.Timeout("timeout2"),
        ]
    )
    c = _klient(fake, max_retries=3)
    try:
        c._request("GET", "/x")
        assert False
    except KSeFError as e:
        assert "polaczenia" in str(e).lower() or "proby" in str(e).lower()


def test_403_mapuje_na_auth_error():
    body = {
        "exception": {
            "exceptionDetailList": [
                {"exceptionCode": 21001, "exceptionDescription": "Zly token"}
            ]
        }
    }
    fake = FakeSession([FakeResponse(403, json_data=body)])
    c = _klient(fake)
    try:
        c._request("GET", "/x")
        assert False
    except KSeFAuthError as e:
        assert e.code == "21001"


def test_pusta_odpowiedz_zwraca_none():
    fake = FakeSession([FakeResponse(204, content=b"")])
    c = _klient(fake)
    assert c._request("POST", "/x") is None
