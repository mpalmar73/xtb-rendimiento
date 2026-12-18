from __future__ import annotations

from types import SimpleNamespace

import server
from xtb_capital.prices import load_symbol_map


def test_symbol_mapping_api_saves_persistent_csv_and_regenerates(monkeypatch, tmp_path):
    map_file = tmp_path / "persistent" / "symbol_map.csv"
    monkeypatch.setattr(server, "SYMBOL_MAP_FILE", map_file)
    monkeypatch.setattr(server, "run_regenerate", lambda: {"ok": True})
    client = server.app.test_client()

    response = client.put(
        "/api/symbol-mappings",
        json={"mappings": [{"ticker": "SAN", "symbol": "SAN.MC", "currency": "EUR"}]},
    )

    assert response.status_code == 200
    assert response.json["regenerated"]["ok"] is True
    assert load_symbol_map(map_file)["SAN"].symbol == "SAN.MC"
    assert load_symbol_map(map_file)["SAN"].currency == "EUR"
    assert client.get("/api/symbol-mappings").json["mappings"] == [
        {"ticker": "SAN", "symbol": "SAN.MC", "currency": "EUR"}
    ]


def test_symbol_mapping_api_rejects_duplicate_tickers(monkeypatch, tmp_path):
    map_file = tmp_path / "symbol_map.csv"
    monkeypatch.setattr(server, "SYMBOL_MAP_FILE", map_file)
    client = server.app.test_client()

    response = client.put(
        "/api/symbol-mappings",
        json={"mappings": [
            {"ticker": "SAN", "symbol": "SAN.MC"},
            {"ticker": "san", "symbol": "SAN"},
        ]},
    )

    assert response.status_code == 400
    assert "repetido" in response.json["error"]
    assert not map_file.exists()


def test_regeneration_passes_configured_symbol_map(monkeypatch, tmp_path):
    map_file = tmp_path / "symbol_map.csv"
    monkeypatch.setattr(server, "SYMBOL_MAP_FILE", map_file)
    captured: dict = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(server.subprocess, "run", fake_run)

    result = server.run_regenerate()

    assert result["ok"] is True
    assert captured["command"][2:4] == ["--end", "today"]
    assert captured["command"][-2:] == ["--symbol-map", str(map_file)]
