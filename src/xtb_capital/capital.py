"""Cálculo de la evolución diaria del capital.

Modelo de valoración diaria:

    capital(d) = efectivo_al_cierre(d) + valor_de_posiciones_al_cierre(d)

  - **Efectivo**: suma acumulada de TODOS los movimientos de efectivo con
    fecha <= d (aportaciones, retiradas, compras, ventas, comisiones,
    dividendos, intereses, impuestos...). Los eventos se aplican por el día
    natural en que ocurren; una operación del día d cuenta ya en d.
  - **Posiciones**: cantidad de cada activo reconstruida día a día. Los días
    históricos se valoran al cierre diario. En la fecha actual, las posiciones
    abiertas usan el valor más reciente de la vela diaria de Yahoo. Si no hay
    cotización ese día (fin de semana/festivo), se usa el último cierre real.
  - **Divisas**: si el activo cotiza en otra moneda que la cuenta, se convierte
    con el tipo de cambio de cierre del día a la moneda de la cuenta.

Todos los días del rango [start, end] aparecen, incluidos fines de semana
y festivos (capital constante salvo movimientos de efectivo).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

from .prices import PriceService, PriceUnavailable
from .xtb import CashOperation, OperationKind, Position, XTBExport, build_holding_events

__all__ = [
    "DayCapital",
    "DailyMovement",
    "DailyOpenPosition",
    "PositionSnapshot",
    "CapitalSummary",
    "CapitalResult",
    "compute_capital",
]


@dataclass
class PositionSnapshot:
    ticker: str
    symbol_used: str
    quantity: float
    price: float | None
    currency: str
    value: float  # en moneda de cuenta
    price_missing: bool = False
    account: str | None = None
    category: str = ""
    position_id: str = ""
    notional_value: float | None = None
    margin_used: float | None = None


@dataclass
class DailyMovement:
    timestamp: datetime
    kind: str
    description: str
    amount: float | None
    currency: str
    ticker: str | None = None
    volume: float | None = None
    price: float | None = None
    price_currency: str | None = None
    comment: str = ""
    operation_id: str = ""
    account: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(timespec="seconds"),
            "kind": self.kind,
            "description": self.description,
            "amount": None if self.amount is None else round(self.amount, 2),
            "currency": self.currency,
            "ticker": self.ticker,
            "volume": None if self.volume is None else round(self.volume, 8),
            "price": None if self.price is None else round(self.price, 6),
            "price_currency": self.price_currency,
            "comment": self.comment,
            "operation_id": self.operation_id,
            "account": self.account,
            "raw": self.raw,
        }


@dataclass
class DailyOpenPosition:
    ticker: str
    open_time: datetime
    close_time: datetime | None
    ticker_open_value: float | None
    ticker_close_value: float | None
    units: float
    asset_type: str
    operation: str
    currency: str
    valuation_currency: str
    fx_rate: float
    position_value: float
    notional_value: float | None
    margin_used: float | None
    position_id: str
    raw: dict[str, Any] = field(default_factory=dict)
    account: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "raw": self.raw,
            "ticker": self.ticker,
            "openDate": self.open_time.isoformat(timespec="seconds"),
            "closeDate": None if self.close_time is None else self.close_time.isoformat(timespec="seconds"),
            "tickerOpenValue": None if self.ticker_open_value is None else round(self.ticker_open_value, 6),
            "tickerCloseValue": None if self.ticker_close_value is None else round(self.ticker_close_value, 6),
            "units": round(self.units, 8),
            "type": self.asset_type,
            "operation": self.operation,
            "currency": self.currency,
            "valuationCurrency": self.valuation_currency,
            "fxRate": round(self.fx_rate, 8),
            "positionValue": round(self.position_value, 2),
            "unrealizedProfit": round(self.position_value, 2) if self.asset_type == "CFD" else None,
            "notionalValue": None if self.notional_value is None else round(self.notional_value, 2),
            "marginUsed": None if self.margin_used is None else round(self.margin_used, 2),
            "positionId": self.position_id,
            "account": self.account,
        }


@dataclass
class DayCapital:
    day: date
    cash: float
    holdings_value: float
    total: float
    net_contributed: float = 0.0
    day_change: float = 0.0
    day_change_pct: float | None = None
    positions: list[PositionSnapshot] = field(default_factory=list)
    # Flujos del día (para filtrar rangos y calcular P&L sin aportaciones)
    deposits: float = 0.0
    withdrawals: float = 0.0
    transfers: float = 0.0
    net_inflow: float = 0.0
    commissions: float = 0.0
    fees: float = 0.0
    dividends: float = 0.0
    interest: float = 0.0
    taxes: float = 0.0
    movements: list[DailyMovement] = field(default_factory=list)
    cash_movements: list[DailyMovement] = field(default_factory=list)
    opens: list[DailyOpenPosition] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "day": self.day.isoformat(),
            "cashMovement": [movement.as_dict() for movement in self.cash_movements],
            "opens": [position.as_dict() for position in self.opens],
            "totalValue": round(self.total, 2),
            "date": self.day.isoformat(),
            "cash": round(self.cash, 2),
            "holdings_value": round(self.holdings_value, 2),
            "total": round(self.total, 2),
            "net_contributed": round(self.net_contributed, 2),
            "day_change": round(self.day_change, 2),
            "day_change_pct": None if self.day_change_pct is None else round(self.day_change_pct, 4),
            "deposits": round(self.deposits, 2),
            "withdrawals": round(self.withdrawals, 2),
            "transfers": round(self.transfers, 2),
            "net_inflow": round(self.net_inflow, 2),
            "commissions": round(self.commissions, 2),
            "fees": round(self.fees, 2),
            "dividends": round(self.dividends, 2),
            "interest": round(self.interest, 2),
            "taxes": round(self.taxes, 2),
            "positions": [p.__dict__ for p in self.positions],
            "movements": [m.as_dict() for m in self.movements],
        }


@dataclass
class CapitalSummary:
    start_date: date
    end_date: date
    n_days: int
    currency: str
    capital_inicial: float
    capital_final: float
    cash_final: float
    holdings_value_final: float
    absolute_change: float
    pct_change: float | None
    max_capital: float
    min_capital: float
    max_drawdown_pct: float
    total_deposits: float
    total_withdrawals: float
    net_inflows: float
    total_commissions: float
    total_fees: float
    total_dividends: float
    total_interest: float
    pnl_excluding_inflows: float
    open_positions: list[PositionSnapshot] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        d = {k: v for k, v in self.__dict__.items() if k != "open_positions"}
        d["start_date"] = self.start_date.isoformat()
        d["end_date"] = self.end_date.isoformat()
        d["open_positions"] = [p.__dict__ for p in self.open_positions]
        return d


@dataclass
class CapitalResult:
    days: list[DayCapital]
    summary: CapitalSummary
    warnings: list[str]
    resolved_symbols: list[dict[str, Any]]
    account_currency: str
    provider: str
    cash_operations_count: int
    holdings_events_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary.as_dict(),
            "days": [d.as_dict() for d in self.days],
            "warnings": self.warnings,
            "resolved_symbols": self.resolved_symbols,
            "account_currency": self.account_currency,
            "provider": self.provider,
        }


# --------------------------------------------------------------------------- #
# Cálculo principal
# --------------------------------------------------------------------------- #


def compute_capital(
    export: XTBExport,
    price_service: PriceService,
    account_currency: str = "EUR",
    start: date | None = None,
    end: date | None = None,
) -> CapitalResult:
    account_currency = (account_currency or "EUR").upper()
    warnings: list[str] = list(export.warnings)

    # --- Eventos ------------------------------------------------------- #
    cash_ops = sorted(export.cash_operations, key=lambda o: o.timestamp)
    holding_events, holding_warnings = build_holding_events(export)
    warnings.extend(holding_warnings)

    event_dates = [o.date for o in cash_ops] + [e.date for e in holding_events]
    if export.open_positions_as_of is not None:
        event_dates.append(export.open_positions_as_of.date())
    today = date.today()

    if event_dates:
        data_start = min(event_dates)
        data_end = max(event_dates)
    else:
        # Exportación vacía (p.ej. subcuenta sin operaciones)
        data_start = start or today
        data_end = end or data_start

    start = start or data_start
    end = end or data_end
    if end < start:
        if not event_dates:
            # Sin eventos, un único día basta
            end = start
        else:
            raise ValueError(f"La fecha final ({end}) es anterior a la inicial ({start}).")

    days = _day_range(start, end)

    # --- Activos ------------------------------------------------------- #
    all_positions = export.closed_positions + export.open_positions
    tickers = sorted({e.ticker for e in holding_events} | {p.ticker for p in all_positions})
    refresh_open_tickers = (
        {
            position.ticker for position in all_positions
            if _position_active_on_day(position, end)
        }
        if end == date.today() and price_service.provider.name == "yahoo"
        else set()
    )
    positions_by_ticker: dict[str, list[Position]] = {}
    for position in all_positions:
        positions_by_ticker.setdefault(position.ticker, []).append(position)
    cfd_positions_by_ticker = {
        ticker: [position for position in positions if position.category.strip().upper() == "CFD"]
        for ticker, positions in positions_by_ticker.items()
    }
    cfd_positions_by_ticker = {
        ticker: positions for ticker, positions in cfd_positions_by_ticker.items() if positions
    }
    events_by_ticker: dict[str, list] = {t: [] for t in tickers}
    for e in holding_events:
        events_by_ticker[e.ticker].append(e)
    for t in tickers:
        events_by_ticker[t].sort(key=lambda e: e.timestamp)
        if end == date.today() and price_service.provider.name == "yahoo":
            quantity = sum(event.delta for event in events_by_ticker[t] if event.date <= end)
            if abs(quantity) > 1e-12:
                refresh_open_tickers.add(t)

    # --- Precios ------------------------------------------------------- #
    resolved_symbols: list[dict[str, Any]] = []
    # ticker -> (serie diaria rellenada, moneda_instrumento, serie_fx_rellenada)
    price_data: dict[str, dict[str, Any]] = {}

    for ticker in tickers:
        resolved = price_service.ticker_closes(ticker, start, end)
        instrument_ccy = (resolved.instrument_currency or account_currency).upper()
        raw_closes = resolved.closes

        # Pistas de precio (apertura/cierre conocidos) para rellenar huecos
        hints = sorted(
            [(e.date, e.price_hint) for e in events_by_ticker[ticker] if e.price_hint],
            key=lambda x: x[0],
        )
        hint_value = hints[0][1] if hints else None

        price_series = _forward_fill(raw_closes, days, hint_value)

        # FX por día
        fx_series: dict[date, float] = {}
        fx_warnings: list[str] = []
        if instrument_ccy != account_currency:
            fx_raw, fx_warnings = price_service.fx_rates(instrument_ccy, account_currency, start, end)
            fx_series = _forward_fill(fx_raw, days, 1.0)
            warnings.extend(fx_warnings)
        else:
            fx_series = {d: 1.0 for d in days}

        warnings.extend(resolved.warnings)
        price_data[ticker] = {
            "prices": price_series,
            "currency": instrument_ccy,
            "fx": fx_series,
            "symbol_used": resolved.symbol_used,
            "hint_value": hint_value,
        }
        resolved_symbols.append({
            "xtb_ticker": ticker,
            "symbol_used": resolved.symbol_used,
            "instrument_currency": instrument_ccy,
            "n_prices": len(raw_closes),
            "symbol_warnings": resolved.warnings,
        })

        # Avisos de precios faltantes en días con posición abierta
        _check_missing_prices(ticker, price_series, events_by_ticker[ticker], days, warnings)

    # Segunda pasada: consultar cotizaciones recientes para posiciones que siguen
    # abiertas hoy, después de resolver todos los tickers y cargar su historial.
    resolved_by_ticker = {item["xtb_ticker"]: item for item in resolved_symbols}
    for ticker in sorted(refresh_open_tickers.intersection(price_data)):
        try:
            refreshed = price_service.refresh_latest_close(ticker, start, end)
        except PriceUnavailable as exc:
            warning = (
                f"'{ticker}': no se pudo actualizar la cotización de hoy desde Yahoo; "
                f"se conserva el último precio disponible. {exc}"
            )
            warnings.append(warning)
            resolved_by_ticker[ticker]["symbol_warnings"].append(warning)
            continue
        price_data[ticker]["prices"] = _forward_fill(
            refreshed.closes, days, price_data[ticker]["hint_value"],
        )
        price_data[ticker]["symbol_used"] = refreshed.symbol_used
        resolved_by_ticker[ticker]["n_prices"] = len(refreshed.closes)
        resolved_by_ticker[ticker]["symbol_warnings"] = refreshed.warnings

    refresh_fx_currencies = {
        price_data[ticker]["currency"]
        for ticker in refresh_open_tickers.intersection(price_data)
        if price_data[ticker]["currency"] != account_currency
    }
    for currency in sorted(refresh_fx_currencies):
        try:
            fx_closes = price_service.refresh_latest_fx(currency, account_currency, end)
        except PriceUnavailable as exc:
            warnings.append(
                f"No se pudo actualizar hoy el cambio {currency}/{account_currency} desde Yahoo; "
                f"se conserva el último cambio disponible. {exc}"
            )
            continue
        available_fx = {day: rate for day, rate in fx_closes.items() if day <= end}
        if not available_fx:
            continue
        latest_rate = available_fx[max(available_fx)]
        for ticker in refresh_open_tickers.intersection(price_data):
            if price_data[ticker]["currency"] == currency:
                price_data[ticker]["fx"][end] = latest_rate

    cfd_contract_sizes, cfd_margin_rates = _infer_cfd_metrics(
        cfd_positions_by_ticker,
        price_data,
        export.open_positions_as_of,
        account_currency,
        warnings,
    )
    if cfd_positions_by_ticker and export.open_positions_as_of is None:
        warnings.append(
            "La exportación no incluye la fecha del informe de posiciones abiertas; "
            "el P/L CFD solo se puede estimar con precios diarios."
        )
    if export.open_positions_as_of is not None:
        for positions in cfd_positions_by_ticker.values():
            if any(position.close_time is None and position.net_profit is None for position in positions):
                warnings.append(
                    "Falta el P/L neto XTB de alguna posición CFD abierta; "
                    "se usa una estimación por precio diario."
                )
            if any(
                position.close_time is None and (position.swap or 0) + (position.rollover or 0) != 0
                for position in positions
            ):
                warnings.append(
                    "El P/L CFD de días anteriores al informe es una estimación por precio; "
                    "el swap/rollover acumulado solo se refleja exactamente en la fecha del informe."
                )

    movements_by_day = _build_day_movements(
        export, cash_ops, account_currency, price_data, start, end,
    )
    cash_movements_by_day: dict[date, list[DailyMovement]] = {}
    for operation in cash_ops:
        if not start <= operation.date <= end:
            continue
        cash_movements_by_day.setdefault(operation.date, []).append(DailyMovement(
            timestamp=operation.timestamp,
            kind=operation.kind,
            description=operation.raw_type or operation.kind,
            amount=operation.amount,
            currency=account_currency,
            ticker=operation.ticker,
            volume=operation.volume,
            price=operation.price,
            price_currency=price_data.get(operation.ticker, {}).get("currency", account_currency),
            comment=operation.comment,
            operation_id=operation.op_id,
            raw=operation.raw,
        ))

    # --- Recorrido día a día ------------------------------------------- #
    cash = 0.0
    net_contributed = 0.0
    # Aplicar efectivo anterior a `start`
    cash_ops_iter = list(cash_ops)
    cash_idx = 0
    n_cash = len(cash_ops_iter)
    while cash_idx < n_cash and cash_ops_iter[cash_idx].date < start:
        op = cash_ops_iter[cash_idx]
        cash += op.amount
        if op.kind in (OperationKind.DEPOSIT, OperationKind.WITHDRAWAL, OperationKind.TRANSFER):
            net_contributed += op.amount
        cash_idx += 1

    # Aplicar posiciones anteriores a `start`
    holdings: dict[str, float] = {t: 0.0 for t in tickers}
    holding_idx = {t: 0 for t in tickers}
    for t in tickers:
        evs = events_by_ticker[t]
        i = 0
        while i < len(evs) and evs[i].date < start:
            holdings[t] += evs[i].delta
            i += 1
        holding_idx[t] = i

    day_results: list[DayCapital] = []
    prev_total: float | None = None

    for d in days:
        # efectivo
        day_ops = []
        while cash_idx < n_cash and cash_ops_iter[cash_idx].date <= d:
            op = cash_ops_iter[cash_idx]
            cash += op.amount
            day_ops.append(op)
            if op.kind in (OperationKind.DEPOSIT, OperationKind.WITHDRAWAL, OperationKind.TRANSFER):
                net_contributed += op.amount
            cash_idx += 1
        flows = _day_flows(day_ops)
        # posiciones
        for t in tickers:
            evs = events_by_ticker[t]
            i = holding_idx[t]
            while i < len(evs) and evs[i].date <= d:
                holdings[t] += evs[i].delta
                i += 1
            holding_idx[t] = i

        # valoración
        positions: list[PositionSnapshot] = []
        opens: list[DailyOpenPosition] = []
        holdings_value = 0.0
        for t in tickers:
            pdata = price_data[t]
            price = pdata["prices"].get(d)
            fx = pdata["fx"].get(d, 1.0) or 1.0
            if t in cfd_positions_by_ticker:
                for position_index, position in enumerate(cfd_positions_by_ticker[t]):
                    if not _position_active_on_day(position, d):
                        continue

                    is_report_snapshot = (
                        export.open_positions_as_of is not None
                        and d == export.open_positions_as_of.date()
                        and position.close_time is None
                    )
                    position_price = price
                    if is_report_snapshot and position.current_price is not None:
                        position_price = position.current_price
                    contract_size = cfd_contract_sizes.get(t)
                    if position_price is None and is_report_snapshot:
                        position_price = position.current_price

                    if is_report_snapshot and position.net_profit is not None:
                        value = position.net_profit
                    elif contract_size is not None and position.open_price is not None and position_price is not None:
                        direction = 1.0 if position.direction == "BUY" else -1.0
                        value = (
                            direction
                            * position.volume
                            * contract_size
                            * (position_price - position.open_price)
                            * fx
                        )
                    else:
                        value = 0.0

                    if is_report_snapshot and position.current_value is not None:
                        notional = abs(position.current_value)
                    elif contract_size is not None and position_price is not None:
                        notional = position.volume * contract_size * position_price * fx
                    else:
                        notional = None

                    if is_report_snapshot and position.margin is not None:
                        margin = abs(position.margin)
                    elif notional is not None and t in cfd_margin_rates:
                        margin = notional * cfd_margin_rates[t]
                    else:
                        margin = None

                    holdings_value += value
                    positions.append(PositionSnapshot(
                        ticker=t,
                        symbol_used=pdata["symbol_used"],
                        quantity=round(position.volume * (1 if position.direction == "BUY" else -1), 8),
                        price=None if position_price is None else round(position_price, 6),
                        currency=pdata["currency"],
                        value=round(value, 2),
                        price_missing=position_price is None,
                        category=position.category,
                        position_id=_position_id(position, position_index),
                        notional_value=None if notional is None else round(notional, 2),
                        margin_used=None if margin is None else round(margin, 2),
                    ))
                    opens.append(_daily_open_position(
                        position,
                        position_price,
                        fx,
                        value,
                        notional,
                        margin,
                        _position_id(position, position_index),
                        account_currency,
                        pdata["currency"],
                    ))

            active_standard_positions = [
                (position_index, position)
                for position_index, position in enumerate(positions_by_ticker.get(t, []))
                if position.category.strip().upper() != "CFD" and _position_active_on_day(position, d)
            ]
            if t in cfd_positions_by_ticker:
                qty = sum(
                    position.volume * (1 if position.direction == "BUY" else -1)
                    for _, position in active_standard_positions
                )
            else:
                qty = holdings[t]
            value = qty * (price or 0.0) * fx
            if abs(qty) >= 1e-12:
                holdings_value += value
                positions.append(PositionSnapshot(
                    ticker=t,
                    symbol_used=pdata["symbol_used"],
                    quantity=round(qty, 8),
                    price=None if price is None else round(price, 6),
                    currency=pdata["currency"],
                    value=round(value, 2),
                    price_missing=price is None,
                    category="STD",
                    notional_value=round(abs(value), 2),
                ))
            if active_standard_positions:
                for position_index, position in active_standard_positions:
                    position_value = (
                        position.volume
                        * (1 if position.direction == "BUY" else -1)
                        * (price or 0.0)
                        * fx
                    )
                    opens.append(_daily_open_position(
                        position,
                        price,
                        fx,
                        position_value,
                        abs(position_value),
                        None,
                        _position_id(position, position_index),
                        account_currency,
                        pdata["currency"],
                    ))
            elif not positions_by_ticker.get(t) and abs(qty) >= 1e-12:
                opens.append(DailyOpenPosition(
                    ticker=t,
                    open_time=d,
                    close_time=None,
                    ticker_open_value=None,
                    ticker_close_value=price,
                    units=abs(qty),
                    asset_type="STD",
                    operation="BUY",
                    currency=pdata["currency"],
                    valuation_currency=account_currency,
                    fx_rate=fx,
                    position_value=value,
                    notional_value=abs(value),
                    margin_used=None,
                    position_id=f"{t}:{d.isoformat()}",
                ))

        total = cash + holdings_value
        day_change = 0.0 if prev_total is None else total - prev_total
        day_change_pct = None
        if prev_total is not None and abs(prev_total) > 1e-9:
            day_change_pct = (total - prev_total) / prev_total
        day_results.append(DayCapital(
            day=d, cash=cash, holdings_value=holdings_value, total=total,
            net_contributed=net_contributed,
            day_change=day_change, day_change_pct=day_change_pct, positions=positions,
            movements=movements_by_day.get(d, []),
            cash_movements=cash_movements_by_day.get(d, []),
            opens=opens,
            **flows,
        ))
        prev_total = total

    summary = _build_summary(day_results, cash_ops, account_currency, start, end, export.closed_positions)
    warnings = _dedupe(warnings)

    return CapitalResult(
        days=day_results,
        summary=summary,
        warnings=warnings,
        resolved_symbols=resolved_symbols,
        account_currency=account_currency,
        provider=price_service.provider.name,
        cash_operations_count=n_cash,
        holdings_events_count=len(holding_events),
    )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _position_active_on_day(position: Position, day: date) -> bool:
    return position.open_time.date() <= day and (
        position.close_time is None or position.close_time.date() > day
    )


def _position_id(position: Position, index: int) -> str:
    if position.position_id:
        return position.position_id
    category = "CFD" if position.category.strip().upper() == "CFD" else "STD"
    return f"{category}:{position.open_time.isoformat()}:{index}"


def _daily_open_position(
    position: Position,
    close_price: float | None,
    fx_rate: float,
    position_value: float,
    notional_value: float | None,
    margin_used: float | None,
    position_id: str,
    valuation_currency: str,
    currency: str,
) -> DailyOpenPosition:
    is_cfd = position.category.strip().upper() == "CFD"
    operation = (
        ("CALL" if position.direction == "BUY" else "PUT")
        if is_cfd else "BUY"
    )
    return DailyOpenPosition(
        ticker=position.ticker,
        open_time=position.open_time,
        close_time=position.close_time,
        ticker_open_value=position.open_price,
        ticker_close_value=close_price,
        units=position.volume,
        asset_type="CFD" if is_cfd else "STD",
        operation=operation,
        currency=currency,
        valuation_currency=valuation_currency,
        fx_rate=fx_rate,
        position_value=position_value,
        notional_value=None if notional_value is None else abs(notional_value),
        margin_used=margin_used,
        position_id=position_id,
        raw=position.raw,
    )


def _infer_cfd_metrics(
    positions_by_ticker: dict[str, list[Position]],
    price_data: dict[str, dict[str, Any]],
    open_positions_as_of: datetime | None,
    account_currency: str,
    warnings: list[str],
) -> tuple[dict[str, float], dict[str, float]]:
    contract_sizes: dict[str, float] = {}
    margin_rates: dict[str, float] = {}

    for ticker, positions in positions_by_ticker.items():
        contract_candidates: list[float] = []
        margin_candidates: list[float] = []
        pdata = price_data.get(ticker, {})
        fx_series = pdata.get("fx", {})
        same_currency = pdata.get("currency", account_currency) == account_currency

        for position in positions:
            if position.close_time is not None and (
                position.gross_profit is not None
                and position.open_price is not None
                and position.close_price is not None
            ):
                price_delta = abs(position.close_price - position.open_price)
                if price_delta > 1e-12:
                    fx = fx_series.get(position.close_time.date())
                    if fx is not None or same_currency:
                        contract_candidates.append(
                            abs(position.gross_profit)
                            / (position.volume * price_delta * (fx or 1.0))
                        )

            if (
                position.close_time is None
                and position.current_value is not None
                and position.current_price is not None
                and position.current_price > 0
            ):
                snapshot_date = open_positions_as_of.date() if open_positions_as_of else position.open_time.date()
                fx = fx_series.get(snapshot_date)
                if fx is not None or same_currency:
                    contract_candidates.append(
                        abs(position.current_value)
                        / (position.volume * position.current_price * (fx or 1.0))
                    )

        contract_candidates = [candidate for candidate in contract_candidates if candidate > 0]
        if contract_candidates:
            contract_sizes[ticker] = median(contract_candidates)

        contract_size = contract_sizes.get(ticker)
        if contract_size is None:
            warnings.append(
                f"No se pudo determinar el tamaño contractual del CFD {ticker}; "
                "su P/L diario anterior al cierre no se puede estimar."
            )
            continue

        for position in positions:
            if position.margin is None:
                continue
            if position.close_time is None and position.current_value is not None:
                notional = abs(position.current_value)
            elif position.open_price is not None:
                fx = fx_series.get(position.open_time.date())
                if fx is None and not same_currency:
                    continue
                notional = position.volume * contract_size * position.open_price * (fx or 1.0)
            else:
                continue
            if notional > 1e-12:
                margin_candidates.append(abs(position.margin) / notional)

        margin_candidates = [candidate for candidate in margin_candidates if candidate > 0]
        if margin_candidates:
            margin_rates[ticker] = median(margin_candidates)

    return contract_sizes, margin_rates


def _day_flows(ops) -> dict[str, float]:
    """Flujos de efectivo del día por categoría (para P&L por rango)."""
    k = OperationKind
    deposits = sum(o.amount for o in ops if o.kind == k.DEPOSIT)
    withdrawals = sum(o.amount for o in ops if o.kind == k.WITHDRAWAL)
    transfers = sum(o.amount for o in ops if o.kind == k.TRANSFER)
    commissions = sum(o.amount for o in ops if o.kind == k.COMMISSION)
    fees = sum(o.amount for o in ops if o.kind == k.FEE)
    dividends = sum(o.amount for o in ops if o.kind == k.DIVIDEND)
    interest = sum(o.amount for o in ops if o.kind == k.INTEREST)
    taxes = sum(o.amount for o in ops if o.kind in (k.TAX, k.DIVIDEND_TAX, k.INTEREST_TAX))
    net_inflow = deposits + withdrawals + transfers
    return {
        "deposits": round(deposits, 2),
        "withdrawals": round(withdrawals, 2),
        "transfers": round(transfers, 2),
        "net_inflow": round(net_inflow, 2),
        "commissions": round(commissions, 2),
        "fees": round(fees, 2),
        "dividends": round(dividends, 2),
        "interest": round(interest, 2),
        "taxes": round(taxes, 2),
    }


def _build_day_movements(
    export: XTBExport,
    cash_ops: list[CashOperation],
    currency: str,
    price_data: dict[str, dict[str, Any]],
    start: date,
    end: date,
) -> dict[date, list[DailyMovement]]:
    movements: dict[date, list[DailyMovement]] = {}
    matched_cash_ops: set[int] = set()
    position_events: list[tuple[Position, datetime, bool, str]] = []

    for pos in export.closed_positions:
        open_kind = OperationKind.STOCK_PURCHASE if pos.direction == "BUY" else OperationKind.STOCK_SELL
        position_events.append((pos, pos.open_time, True, open_kind))
        if pos.close_time is not None:
            close_kind = OperationKind.STOCK_SELL if pos.direction == "BUY" else OperationKind.STOCK_PURCHASE
            position_events.append((pos, pos.close_time, False, close_kind))
    for pos in export.open_positions:
        open_kind = OperationKind.STOCK_PURCHASE if pos.direction == "BUY" else OperationKind.STOCK_SELL
        position_events.append((pos, pos.open_time, True, open_kind))

    for pos, timestamp, is_open, cash_kind in position_events:
        if not start <= timestamp.date() <= end:
            continue
        candidates = [
            (i, op) for i, op in enumerate(cash_ops)
            if i not in matched_cash_ops
            and op.date == timestamp.date()
            and op.ticker == pos.ticker
            and op.kind == cash_kind
        ]
        matched = min(
            candidates,
            key=lambda item: abs((item[1].timestamp - timestamp).total_seconds()),
            default=None,
        )
        if matched is not None:
            matched_cash_ops.add(matched[0])
        cash_op = matched[1] if matched is not None else None
        price = pos.open_price if is_open else pos.close_price
        if price is None and cash_op is not None:
            price = cash_op.price
        price_currency = price_data.get(pos.ticker, {}).get("currency", currency)
        direction = "compra" if cash_kind == OperationKind.STOCK_PURCHASE else "venta"
        description = f"{'Apertura' if is_open else 'Cierre'} ({direction})"
        movement = DailyMovement(
            timestamp=timestamp,
            kind="position_open" if is_open else "position_close",
            description=description,
            amount=cash_op.amount if cash_op is not None else None,
            currency=currency,
            ticker=pos.ticker,
            volume=pos.volume,
            price=price,
            price_currency=price_currency,
            comment=cash_op.comment if cash_op is not None else "",
            operation_id=(cash_op.op_id if cash_op is not None and cash_op.op_id else pos.position_id),
        )
        movements.setdefault(timestamp.date(), []).append(movement)

    for i, op in enumerate(cash_ops):
        if i in matched_cash_ops or not start <= op.date <= end:
            continue
        movements.setdefault(op.date, []).append(DailyMovement(
            timestamp=op.timestamp,
            kind=op.kind,
            description=op.raw_type or op.kind,
            amount=op.amount,
            currency=currency,
            ticker=op.ticker,
            volume=op.volume,
            price=op.price,
            price_currency=price_data.get(op.ticker, {}).get("currency", currency),
            comment=op.comment,
            operation_id=op.op_id,
        ))

    for day_movements in movements.values():
        day_movements.sort(key=lambda movement: movement.timestamp)
    return movements


def _day_range(start: date, end: date) -> list[date]:
    days = []
    d = start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)
    return days


def _forward_fill(raw: dict[date, float], days: list[date], hint_value: float | None) -> dict[date, float]:
    """Rellena la serie diaria hacia delante sobre `days`.

    Días sin cierre (fin de semana/festivo) usan el último valor conocido.
    Días anteriores al primer dato usan `hint_value` o el primer dato.
    """
    result: dict[date, float] = {}
    sorted_raw = sorted(raw.items())
    n = len(sorted_raw)
    i = 0
    last: float | None = None
    first_val = sorted_raw[0][1] if n else None
    for d in days:
        while i < n and sorted_raw[i][0] <= d:
            last = sorted_raw[i][1]
            i += 1
        if last is not None:
            result[d] = last
        elif hint_value is not None:
            result[d] = hint_value
        elif first_val is not None:
            result[d] = first_val
        else:
            result[d] = None  # type: ignore[assignment]
    return result


def _check_missing_prices(ticker, price_series, events, days, warnings) -> None:
    """Avisa si un activo está en cartera en días sin precio conocido."""
    # Reconstruimos si hay posición en cada día con datos de precio ausentes
    qty = 0.0
    evs = sorted(events, key=lambda e: e.timestamp)
    i = 0
    missing_days: list[date] = []
    for d in days:
        while i < len(evs) and evs[i].date <= d:
            qty += evs[i].delta
            i += 1
        if abs(qty) > 1e-12 and price_series.get(d) is None:
            missing_days.append(d)
    if missing_days:
        warnings.append(
            f"'{ticker}': {len(missing_days)} día(s) con posición abierta sin precio "
            f"conocido; se valoran a 0. Ej.: {missing_days[0]}."
        )


def _build_summary(days: list[DayCapital], cash_ops, currency: str,
                   start: date, end: date, closed_positions=None) -> CapitalSummary:
    totals = [d.total for d in days]
    capital_inicial = totals[0] if totals else 0.0
    capital_final = totals[-1] if totals else 0.0
    last = days[-1] if days else None

    # Máxima caída (drawdown) sobre el capital total
    peak = -float("inf")
    max_dd = 0.0
    for t in totals:
        peak = max(peak, t)
        if peak > 0:
            max_dd = max(max_dd, (peak - t) / peak)

    # Operaciones dentro del periodo analizado [start, end]
    period_ops = [o for o in cash_ops if start <= o.date <= end]
    # Inflows que afectan al cambio: `capital_inicial` ya incluye los de `start`.
    after_start_ops = [o for o in cash_ops if start < o.date <= end]

    def sum_kind(ops, *kinds: str) -> float:
        return sum(o.amount for o in ops if o.kind in kinds)

    total_deposits = sum_kind(period_ops, OperationKind.DEPOSIT)
    total_withdrawals_raw = sum_kind(period_ops, OperationKind.WITHDRAWAL)
    # XTB suele registrar retiradas con importe negativo; mostramos el módulo.
    total_withdrawals = -total_withdrawals_raw
    net_inflows = total_deposits + total_withdrawals_raw

    total_commissions = sum_kind(period_ops, OperationKind.COMMISSION)
    # XTB no siempre saca la comisión como operación de efectivo; también la
    # registra en la columna `Commission` de las posiciones.
    for pos in (closed_positions or []):
        if pos.commission:
            when = (pos.close_time or pos.open_time).date()
            if start <= when <= end:
                total_commissions += pos.commission
    total_fees = sum_kind(period_ops, OperationKind.FEE)
    total_dividends = sum_kind(period_ops, OperationKind.DIVIDEND)
    total_interest = sum_kind(period_ops, OperationKind.INTEREST)

    absolute_change = capital_final - capital_inicial
    pct_change = (absolute_change / capital_inicial) if abs(capital_inicial) > 1e-9 else None
    # Inflows externos que no son rendimiento: aportaciones, retiradas y traspasos
    pnl_net_inflows = (sum_kind(after_start_ops, OperationKind.DEPOSIT)
                       + sum_kind(after_start_ops, OperationKind.WITHDRAWAL)
                       + sum_kind(after_start_ops, OperationKind.TRANSFER))
    pnl_excluding_inflows = absolute_change - pnl_net_inflows

    open_positions = list(last.positions) if last else []

    return CapitalSummary(
        start_date=days[0].day if days else date.today(),
        end_date=days[-1].day if days else date.today(),
        n_days=len(days),
        currency=currency,
        capital_inicial=round(capital_inicial, 2),
        capital_final=round(capital_final, 2),
        cash_final=round(last.cash, 2) if last else 0.0,
        holdings_value_final=round(last.holdings_value, 2) if last else 0.0,
        absolute_change=round(absolute_change, 2),
        pct_change=round(pct_change, 4) if pct_change is not None else None,
        max_capital=round(max(totals), 2) if totals else 0.0,
        min_capital=round(min(totals), 2) if totals else 0.0,
        max_drawdown_pct=round(max_dd, 4),
        total_deposits=round(total_deposits, 2),
        total_withdrawals=round(total_withdrawals, 2),
        net_inflows=round(net_inflows, 2),
        total_commissions=round(total_commissions, 2),
        total_fees=round(total_fees, 2),
        total_dividends=round(total_dividends, 2),
        total_interest=round(total_interest, 2),
        pnl_excluding_inflows=round(pnl_excluding_inflows, 2),
        open_positions=open_positions,
    )


def _dedupe(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for it in items:
        if it and it not in seen:
            seen.add(it)
            out.append(it)
    return out
