from __future__ import annotations

from datetime import datetime

import pytest

from xtb_capital.xtb import (
    CashOperation,
    Position,
    XTBExport,
    build_holding_events,
    classify_operation,
    load_xtb,
)
from xtb_capital.xtb import OperationKind as K


# --------------------------------------------------------------------------- #
# Clasificación
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "raw,kind",
    [
        ("Deposit", K.DEPOSIT),
        ("Depósito", K.DEPOSIT),
        ("Ingreso", K.DEPOSIT),
        ("Withdrawal", K.WITHDRAWAL),
        ("Retirada", K.WITHDRAWAL),
        ("Stock purchase", K.STOCK_PURCHASE),
        ("Compra", K.STOCK_PURCHASE),
        ("Compra de acciones", K.STOCK_PURCHASE),
        ("Stock sell", K.STOCK_SELL),
        ("Venta", K.STOCK_SELL),
        ("Venta de acciones", K.STOCK_SELL),
        ("Commission", K.COMMISSION),
        ("Comisión", K.COMMISSION),
        ("Comisión de compra", K.COMMISSION),
        ("Dividend", K.DIVIDEND),
        ("Dividendo", K.DIVIDEND),
        ("Dividend tax", K.DIVIDEND_TAX),
        ("Impuesto sobre dividendo", K.DIVIDEND_TAX),
        ("Free funds interest", K.INTEREST),
        ("Interés", K.INTEREST),
        ("Fee", K.FEE),
        ("Swap", K.SWAP),
        ("algo raro", K.OTHER),
    ],
)
def test_classify_operation(raw, kind):
    assert classify_operation(raw) == kind


def test_commission_beats_compra():
    # "Comisión de compra" no debe contarse como compra de acciones
    assert classify_operation("Comisión de compra") == K.COMMISSION


# --------------------------------------------------------------------------- #
# Reconstrucción de posiciones
# --------------------------------------------------------------------------- #

def _op(kind, ticker, ts, amount, **kw):
    return CashOperation(kind=kind, raw_type=kw.get("raw", kind), ticker=ticker,
                         timestamp=ts, amount=amount, **{k: v for k, v in kw.items() if k != "raw"})


def test_holdings_from_closed_and_open_positions():
    exp = XTBExport(
        closed_positions=[Position(ticker="SAN", direction="BUY", volume=10,
                                   open_time=datetime(2024, 1, 2, 10, 0), open_price=5.0,
                                   close_time=datetime(2024, 1, 5, 11, 0), close_price=6.0)],
        open_positions=[Position(ticker="AAPL", direction="BUY", volume=3,
                                 open_time=datetime(2024, 2, 1, 15, 0), open_price=180.0)],
    )
    events, warnings = build_holding_events(exp)
    by = {}
    for e in events:
        by.setdefault(e.ticker, []).append((e.date, e.delta))
    # SAN: +10 al abrir, -10 al cerrar
    assert by["SAN"] == [(datetime(2024, 1, 2).date(), 10.0), (datetime(2024, 1, 5).date(), -10.0)]
    # AAPL abierta: +3 sin cierre
    assert by["AAPL"] == [(datetime(2024, 2, 1).date(), 3.0)]


def test_holdings_short_position():
    exp = XTBExport(
        closed_positions=[Position(ticker="X", direction="SELL", volume=4,
                                   open_time=datetime(2024, 1, 2), close_time=datetime(2024, 1, 4))],
    )
    events, _ = build_holding_events(exp)
    assert [e.delta for e in events] == [-4.0, 4.0]


def test_holdings_fallback_from_cash_ops():
    exp = XTBExport(cash_operations=[
        _op(K.STOCK_PURCHASE, "SAN", datetime(2024, 1, 2, 10, 0), -50.0, volume=10.0, raw="Stock purchase"),
        _op(K.STOCK_SELL, "SAN", datetime(2024, 1, 5, 11, 0), 60.0, volume=10.0, raw="Stock sell"),
    ])
    events, warnings = build_holding_events(exp)
    assert [e.delta for e in events] == [10.0, -10.0]


def test_holdings_fallback_volume_from_comment():
    exp = XTBExport(cash_operations=[
        _op(K.STOCK_PURCHASE, "SAN", datetime(2024, 1, 2, 10, 0), -50.0,
            raw="Stock purchase", comment="OPEN BUY 10 AT 5.00"),
    ])
    events, warnings = build_holding_events(exp)
    assert [e.delta for e in events] == [10.0]


# --------------------------------------------------------------------------- #
# Carga de Excel (integración con openpyxl)
# --------------------------------------------------------------------------- #

def _write_xlsx(path, sheets: dict[str, list[list]]):
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)


def test_load_xtb_english(tmp_path):
    xlsx = tmp_path / "xtb.xlsx"
    _write_xlsx(xlsx, {
        "Cash Operations": [
            ["Type", "Ticker", "Instrument", "Time", "Amount", "Comment", "ID"],
            ["Deposit", "", "", "2024-01-02 09:00:00", 1000.0, "init", 1],
            ["Stock purchase", "SAN", "Santander", "2024-01-02 10:30:00", -38.0, "OPEN BUY 10 AT 3.80", 2],
            ["Commission", "SAN", "Santander", "2024-01-02 10:30:00", -0.5, "com", 3],
        ],
        "Closed Positions": [
            ["Position", "Symbol", "Type", "Volume", "Open time", "Open price", "Close time", "Close price"],
            [1, "SAN", "BUY", 10, "2024-01-02 10:30:00", 3.8, "2024-01-05 11:00:00", 4.2],
        ],
        "Open Positions": [
            ["Position", "Symbol", "Type", "Volume", "Open time", "Open price"],
            [2, "SAN", "BUY", 5, "2024-02-01 10:00:00", 4.0],
        ],
    })
    exp = load_xtb(xlsx)
    assert exp.cash_sheet == "Cash Operations"
    assert len(exp.cash_operations) == 3
    kinds = {o.kind for o in exp.cash_operations}
    assert K.DEPOSIT in kinds and K.STOCK_PURCHASE in kinds and K.COMMISSION in kinds
    dep = next(o for o in exp.cash_operations if o.kind == K.DEPOSIT)
    assert dep.amount == 1000.0
    buy = next(o for o in exp.cash_operations if o.kind == K.STOCK_PURCHASE)
    assert buy.ticker == "SAN" and buy.amount == -38.0
    assert len(exp.closed_positions) == 1
    cp = exp.closed_positions[0]
    assert cp.volume == 10 and cp.open_price == 3.8 and cp.close_price == 4.2 and cp.direction == "BUY"
    assert len(exp.open_positions) == 1 and exp.open_positions[0].volume == 5


def test_load_xtb_spanish_aliases(tmp_path):
    xlsx = tmp_path / "xtb_es.xlsx"
    _write_xlsx(xlsx, {
        "Operaciones de efectivo": [
            ["Tipo", "Ticker", "Instrumento", "Fecha", "Importe", "Comentario", "ID"],
            ["Depósito", "", "", "2024-01-02 09:00:00", 1000.0, "inicio", 1],
            ["Compra", "SAN", "Santander", "2024-01-02 10:30:00", -38.0, "COMPRA 10 A 3.80", 2],
        ],
        "Posiciones cerradas": [
            ["Posición", "Símbolo", "Tipo", "Volumen", "Hora apertura", "Precio apertura", "Hora cierre", "Precio cierre"],
            [1, "SAN", "Compra", 10, "2024-01-02 10:30:00", 3.8, "2024-01-05 11:00:00", 4.2],
        ],
        "Posiciones abiertas": [
            ["Posición", "Símbolo", "Tipo", "Volumen", "Hora apertura", "Precio apertura"],
            [2, "SAN", "Compra", 5, "2024-02-01 10:00:00", 4.0],
        ],
    })
    exp = load_xtb(xlsx)
    assert len(exp.cash_operations) == 2
    assert exp.cash_operations[0].kind == K.DEPOSIT
    assert len(exp.closed_positions) == 1
    assert exp.closed_positions[0].direction == "BUY"
    assert len(exp.open_positions) == 1


def test_load_xtb_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_xtb(tmp_path / "nope.xlsx")


def test_load_xtb_with_leading_title_rows(tmp_path):
    """XTB a veces añade filas de título antes de la cabecera."""
    xlsx = tmp_path / "titled.xlsx"
    _write_xlsx(xlsx, {
        "Cash Operations": [
            ["Informe de cuenta XTB", None, None, None, None, None, None],
            [],  # fila vacía
            ["Type", "Ticker", "Instrument", "Time", "Amount", "Comment", "ID"],
            ["Deposit", "", "", "2024-01-02 09:00:00", 1000.0, "init", 1],
        ],
    })
    exp = load_xtb(xlsx)
    assert len(exp.cash_operations) == 1
    assert exp.cash_operations[0].amount == 1000.0


def test_load_xtb_spanish_number_strings(tmp_path):
    """Importes como texto en formato español '1.234,56'."""
    xlsx = tmp_path / "nums.xlsx"
    _write_xlsx(xlsx, {
        "Operaciones de efectivo": [
            ["Tipo", "Ticker", "Fecha", "Importe", "Comentario", "ID"],
            ["Depósito", "", "2024-01-02 09:00:00", "1.234,56", "inicio", 1],
            ["Compra", "SAN", "2024-01-02 10:30:00", "-38,00", "COMPRA 10 A 3.80", 2],
        ],
    })
    exp = load_xtb(xlsx)
    amounts = sorted(o.amount for o in exp.cash_operations)
    assert amounts[0] == pytest.approx(-38.0)
    assert amounts[1] == pytest.approx(1234.56)
