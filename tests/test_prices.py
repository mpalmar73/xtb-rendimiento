from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from xtb_capital.prices import (
    CsvProvider,
    DailyCloses,
    FakeProvider,
    PriceService,
    SymbolMapping,
    YahooProvider,
    load_symbol_map,
    symbol_candidates,
)


# --------------------------------------------------------------------------- #
# Símbolos
# --------------------------------------------------------------------------- #

def test_symbol_candidates_bare_ticker_first():
    cands = symbol_candidates("SAN", "yahoo", {})
    assert cands[0] == "SAN"
    assert "SAN.MC" in cands
    assert "SAN.DE" in cands


def test_symbol_candidates_symbol_map_wins():
    smap = {"SAN": SymbolMapping(symbol="SAN.MC", currency="EUR")}
    assert symbol_candidates("SAN", "yahoo", smap) == ["SAN.MC"]


def test_symbol_candidates_existing_suffix_not_extended():
    cands = symbol_candidates("SAN.MC", "yahoo", {})
    assert cands[0] == "SAN.MC"
    assert not any(c.startswith("SAN.MC.") for c in cands)


def test_load_symbol_map(tmp_path):
    csv = tmp_path / "symbol_map.csv"
    csv.write_text("ticker,symbol,currency\nSAN,SAN.MC,EUR\nAAPL,AAPL,USD\n", encoding="utf-8")
    m = load_symbol_map(csv)
    assert m["SAN"].symbol == "SAN.MC"
    assert m["SAN"].currency == "EUR"
    assert m["AAPL"].currency == "USD"


def test_load_symbol_map_missing(tmp_path):
    assert load_symbol_map(tmp_path / "nope.csv") == {}


# --------------------------------------------------------------------------- #
# Resolución con FakeProvider
# --------------------------------------------------------------------------- #

def test_resolution_tries_suffixes():
    # SAN no tiene datos; SAN.MC sí.
    data = {"SAN.MC": {date(2024, 1, 2): 5.0}}
    svc = PriceService(FakeProvider(data, currency="EUR"), account_currency="EUR")
    resolved = svc.ticker_closes("SAN", date(2024, 1, 1), date(2024, 1, 3))
    assert resolved.symbol_used == "SAN.MC"
    assert resolved.closes  # no vacío


def test_resolution_prefers_mapping():
    data = {"SAN.MC": {date(2024, 1, 2): 5.0}}
    smap = {"SAN": SymbolMapping(symbol="SAN.MC", currency="EUR")}
    svc = PriceService(FakeProvider(data, currency="EUR"), account_currency="EUR", symbol_map=smap)
    resolved = svc.ticker_closes("SAN", date(2024, 1, 1), date(2024, 1, 3))
    assert resolved.symbol_used == "SAN.MC"


def test_cache_refetches_when_latest_business_day_close_is_missing(tmp_path):
    end = date(2026, 12, 18)
    cache_file = tmp_path / "fake" / "ASML.AS.json"
    cache_file.parent.mkdir(parents=True)
    cache_file.write_text(json.dumps({
        "symbol": "ASML.AS",
        "currency": "EUR",
        "closes": {(end - timedelta(days=1)).isoformat(): 1299.0},
    }), encoding="utf-8")
    provider = FakeProvider({"ASML.AS": {end: 1322.6}}, currency="EUR")
    service = PriceService(
        provider,
        account_currency="EUR",
        cache_dir=tmp_path,
        symbol_map={"ASML.NL": SymbolMapping(symbol="ASML.AS")},
    )

    resolved = service.ticker_closes("ASML.NL", end, end)

    assert resolved.closes[end] == pytest.approx(1322.6)


def test_refresh_latest_close_uses_provider_current_daily_value(tmp_path):
    day = date(2026, 12, 18)

    class DailyProvider(FakeProvider):
        name = "yahoo"

        def __init__(self):
            super().__init__({"ASML.AS": {day: 1235.0}}, currency="EUR")
            self.latest_requests = []

        def fetch_latest(self, symbol, requested_day):
            self.latest_requests.append((symbol, requested_day))
            return DailyCloses(symbol, {requested_day: 1322.6}, currency="EUR")

    provider = DailyProvider()
    service = PriceService(
        provider,
        account_currency="EUR",
        cache_dir=tmp_path,
        symbol_map={"ASML.NL": SymbolMapping(symbol="ASML.AS")},
    )

    resolved = service.refresh_latest_close("ASML.NL", day, day)

    assert provider.latest_requests == [("ASML.AS", day)]
    assert resolved.closes[day] == pytest.approx(1322.6)
    cached = json.loads((tmp_path / "yahoo" / "ASML.AS.json").read_text(encoding="utf-8"))
    assert cached["closes"][day.isoformat()] == pytest.approx(1322.6)


def test_yahoo_fetch_latest_requests_daily_data_and_uses_latest_bar():
    day = date(2026, 12, 18)
    timestamps = [int(datetime(2026, 12, 18, 0, tzinfo=timezone.utc).timestamp())]
    payload = {"chart": {"result": [{
        "meta": {"symbol": "ASML.AS", "currency": "EUR", "exchangeTimezoneName": "Europe/Amsterdam"},
        "timestamp": timestamps,
        "indicators": {"quote": [{"close": [1322.6]}]},
    }]}}

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return payload

    class Session:
        params = None

        def get(self, url, *, params, timeout):
            self.params = params
            return Response()

    session = Session()
    closes = YahooProvider(session=session).fetch_latest("ASML.AS", day)

    assert session.params["interval"] == "1d"
    assert closes.closes == {day: pytest.approx(1322.6)}


def test_no_prices_produces_warning():
    svc = PriceService(FakeProvider({}, currency="EUR"), account_currency="EUR")
    resolved = svc.ticker_closes("ZZZ", date(2024, 1, 1), date(2024, 1, 3))
    assert resolved.closes == {}
    assert resolved.warnings


# --------------------------------------------------------------------------- #
# FX
# --------------------------------------------------------------------------- #

def test_fx_identity():
    svc = PriceService(FakeProvider({}, currency="EUR"), account_currency="EUR")
    series, warnings = svc.fx_rates("EUR", "EUR", date(2024, 1, 1), date(2024, 1, 3))
    assert series == {} and warnings == []


def test_fx_series():
    data = {"USDEUR=X": {date(2024, 1, 1): 0.9, date(2024, 1, 2): 0.92, date(2024, 1, 3): 0.91}}
    svc = PriceService(FakeProvider(data, currency="EUR"), account_currency="EUR")
    series, warnings = svc.fx_rates("USD", "EUR", date(2024, 1, 1), date(2024, 1, 3))
    assert series[date(2024, 1, 2)] == pytest.approx(0.92)


def test_fx_missing_falls_back_to_parity():
    svc = PriceService(FakeProvider({}, currency="EUR"), account_currency="EUR")
    series, warnings = svc.fx_rates("USD", "EUR", date(2024, 1, 1), date(2024, 1, 3))
    assert series == {} and warnings  # sin datos -> paridad + aviso


# --------------------------------------------------------------------------- #
# CsvProvider
# --------------------------------------------------------------------------- #

def test_csv_provider(tmp_path):
    (tmp_path / "SAN.csv").write_text(
        "date,close\n2024-01-01,5.0\n2024-01-02,5.5\n2024-01-03,6.0\n", encoding="utf-8")
    provider = CsvProvider(tmp_path)
    dc = provider.fetch_daily("SAN", date(2024, 1, 1), date(2024, 1, 5))
    assert dc.closes[date(2024, 1, 2)] == pytest.approx(5.5)
    assert len(dc.closes) == 3


def test_csv_provider_combined(tmp_path):
    (tmp_path / "prices.csv").write_text(
        "symbol,date,close,currency\nSAN,2024-01-02,5.5,EUR\nAAPL,2024-01-02,100,USD\n",
        encoding="utf-8")
    provider = CsvProvider(tmp_path)
    dc = provider.fetch_daily("SAN", date(2024, 1, 1), date(2024, 1, 5))
    assert dc.closes[date(2024, 1, 2)] == pytest.approx(5.5)
    assert dc.currency == "EUR"


def test_csv_provider_offline_service(tmp_path):
    (tmp_path / "SAN.csv").write_text("date,close\n2024-01-02,5.0\n", encoding="utf-8")
    svc = PriceService(CsvProvider(tmp_path), account_currency="EUR")
    resolved = svc.ticker_closes("SAN", date(2024, 1, 1), date(2024, 1, 3))
    assert resolved.symbol_used in ("SAN", "SAN.MC", "SAN.DE")  # se intenta SAN primero
    assert resolved.closes
