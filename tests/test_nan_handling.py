from __future__ import annotations

import math
from datetime import date

import pytest

from xtb_capital.textutils import parse_datetime, parse_number


def test_parse_number_nan_inf():
    assert parse_number(float("nan")) is None
    assert parse_number(float("inf")) is None
    assert parse_number(float("-inf")) is None
    assert parse_number("nan") is None


def test_parse_datetime_nan():
    assert parse_datetime(float("nan")) is None
    assert parse_datetime(float("nan")) is None


def test_load_xtb_with_empty_cells(tmp_path):
    """Celdas vacías (NaN de pandas) no deben contaminar el efectivo."""
    import openpyxl

    wb = openpyxl.Workbook(); wb.remove(wb.active)
    ws = wb.create_sheet("Cash Operations")
    ws.append(["Type", "Ticker", "Instrument", "Time", "Amount", "Comment", "ID"])
    ws.append(["Deposit", None, None, "2024-01-02 09:00:00", 1000.0, None, 1])
    ws.append([None, None, None, None, None, None, None])  # fila vacía
    ws.append(["Stock purchase", "SAN", "Santander", "2024-01-02 10:30:00", -50.0, None, 2])
    ws.append(["Commission", "SAN", None, "2024-01-02 10:30:00", -0.5, None, None])
    xlsx = tmp_path / "empty.xlsx"; wb.save(xlsx)

    from xtb_capital.xtb import load_xtb
    from xtb_capital.capital import compute_capital
    from xtb_capital.prices import FakeProvider, PriceService

    exp = load_xtb(xlsx)
    assert len(exp.cash_operations) == 3  # la fila vacía se ignora

    days = [date(2024, 1, d) for d in range(1, 8)]
    svc = PriceService(FakeProvider({"SAN": {d: 5.0 for d in days}}, currency="EUR"), account_currency="EUR")
    res = compute_capital(exp, svc, account_currency="EUR", start=date(2024, 1, 1), end=date(2024, 1, 7))
    # nada es NaN
    for d in res.days:
        assert not math.isnan(d.total) and not math.isnan(d.cash) and not math.isnan(d.holdings_value)
    # efectivo correcto: 1000 - 50 - 0.5
    # (sin hoja de posiciones ni volumen, no se puede valorar la posición; ver avisos)
    assert res.summary.capital_final == pytest.approx(949.5)
    assert res.warnings
