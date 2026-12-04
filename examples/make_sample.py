"""Genera una exportación XTB **sintética** de ejemplo (no son datos reales).

Crea ``examples/xtb_sample.xlsx`` (varias hojas, nombres EN como XTB) y una
serie de precios sintética ``examples/prices/SAN.csv`` para probar el modo
offline. Sirve para ver el flujo completo sin conexión ni datos reales.

Uso:
    python examples/make_sample.py
    python -m xtb_capital examples/xtb_sample.xlsx -o output/ejemplo.html \
        --offline --prices-dir examples/prices
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent

CASH_HEADERS = ["Type", "Ticker", "Instrument", "Time", "Amount", "Comment", "ID"]
CASH_ROWS = [
    ["Deposit", "", "", "2024-01-02 09:00:00", 1000.00, "Aportación inicial", 1],
    ["Stock purchase", "SAN", "Santander", "2024-01-02 10:30:00", -38.00, "OPEN BUY 10 AT 3.80", 2],
    ["Commission", "SAN", "Santander", "2024-01-02 10:30:00", -0.50, "Comisión compra", 3],
    ["Dividend", "SAN", "Santander", "2024-02-15 00:00:00", 3.20, "Dividendo", 4],
    ["Stock sell", "SAN", "Santander", "2024-03-01 11:00:00", 42.00, "CLOSE BUY 10 AT 4.20", 5],
    ["Commission", "SAN", "Santander", "2024-03-01 11:00:00", -0.50, "Comisión venta", 6],
    ["Deposit", "", "", "2024-03-10 09:00:00", 500.00, "Aportación", 7],
    ["Stock purchase", "SAN", "Santander", "2024-03-12 10:30:00", -50.00, "OPEN BUY 10 AT 5.00", 8],
    ["Commission", "SAN", "Santander", "2024-03-12 10:30:00", -0.50, "Comisión compra", 9],
]

CLOSED_HEADERS = [
    "Position", "Symbol", "Instrument", "Type", "Volume", "Open time", "Open price",
    "Close time", "Close price", "Commission", "Swap", "Rollover", "Purchase value",
    "Sale value", "Gross P/L", "Net P/L", "Product", "Currency",
]
CLOSED_ROWS = [
    [1, "SAN", "Santander", "BUY", 10, "2024-01-02 10:30:00", 3.80,
     "2024-03-01 11:00:00", 4.20, 1.00, 0, 0, 38.00, 42.00, 4.00, 3.00, "Stocks", "EUR"],
]

OPEN_HEADERS = [
    "Position", "Symbol", "Instrument", "Type", "Volume", "Open time", "Open price",
    "Purchase value", "Product", "Currency",
]
OPEN_ROWS = [
    [2, "SAN", "Santander", "BUY", 10, "2024-03-12 10:30:00", 5.00, 50.00, "Stocks", "EUR"],
]


def make_sample() -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws_cash = wb.active
    ws_cash.title = "Cash Operations"
    ws_cash.append(CASH_HEADERS)
    for row in CASH_ROWS:
        ws_cash.append(row)

    ws_closed = wb.create_sheet("Closed Positions")
    ws_closed.append(CLOSED_HEADERS)
    for row in CLOSED_ROWS:
        ws_closed.append(row)

    ws_open = wb.create_sheet("Open Positions")
    ws_open.append(OPEN_HEADERS)
    for row in OPEN_ROWS:
        ws_open.append(row)

    out = HERE / "xtb_sample.xlsx"
    wb.save(out)

    # Precios sintéticos para modo offline
    prices_dir = HERE / "prices"
    prices_dir.mkdir(exist_ok=True)
    lines = ["date,close"]
    d = date(2024, 1, 1)
    end = date(2024, 4, 30)
    price = 3.70
    while d <= end:
        if d.weekday() < 5:  # lunes-viernes
            # pequeña variación determinista
            price = round(3.75 + 0.5 * ((d.toordinal() % 7) / 7.0), 4)
            lines.append(f"{d.isoformat()},{price}")
        d += timedelta(days=1)
    (prices_dir / "SAN.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"Ejemplo escrito en {out}")
    print(f"Precios sintéticos en {prices_dir / 'SAN.csv'}")
    return out


if __name__ == "__main__":
    make_sample()
