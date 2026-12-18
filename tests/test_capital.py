from __future__ import annotations

from datetime import date, datetime

import pytest

from conftest import make_export

from xtb_capital.capital import compute_capital
from xtb_capital.prices import DailyCloses, FakeProvider, PriceService
from xtb_capital.xtb import Position, XTBExport


def test_daily_capital_math(fake_price_service):
    # SAN cierra siempre a 5.0 en `san_prices`, pero el 1/5 la venta es a 6.
    # Para este test, fijamos SAN=5 todos los días.
    svc = PriceService(FakeProvider({"SAN": {date(2024, 1, d): 5.0 for d in range(1, 15)}}, currency="EUR"),
                       account_currency="EUR")
    exp = make_export()
    res = compute_capital(exp, svc, account_currency="EUR",
                          start=date(2024, 1, 1), end=date(2024, 1, 7))

    days = {d.day: d for d in res.days}
    # 1/1: solo efectivo
    assert days[date(2024, 1, 1)].total == pytest.approx(1000.0)
    assert days[date(2024, 1, 1)].cash == pytest.approx(1000.0)
    assert days[date(2024, 1, 1)].holdings_value == pytest.approx(0.0)
    assert days[date(2024, 1, 1)].net_contributed == pytest.approx(1000.0)
    # 1/2: compra 10@5 (-50) + comisión (-1); holdings 10 * close5; total ~999
    d2 = days[date(2024, 1, 2)]
    assert d2.cash == pytest.approx(949.0)
    assert d2.holdings_value == pytest.approx(50.0)
    assert d2.total == pytest.approx(999.0)
    day_json = d2.as_dict()
    assert day_json["day"] == "2024-01-02"
    assert day_json["totalValue"] == pytest.approx(999.0)
    assert len(day_json["cashMovement"]) == 2
    assert len(day_json["opens"]) == 1
    assert day_json["opens"][0]["type"] == "STD"
    assert day_json["opens"][0]["operation"] == "BUY"
    assert day_json["opens"][0]["tickerOpenValue"] == pytest.approx(5.0)
    assert day_json["opens"][0]["tickerCloseValue"] == pytest.approx(5.0)
    assert day_json["opens"][0]["units"] == pytest.approx(10.0)
    assert day_json["opens"][0]["positionValue"] == pytest.approx(50.0)
    movements = d2.as_dict()["movements"]
    assert [movement["kind"] for movement in movements] == ["position_open", "commission"]
    assert movements[0]["timestamp"] == "2024-01-02T10:30:00"
    assert movements[0]["ticker"] == "SAN"
    assert movements[0]["amount"] == pytest.approx(-50.0)
    assert movements[0]["volume"] == pytest.approx(10.0)
    assert movements[0]["price"] == pytest.approx(5.0)
    # 1/3 y 1/4 sin cambios (SAN=5)
    assert days[date(2024, 1, 3)].total == pytest.approx(999.0)
    assert days[date(2024, 1, 3)].as_dict()["movements"] == []
    assert days[date(2024, 1, 4)].total == pytest.approx(999.0)
    assert days[date(2024, 1, 4)].net_contributed == pytest.approx(1000.0)
    # 1/5: venta +60 -1; holdings 0; efectivo 1008
    d5 = days[date(2024, 1, 5)]
    assert d5.cash == pytest.approx(1008.0)
    assert d5.holdings_value == pytest.approx(0.0)
    assert d5.total == pytest.approx(1008.0)
    assert d5.as_dict()["movements"][0]["kind"] == "position_close"
    # fin de semana: sin eventos, capital constante
    assert days[date(2024, 1, 6)].total == pytest.approx(1008.0)
    assert days[date(2024, 1, 7)].total == pytest.approx(1008.0)

    s = res.summary
    assert s.capital_inicial == pytest.approx(1000.0)
    assert s.capital_final == pytest.approx(1008.0)
    assert s.absolute_change == pytest.approx(8.0)
    assert s.total_commissions == pytest.approx(-2.0)  # XTB registra comisiones con signo
    assert s.n_days == 7

    filtered_res = compute_capital(
        exp, svc, account_currency="EUR",
        start=date(2024, 1, 3), end=date(2024, 1, 4),
    )
    assert [day.net_contributed for day in filtered_res.days] == pytest.approx([1000.0, 1000.0])


def test_holdings_valued_at_day_close(fake_price_service):
    """Un activo que sube revaloriza el capital a cierre del día."""
    prices = {"SAN": {date(2024, 1, 1): 5.0, date(2024, 1, 2): 5.0,
                      date(2024, 1, 3): 10.0, date(2024, 1, 4): 10.0, date(2024, 1, 5): 6.0}}
    svc = PriceService(FakeProvider(prices, currency="EUR"), account_currency="EUR")
    exp = make_export()
    res = compute_capital(exp, svc, account_currency="EUR",
                          start=date(2024, 1, 1), end=date(2024, 1, 3))
    days = {d.day: d for d in res.days}
    # 1/3 SAN=10, sigue 10 acciones (no vendida hasta 1/5)
    assert days[date(2024, 1, 3)].holdings_value == pytest.approx(100.0)
    assert days[date(2024, 1, 3)].total == pytest.approx(949.0 + 100.0)


def test_open_positions_use_fresh_yahoo_daily_price():
    today = date.today()
    now = datetime.combine(today, datetime.min.time())

    class IntradayProvider(FakeProvider):
        name = "yahoo"

        def __init__(self):
            super().__init__({"ASML.AS": {today: 1235.0}}, currency="EUR")
            self.latest_requests = []

        def fetch_latest(self, symbol, day):
            self.latest_requests.append((symbol, day))
            return DailyCloses(symbol, {day: 1322.6}, currency="EUR")

    provider = IntradayProvider()
    service = PriceService(provider, account_currency="EUR")
    export = XTBExport(
        open_positions=[
            Position(
                ticker="ASML.NL",
                direction="BUY",
                volume=1.0,
                open_time=now,
                open_price=1235.0,
                category="STD",
            )
        ],
        open_positions_as_of=now,
    )

    result = compute_capital(export, service, start=today, end=today)

    assert provider.latest_requests == [("ASML.AS", today)]
    assert result.days[0].positions[0].price == pytest.approx(1322.6)


def test_weekend_uses_last_close(fake_price_service):
    exp = make_export()
    res = compute_capital(exp, fake_price_service, account_currency="EUR",
                          start=date(2024, 1, 5), end=date(2024, 1, 8))
    # no holdings after sell on 1/5; just check it runs
    assert len(res.days) == 4


def test_fx_conversion_to_account_currency():
    """Activo en USD, cuenta EUR: se convierte con FX diario."""
    days = [date(2024, 1, d) for d in range(1, 8)]
    data = {
        "AAPL": {d: 100.0 for d in days},          # precio USD
        "EURUSD=X": {d: 2.0 for d in days},        # 1 EUR = 2 USD  => 1 USD = 0.5 EUR
    }
    # necesitamos FX USD->EUR; Yahoo usaría USDEUR=X. Construimos ambos.
    data["USDEUR=X"] = {d: 0.5 for d in days}
    svc = PriceService(FakeProvider(data, currency="USD", currencies={"AAPL": "USD"}),
                       account_currency="EUR")

    from xtb_capital.xtb import CashOperation, Position, XTBExport
    exp = XTBExport(
        cash_operations=[CashOperation(kind="deposit", raw_type="Deposit", ticker=None,
                                       timestamp=datetime(2024, 1, 1, 9, 0), amount=100.0)],
        open_positions=[Position(ticker="AAPL", direction="BUY", volume=1,
                                 open_time=datetime(2024, 1, 1, 10, 0), open_price=100.0)],
    )
    res = compute_capital(exp, svc, account_currency="EUR", start=date(2024, 1, 1), end=date(2024, 1, 3))
    d = res.days[-1]
    # 1 acción * 100 USD * 0.5 (USD->EUR) = 50 EUR
    assert d.holdings_value == pytest.approx(50.0)
    position_movement = res.days[0].as_dict()["movements"][1]
    assert position_movement["kind"] == "position_open"
    assert position_movement["amount"] is None
    assert position_movement["price_currency"] == "USD"


def test_start_end_validation(fake_price_service):
    exp = make_export()
    with pytest.raises(ValueError):
        compute_capital(exp, fake_price_service, start=date(2024, 1, 5), end=date(2024, 1, 1))


def test_open_position_valued_each_day():
    """Posición abierta (no cerrada) sigue valorándose día a día."""
    days = [date(2024, 1, d) for d in range(1, 10)]
    prices = {"AAPL": {date(2024, 1, 1): 100.0, date(2024, 1, 2): 100.0,
                       date(2024, 1, 3): 110.0, date(2024, 1, 4): 110.0, date(2024, 1, 5): 120.0,
                       date(2024, 1, 6): 120.0, date(2024, 1, 7): 120.0, date(2024, 1, 8): 120.0,
                       date(2024, 1, 9): 120.0}}
    svc = PriceService(FakeProvider(prices, currency="EUR"), account_currency="EUR")
    from xtb_capital.xtb import CashOperation, Position, XTBExport
    exp = XTBExport(
        cash_operations=[
            CashOperation(kind="deposit", raw_type="Deposit", ticker=None,
                          timestamp=datetime(2024, 1, 1, 9, 0), amount=100.0),
            CashOperation(kind="stock_purchase", raw_type="Stock purchase", ticker="AAPL",
                          timestamp=datetime(2024, 1, 2, 10, 0), amount=-100.0),
        ],
        open_positions=[Position(ticker="AAPL", direction="BUY", volume=1,
                                 open_time=datetime(2024, 1, 2, 10, 0), open_price=100.0)],
    )
    res = compute_capital(exp, svc, account_currency="EUR", start=date(2024, 1, 2), end=date(2024, 1, 9))
    totals = {d.day: d.total for d in res.days}
    assert totals[date(2024, 1, 3)] == pytest.approx(110.0)
    assert totals[date(2024, 1, 5)] == pytest.approx(120.0)
    assert res.summary.open_positions  # sigue abierta


def test_cfd_equity_uses_unrealized_pnl_notional_and_margin_separately():
    """Un CFD aporta su P/L al capital, no el nominal ni el margen."""
    from xtb_capital.xtb import CashOperation, Position, XTBExport

    as_of = datetime(2024, 1, 3, 12, 0)
    prices = {
        "GOLD": {
            date(2024, 1, 1): 100.0,
            date(2024, 1, 2): 110.0,
            date(2024, 1, 3): 120.0,
        },
    }
    svc = PriceService(FakeProvider(prices, currency="EUR"), account_currency="EUR")
    exp = XTBExport(
        cash_operations=[
            CashOperation(kind="deposit", raw_type="Deposit", ticker=None,
                          timestamp=datetime(2024, 1, 1, 9), amount=100.0),
        ],
        open_positions=[
            Position(
                ticker="GOLD", direction="BUY", volume=0.1,
                open_time=datetime(2024, 1, 1, 10), open_price=100.0,
                category="CFD", current_price=120.0, current_value=1200.0,
                net_profit=19.0, gross_profit=20.0, margin=60.0, swap=-1.0,
                raw={"Ticker": "GOLD", "Volume": 0.1, "Open price": 100.0},
            ),
        ],
        open_positions_as_of=as_of,
    )

    result = compute_capital(exp, svc, account_currency="EUR")
    days = {day.day: day for day in result.days}
    assert days[date(2024, 1, 2)].total == pytest.approx(200.0)
    assert days[date(2024, 1, 3)].total == pytest.approx(119.0)
    assert days[date(2024, 1, 3)].holdings_value == pytest.approx(19.0)

    position = days[date(2024, 1, 3)].positions[0]
    assert position.value == pytest.approx(19.0)
    assert position.notional_value == pytest.approx(1200.0)
    assert position.margin_used == pytest.approx(60.0)
    assert result.summary.open_positions[0].value == pytest.approx(19.0)
    daily_open = days[date(2024, 1, 3)].as_dict()["opens"][0]
    assert daily_open["type"] == "CFD"
    assert daily_open["operation"] == "CALL"
    assert daily_open["tickerCloseValue"] == pytest.approx(120.0)
    assert daily_open["positionValue"] == pytest.approx(19.0)
    assert daily_open["unrealizedProfit"] == pytest.approx(19.0)
    assert daily_open["raw"]["Ticker"] == "GOLD"
    assert days[date(2024, 1, 3)].as_dict()["totalValue"] == pytest.approx(119.0)


def test_cfd_sell_uses_put_operation_in_daily_record():
    from xtb_capital.xtb import Position, XTBExport

    snapshot = datetime(2024, 1, 2, 12)
    svc = PriceService(
        FakeProvider({"GOLD": {date(2024, 1, 2): 100.0}}, currency="EUR"),
        account_currency="EUR",
    )
    export = XTBExport(
        open_positions=[
            Position(
                ticker="GOLD", direction="SELL", volume=0.1,
                open_time=datetime(2024, 1, 1, 10), open_price=100.0,
                category="CFD", current_price=100.0, current_value=1000.0,
                net_profit=0.0, margin=50.0,
            ),
        ],
        open_positions_as_of=snapshot,
    )

    result = compute_capital(export, svc, account_currency="EUR")
    daily_open = result.days[-1].as_dict()["opens"][0]
    assert daily_open["type"] == "CFD"
    assert daily_open["operation"] == "PUT"


def test_closed_cfd_realized_pl_is_not_counted_twice():
    """Al cerrar un CFD, el P/L realizado queda en efectivo, no en posiciones."""
    from xtb_capital.xtb import CashOperation, Position, XTBExport

    prices = {
        "GOLD": {
            date(2024, 1, 1): 100.0,
            date(2024, 1, 2): 110.0,
            date(2024, 1, 3): 120.0,
        },
    }
    svc = PriceService(FakeProvider(prices, currency="EUR"), account_currency="EUR")
    exp = XTBExport(
        cash_operations=[
            CashOperation(kind="deposit", raw_type="Deposit", ticker=None,
                          timestamp=datetime(2024, 1, 1, 9), amount=100.0),
            CashOperation(kind="other", raw_type="Close trade", ticker="GOLD",
                          timestamp=datetime(2024, 1, 3, 10), amount=190.0),
        ],
        closed_positions=[
            Position(
                ticker="GOLD", direction="BUY", volume=0.1,
                open_time=datetime(2024, 1, 1, 10), open_price=100.0,
                close_time=datetime(2024, 1, 3, 10), close_price=120.0,
                category="CFD", gross_profit=200.0,
            ),
        ],
    )

    result = compute_capital(exp, svc, account_currency="EUR")
    days = {day.day: day for day in result.days}
    assert days[date(2024, 1, 2)].total == pytest.approx(200.0)
    assert days[date(2024, 1, 3)].cash == pytest.approx(290.0)
    assert days[date(2024, 1, 3)].holdings_value == pytest.approx(0.0)
    assert days[date(2024, 1, 3)].total == pytest.approx(290.0)
    assert days[date(2024, 1, 3)].as_dict()["opens"] == []
