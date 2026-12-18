"""Modo combinado multi-cuenta.

Suma la evolución diaria de **varias cuentas XTB** en una **moneda común**.

Cada cuenta se calcula en su propia moneda (`EUR`, `USD`, …) y luego se
convierte día a día a la moneda combinada con el tipo de cambio de cierre
(FX de Yahoo). Los `Transfer` de dinero **entre tus propias cuentas** se
cancelan al sumar ambas, eliminando los bajones artificiales por cuenta.

Moneda de cada cuenta: se infiere del nombre del fichero
(`EUR_50800779...xlsx`, `USD_51247635...xlsx`) o se usa `--currency`.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from .capital import CapitalResult, DayCapital, _build_summary, compute_capital
from .prices import PriceService, PriceUnavailable
from .xtb import CashOperation, XTBExport, load_xtb

__all__ = ["compute_combined_capital", "infer_account_currency"]

_KNOWN_CCYS = (
    "EUR", "USD", "GBP", "CHF", "PLN", "SEK", "NOK", "DKK", "JPY", "CAD",
    "AUD", "NZD", "CZK", "HUF", "RON", "BGN", "TRY", "ZAR", "CNY", "HKD",
)

# Factoría de PriceService por moneda de cuenta
PriceServiceFactory = Callable[[str], PriceService]


def infer_account_currency(path: str | Path, default: str = "EUR") -> str:
    """Deduce la moneda de cuenta del nombre del fichero o usa `default`."""
    name = Path(path).stem.upper()
    for ccy in _KNOWN_CCYS:
        if name.startswith(ccy + "_") or name.endswith("_" + ccy) or ("_" + ccy + "_") in name or name.endswith("_" + ccy):
            return ccy
    # CRYPTO no implica moneda; usar default
    return default


def _day_range(start: date, end: date) -> list[date]:
    days = []
    d = start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)
    return days


def _forward_fill(raw: dict[date, float], days: list[date], default: float) -> dict[date, float]:
    out: dict[date, float] = {}
    sorted_raw = sorted(raw.items())
    n = len(sorted_raw); i = 0; last = None
    for d in days:
        while i < n and sorted_raw[i][0] <= d:
            last = sorted_raw[i][1]; i += 1
        out[d] = last if last is not None else default
    return out


def compute_combined_capital(
    inputs: list[str | Path],
    price_service_factory: PriceServiceFactory,
    combined_currency: str = "EUR",
    default_account_currency: str = "EUR",
    start: date | None = None,
    end: date | None = None,
    account_currencies: dict[str, str] | None = None,
) -> CapitalResult:
    """Calcula el capital combinado en `combined_currency`."""
    combined_currency = (combined_currency or "EUR").upper()
    account_currencies = {k.upper(): v.upper() for k, v in (account_currencies or {}).items()}

    # 1) Cargar exportaciones
    loaded: list[tuple[XTBExport, str, str]] = []  # (export, account_ccy, label)
    all_event_dates: list[date] = []
    merged_warnings: list[str] = []
    for inp in inputs:
        p = Path(inp)
        exp = load_xtb(p)
        acc_ccy = account_currencies.get(p.stem.upper()) or infer_account_currency(p, default_account_currency)
        loaded.append((exp, acc_ccy, p.name))
        merged_warnings.extend(exp.warnings)
        for o in exp.cash_operations:
            all_event_dates.append(o.date)
        # eventos de posición: usamos aproximación (fechas de apertura/cierre)
        for pos in exp.closed_positions:
            all_event_dates.append(pos.open_time.date())
            if pos.close_time:
                all_event_dates.append(pos.close_time.date())
        for pos in exp.open_positions:
            all_event_dates.append(pos.open_time.date())
        if exp.open_positions_as_of is not None:
            all_event_dates.append(exp.open_positions_as_of.date())

    today = date.today()
    if all_event_dates:
        data_start = min(all_event_dates); data_end = max(all_event_dates)
    else:
        data_start = start or today; data_end = end or data_start
    g_start = start or data_start
    g_end = end or data_end
    if g_end < g_start:
        if not all_event_dates:
            g_end = g_start
        else:
            raise ValueError(f"La fecha final ({g_end}) es anterior a la inicial ({g_start}).")
    days = _day_range(g_start, g_end)

    # 2) Por cuenta: serie diaria en su moneda + inflows convertidos
    combined_cash = {d: 0.0 for d in days}
    combined_hold = {d: 0.0 for d in days}
    combined_contributed = {d: 0.0 for d in days}
    combined_positions = {d: [] for d in days}
    combined_movements = {d: [] for d in days}
    combined_cash_movements = {d: [] for d in days}
    combined_opens = {d: [] for d in days}
    combined_ops: list[CashOperation] = []
    resolved_symbols: list[dict] = []
    total_ops = 0
    total_holding_events = 0
    _FLOW_FIELDS = ("deposits", "withdrawals", "transfers", "net_inflow",
                    "commissions", "fees", "dividends", "interest", "taxes")
    combined_flows = {d: {f: 0.0 for f in _FLOW_FIELDS} for d in days}

    for exp, acc_ccy, label in loaded:
        svc = price_service_factory(acc_ccy)
        sub = compute_capital(exp, svc, account_currency=acc_ccy, start=g_start, end=g_end)
        total_ops += sub.cash_operations_count
        total_holding_events += sub.holdings_events_count
        merged_warnings.extend(sub.warnings)
        resolved_symbols.extend(sub.resolved_symbols)

        if acc_ccy == combined_currency:
            fx_series = {d: 1.0 for d in days}
        else:
            raw_fx, fx_warnings = svc.fx_rates(acc_ccy, combined_currency, g_start, g_end)
            merged_warnings.extend(fx_warnings)
            if g_end == date.today() and svc.provider.name == "yahoo":
                try:
                    raw_fx.update(svc.refresh_latest_fx(acc_ccy, combined_currency, g_end))
                except PriceUnavailable as exc:
                    merged_warnings.append(
                        f"No se pudo actualizar hoy el cambio {acc_ccy}/{combined_currency} desde Yahoo; "
                        f"se conserva el último cambio disponible. {exc}"
                    )
            fx_series = _forward_fill(raw_fx, days, 1.0)

        sub_by_day = {d.day: d for d in sub.days}
        for d in days:
            sd = sub_by_day.get(d)
            if sd is None:
                continue
            fx = fx_series.get(d, 1.0) or 1.0
            combined_cash[d] += sd.cash * fx
            combined_hold[d] += sd.holdings_value * fx
            combined_contributed[d] += sd.net_contributed * fx
            combined_positions[d].extend(
                replace(
                    position,
                    value=round(position.value * fx, 2),
                    notional_value=(
                        None if position.notional_value is None
                        else round(position.notional_value * fx, 2)
                    ),
                    margin_used=(
                        None if position.margin_used is None
                        else round(position.margin_used * fx, 2)
                    ),
                    account=label,
                )
                for position in sd.positions
            )
            combined_movements[d].extend(replace(m, account=label) for m in sd.movements)
            combined_cash_movements[d].extend(
                replace(m, account=label) for m in sd.cash_movements
            )
            combined_opens[d].extend(
                replace(
                    position,
                    position_value=round(position.position_value * fx, 2),
                    notional_value=(
                        None if position.notional_value is None
                        else round(position.notional_value * fx, 2)
                    ),
                    margin_used=(
                        None if position.margin_used is None
                        else round(position.margin_used * fx, 2)
                    ),
                    fx_rate=round(position.fx_rate * fx, 8),
                    valuation_currency=combined_currency,
                    account=label,
                )
                for position in sd.opens
            )
            for field in _FLOW_FIELDS:
                combined_flows[d][field] += getattr(sd, field, 0.0) * fx

        # Convertir operaciones de efectivo a moneda combinada para el resumen
        for op in exp.cash_operations:
            if not (g_start <= op.date <= g_end):
                continue
            fx = _fx_on(fx_series, op.date, days)
            combined_ops.append(replace(op, amount=op.amount * fx))

    # 3) Construir serie combinada
    combined_days: list[DayCapital] = []
    prev_total: float | None = None
    for d in days:
        cash = combined_cash[d]; hold = combined_hold[d]; total = cash + hold
        change = 0.0 if prev_total is None else total - prev_total
        pct = None if prev_total is None or abs(prev_total) < 1e-9 else (total - prev_total) / prev_total
        combined_days.append(DayCapital(day=d, cash=cash, holdings_value=hold, total=total,
                                        net_contributed=combined_contributed[d],
                                        day_change=change, day_change_pct=pct,
                                        positions=combined_positions[d],
                                        movements=combined_movements[d],
                                        cash_movements=combined_cash_movements[d],
                                        opens=combined_opens[d],
                                        **combined_flows.get(d, {})))
        prev_total = total

    summary = _build_summary(combined_days, combined_ops, combined_currency, g_start, g_end, [])

    return CapitalResult(
        days=combined_days,
        summary=summary,
        warnings=_dedupe(merged_warnings),
        resolved_symbols=resolved_symbols,
        account_currency=combined_currency,
        provider=svc_name(loaded, price_service_factory, combined_currency),
        cash_operations_count=total_ops,
        holdings_events_count=total_holding_events,
    )


def _fx_on(fx_series: dict[date, float], d: date, days: list[date]) -> float:
    # buscar el fx conocido <= d, si no, 1.0
    best = 1.0
    for k in sorted(fx_series):
        if k <= d:
            best = fx_series[k]
        else:
            break
    return best or 1.0


def svc_name(loaded, factory, combined_currency) -> str:
    try:
        s = factory(combined_currency)
        return getattr(s.provider, "name", "yahoo")
    except Exception:  # noqa: BLE001
        return "yahoo"


def _dedupe(items: list[str]) -> list[str]:
    seen = set(); out = []
    for it in items:
        if it and it not in seen:
            seen.add(it); out.append(it)
    return out
