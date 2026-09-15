"""Konfiguracja pytest: sciezka importu + przyspieszenie retry w testach."""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))


@pytest.fixture(autouse=True)
def _bez_realnego_sleep(monkeypatch):
    """Nie czekaj realnie na backoff retry podczas testow."""
    import src.ksef_client as kc

    monkeypatch.setattr(kc.time, "sleep", lambda *_: None)
