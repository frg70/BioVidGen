"""ADR-0014 option B: the allowed extension pairs itself. Only the pairing route answers without the token, and only
to an allowed extension's Origin on the right Host; `BIOVIDGEN_PAIRING=manual` turns it off."""

import json
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from biovidgen.app import create_app
from biovidgen.config import Settings
from biovidgen.log import recent

from .conftest import BASE, EXT_ORIGIN


def test_be0_sec_11_automatic_pairing(settings: Settings, client: TestClient, token: str) -> None:
    """BE0-SEC-11 POST /api/v1/pair answers the token to the allowed extension's Origin only; a web page, the
    backend's own web-app origin, a missing Origin, `null`, another extension id and a wrong Host get 403 and no
    token; every other route still needs the token; each pairing is logged without the token."""
    r = client.post("/api/v1/pair", headers={"Origin": EXT_ORIGIN, "Content-Length": "0"})
    assert r.status_code == 200 and r.json() == {"token": token}
    assert r.headers["Access-Control-Allow-Origin"] == EXT_ORIGIN
    refused = [
        {"Origin": "https://evil.example"},
        {"Origin": BASE},  # the local web app is served by the backend itself and never needs this route
        {"Origin": "http://localhost:8765"},
        {},
        {"Origin": "null"},
        {"Origin": "chrome-extension://ponmlkjihgfedcbaponmlkjihgfedcba"},
        {"Origin": EXT_ORIGIN, "Host": "evil.example:8765"},
    ]
    for headers in refused:
        r = client.post("/api/v1/pair", headers={**headers, "Content-Length": "0"})
        assert r.status_code == 403, headers
        assert token not in r.text
    assert client.get("/api/v1/status", headers={"Origin": EXT_ORIGIN}).status_code == 401  # nothing else opens
    assert client.get("/api/v1/pair", headers={"Origin": EXT_ORIGIN}).status_code in (401, 405)
    logs = [e for e in recent(settings.db_path, 50) if e.op == "BE0.pair"]
    assert [e.outcome for e in logs] == ["ok"]
    assert all(token not in json.dumps(e.model_dump()) for e in recent(settings.db_path, 200))


def test_be0_sec_11_manual_pairing(settings: Settings) -> None:
    """BE0-SEC-11 with BIOVIDGEN_PAIRING=manual (shared or lab computers) the route refuses every caller; an unknown
    value stops the backend at start."""
    manual = TestClient(create_app(replace(settings, pairing="manual")), base_url=BASE)
    r = manual.post("/api/v1/pair", headers={"Origin": EXT_ORIGIN, "Content-Length": "0"})
    assert r.status_code == 403 and r.json() == {"error": "PAIRING_MANUAL"}
    with pytest.raises(ValueError):
        replace(settings, pairing="sometimes")


def test_be0_sec_11_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """BE0-SEC-11 the setting comes from BIOVIDGEN_PAIRING; automatic is the default."""
    monkeypatch.delenv("BIOVIDGEN_PAIRING", raising=False)
    assert Settings.from_env().pairing == "auto"
    monkeypatch.setenv("BIOVIDGEN_PAIRING", "manual")
    assert Settings.from_env().pairing == "manual"
