from datetime import date, datetime

from xtb_capital.combined import compute_combined_capital
from xtb_capital.prices import FakeProvider, PriceService
from xtb_capital.xtb import CashOperation, Position, XTBExport


def test_combined_days_keep_positions_and_movement_account(monkeypatch):
    export = XTBExport(
        cash_operations=[
            CashOperation(
                kind="deposit",
                raw_type="Deposit",
                ticker=None,
                timestamp=datetime(2024, 1, 1, 9),
                amount=100.0,
            ),
        ],
        open_positions=[
            Position(
                ticker="SAN",
                direction="BUY",
                volume=2,
                open_time=datetime(2024, 1, 1, 10),
                open_price=5.0,
            ),
        ],
    )
    monkeypatch.setattr("xtb_capital.combined.load_xtb", lambda _path: export)

    def price_service(currency: str) -> PriceService:
        return PriceService(
            FakeProvider({"SAN": {date(2024, 1, 1): 5.0}}, currency="EUR"),
            account_currency=currency,
        )

    result = compute_combined_capital(
        ["EUR_account.xlsx"],
        price_service_factory=price_service,
        combined_currency="EUR",
        start=date(2024, 1, 1),
        end=date(2024, 1, 1),
    )

    day = result.days[0].as_dict()
    assert day["net_contributed"] == 100.0
    assert day["positions"][0]["value"] == 10.0
    assert day["positions"][0]["account"] == "EUR_account.xlsx"
    assert day["opens"][0]["positionValue"] == 10.0
    assert day["opens"][0]["account"] == "EUR_account.xlsx"
    assert len(day["cashMovement"]) == 1
    assert day["cashMovement"][0]["account"] == "EUR_account.xlsx"
    position_movement = next(m for m in day["movements"] if m["kind"] == "position_open")
    assert position_movement["account"] == "EUR_account.xlsx"
    assert position_movement["amount"] is None
