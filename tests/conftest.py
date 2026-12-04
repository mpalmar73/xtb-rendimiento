from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from xtb_capital.prices import FakeProvider, PriceService  # noqa: E402
from xtb_capital.xtb import CashOperation, Position, XTBExport  # noqa: E402


@pytest.fixture
def san_prices() -> dict[str, dict[date, float]]:
    days = [date(2024, 1, d) for d in range(1, 15)]
    return {"SAN": {d: 5.0 for d in days}}


@pytest.fixture
def fake_price_service(san_prices) -> PriceService:
    return PriceService(FakeProvider(san_prices, currency="EUR"), account_currency="EUR")


def make_export() -> XTBExport:
    """Exportación sintética coherente (efectivo + posiciones)."""
    cash = [
        CashOperation(kind="deposit", raw_type="Deposit", ticker=None,
                      timestamp=datetime(2024, 1, 1, 9, 0), amount=1000.0),
        CashOperation(kind="stock_purchase", raw_type="Stock purchase", ticker="SAN",
                      timestamp=datetime(2024, 1, 2, 10, 30), amount=-50.0),
        CashOperation(kind="commission", raw_type="Commission", ticker="SAN",
                      timestamp=datetime(2024, 1, 2, 10, 30), amount=-1.0),
        CashOperation(kind="stock_sell", raw_type="Stock sell", ticker="SAN",
                      timestamp=datetime(2024, 1, 5, 11, 0), amount=60.0),
        CashOperation(kind="commission", raw_type="Commission", ticker="SAN",
                      timestamp=datetime(2024, 1, 5, 11, 0), amount=-1.0),
    ]
    closed = [Position(ticker="SAN", direction="BUY", volume=10,
                       open_time=datetime(2024, 1, 2, 10, 30), open_price=5.0,
                       close_time=datetime(2024, 1, 5, 11, 0), close_price=6.0)]
    return XTBExport(cash_operations=cash, closed_positions=closed)
