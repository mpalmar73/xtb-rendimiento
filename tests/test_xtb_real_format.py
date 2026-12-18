"""Regresión contra la estructura REAL de XTB observada en exportaciones.

Detalles clave que aparecen en XTB real:
- 4 filas de título antes de la cabecera.
- Columna `Instrument` (nombre) SEPARADA de `Ticker` (símbolo), Instrument primero.
- `Instrument/Position` en Posiciones abiertas.
- Tipos reales: Deposit/Withdrawal/Stock purchase/Stock sell/Dividend/
  Free funds interest/Free funds interest tax/Withholding tax/Tax IFTT/Transfer/Total.
- Fila `Total` al final de Operaciones de efectivo.
- Tickers con bolsa: BBVA.ES, SAN1.ES, IBE1.ES, ASML.NL, HEN3.DE, SAF.FR, NOS.PT, AIR.ES, AIR.FR...
- Sin filas de `Commission` en efectivo; comisión en columna `Commission` y dentro de `Amount`.
"""
from __future__ import annotations

from datetime import datetime

import openpyxl
import pytest

from xtb_capital.xtb import OperationKind as K, classify_operation, load_xtb


def _write(path, sheets):
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)


def test_real_xtb_instrument_vs_ticker(tmp_path):
    """`Instrument` (nombre) no debe ganar sobre `Ticker` (símbolo)."""
    xlsx = tmp_path / "real.xlsx"
    _write(xlsx, {
        "Cash Operations": [
            ["Account number", 50800779, None, None, None, None, None, None, None, None],
            ["Cash Operations", None, None, None, None, None, None, None, None, None],
            ["Date from (UTC)", "2006-01-01 00:00:00", None, None, None, None, None, None, None, None],
            ["Date to (UTC)", "2026-12-04 10:13:24.815000", None, None, None, None, None, None, None, None],
            ["Type", "Instrument", "Ticker", "Category", "Time", "Amount", "ID", "Comment", "Product", "Position ID"],
            ["Stock purchase", "Airbus", "AIR.FR", "STOCK", "2025-04-01 10:00:00", -1500.0, 1, "OPEN BUY 10 @ 150.00", "My Trades", 1],
        ],
        "Closed Positions": [
            ["Account number", 50800779] + [None]*23,
            ["Closed Positions"] + [None]*24,
            ["Date from (UTC)", "2006-01-01 00:00:00"] + [None]*23,
            ["Date to (UTC)", "2026-12-04 10:13:24.815000"] + [None]*23,
            ["Instrument", "Ticker", "Category", "Type", "Volume", "Open Price", "Open Time (UTC)",
             "Close Price", "Close Time (UTC)", "Product", "Profit/Loss", "Gross Profit", "Purchase Value",
             "Sale Value", "Stop Loss", "Take Profit", "Commission", "Margin", "Swap", "Rollover",
             "Open Conversion Rate", "Close Conversion Rate", "Close Origin", "Position ID", "Comment"],
            ["Airbus", "AIR.FR", "STOCK", "BUY", 10, 150.0, "2025-04-01 10:00:00", 154.72, "2025-04-04 08:52:30", "My Trades", 47.2, 47.2, 1500, 1547.2, None, None, 0, None, None, None, None, None, "xStation5", 1, None],
        ],
        "Open Positions": [
            ["Account number", 50800779] + [None]*17,
            ["Open Positions"] + [None]*18,
            ["Data as of report generated", "2026-12-04 10:13:26.634000"] + [None]*17,
            ["Product", "Metric", "Amount", "Currency"] + [None]*15,
            ["My Trades", "Open position value", 0, "EUR"] + [None]*15,
            ["My Trades", "Open position profit", 0, "EUR"] + [None]*15,
            [None]*19,
            ["Note Summary values and open positions are shown as of the report generation time"] + [None]*18,
            ["Product", "Instrument/Position", "Ticker", "Category", "Type", "Volume", "Value", "Current price",
             "Open price", "Open time (UTC)", "Stop Loss", "Take Profit", "Net Profit %", "Net Profit",
             "Gross Profit", "Margin", "Open Commission", "Swap", "Rollover"],
            ["My Trades", "GOLD", "GOLD", "CFD", None, 0.006, 2275.74, 3792.85,
             None, None, None, None, None, None, None, None, None, None, None],
            ["My Trades", "GOLD", "GOLD", None, "BUY", 0.001, 379.29, 3792.85,
             4146.69, "2026-10-19 10:00:00", None, None, -11.12, -41.49,
             -35.38, 20.73, 0, -6.11, 0],
        ],
    })
    exp = load_xtb(xlsx)
    assert len(exp.cash_operations) == 1
    op = exp.cash_operations[0]
    assert op.ticker == "AIR.FR", f"debería usar Ticker, no Instrument; got {op.ticker!r}"
    assert op.raw["Ticker"] == "AIR.FR"
    assert op.raw["Amount"] == pytest.approx(-1500.0)
    assert len(exp.closed_positions) == 1
    assert exp.closed_positions[0].ticker == "AIR.FR"
    assert exp.closed_positions[0].direction == "BUY"
    assert exp.open_positions_as_of == datetime(2026, 12, 4, 10, 13, 26, 634000)
    assert len(exp.open_positions) == 1
    cfd = exp.open_positions[0]
    assert cfd.category == "CFD"  # categoría heredada de la fila resumen del ticker
    assert cfd.current_price == pytest.approx(3792.85)
    assert cfd.current_value == pytest.approx(379.29)
    assert cfd.net_profit == pytest.approx(-41.49)
    assert cfd.gross_profit == pytest.approx(-35.38)
    assert cfd.margin == pytest.approx(20.73)
    assert cfd.swap == pytest.approx(-6.11)
    assert cfd.raw["Current price"] == pytest.approx(3792.85)
    assert cfd.raw["Net Profit"] == pytest.approx(-41.49)


@pytest.mark.parametrize("raw,kind", [
    ("Deposit", K.DEPOSIT),
    ("Withdrawal", K.WITHDRAWAL),
    ("Stock purchase", K.STOCK_PURCHASE),
    ("Stock sell", K.STOCK_SELL),
    ("Dividend", K.DIVIDEND),
    ("Free funds interest", K.INTEREST),
    ("Free funds interest tax", K.INTEREST_TAX),
    ("Withholding tax", K.DIVIDEND_TAX),
    ("Tax IFTT", K.TAX),
    ("Transfer", K.TRANSFER),
    ("Total", K.OTHER),  # el filtrado de 'Total' se hace al parsear, no aquí
])
def test_real_xtb_operation_types(raw, kind):
    assert classify_operation(raw) == kind


def test_total_row_is_skipped(tmp_path):
    """La fila `Total` no debe contarse (duplicaría el efectivo)."""
    xlsx = tmp_path / "total.xlsx"
    _write(xlsx, {
        "Cash Operations": [
            ["Type", "Instrument", "Ticker", "Category", "Time", "Amount", "ID", "Comment", "Product", "Position ID"],
            ["Deposit", "", "", "", "2024-01-02 09:00:00", 1000.0, 1, "", "My Trades", None],
            ["Stock purchase", "Santander", "SAN1.ES", "STOCK", "2024-01-02 10:00:00", -50.0, 2, "OPEN BUY 10 @ 5.00", "My Trades", 1],
            ["Total", "", "", "", "", 950.0, "", "", "My Trades", None],
        ],
    })
    exp = load_xtb(xlsx)
    assert len(exp.cash_operations) == 2
    assert sum(o.amount for o in exp.cash_operations) == pytest.approx(950.0)


def test_empty_export_does_not_crash(tmp_path):
    xlsx = tmp_path / "empty.xlsx"
    _write(xlsx, {
        "Cash Operations": [["Type", "Instrument", "Ticker", "Category", "Time", "Amount", "ID", "Comment", "Product", "Position ID"]],
        "Closed Positions": [["Instrument", "Ticker", "Category", "Type", "Volume", "Open Price", "Open Time (UTC)", "Close Price", "Close Time (UTC)"]],
        "Open Positions": [["Product", "Instrument/Position", "Ticker", "Category", "Type", "Volume", "Value", "Current price", "Open price", "Open time (UTC)"]],
    })
    from xtb_capital.capital import compute_capital
    from xtb_capital.prices import FakeProvider, PriceService
    exp = load_xtb(xlsx)
    assert not exp.cash_operations
    svc = PriceService(FakeProvider({}, currency="EUR"), account_currency="EUR")
    res = compute_capital(exp, svc, account_currency="EUR")
    assert res.summary.capital_final == pytest.approx(0.0)
    assert len(res.days) >= 1
