"""Generación del informe HTML autocontenido (sin dependencias externas).

El HTML resultante no necesita internet: CSS, gráfico SVG y datos van
incrustados. Idioma: español.
"""

from __future__ import annotations

import html
from datetime import date, datetime
from typing import Any

from .capital import CapitalResult, DayCapital, PositionSnapshot

__all__ = ["render_html"]

# --------------------------------------------------------------------------- #
# Formato español
# --------------------------------------------------------------------------- #


def fmt_money(value: float | None, currency: str = "EUR", decimals: int = 2) -> str:
    if value is None:
        return "—"
    s = f"{value:,.{decimals}f}"
    # Convertir formato anglosajón a español: 1,234.56 -> 1.234,56
    s = s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return f"{s} {currency}".strip()


def fmt_num(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "—"
    s = f"{value:,.{decimals}f}"
    return s.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def fmt_pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{fmt_num(value * 100, 2)} %"


def fmt_date(d: date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "—"


def _esc(text: Any) -> str:
    return html.escape("" if text is None else str(text))


# --------------------------------------------------------------------------- #
# Gráfico SVG
# --------------------------------------------------------------------------- #


def svg_chart(days: list[DayCapital], currency: str, width: int = 1000, height: int = 380) -> str:
    if not days:
        return '<p class="muted">Sin datos para graficar.</p>'

    pad_l, pad_r, pad_t, pad_b = 78, 18, 18, 46
    w = width - pad_l - pad_r
    h = height - pad_t - pad_b

    totals = [d.total for d in days]
    cashes = [d.cash for d in days]
    all_vals = totals + cashes
    ymin = min(all_vals)
    ymax = max(all_vals)
    if ymax - ymin < 1e-9:
        ymax = ymin + 1.0
    # margen del 5%
    span = ymax - ymin
    ymin -= span * 0.05
    ymax += span * 0.05

    n = len(days)
    def x(i: int) -> float:
        return pad_l + (w * i / (n - 1) if n > 1 else w / 2)

    def y(v: float) -> float:
        return pad_t + h - (h * (v - ymin) / (ymax - ymin))

    def polyline(values: list[float]) -> str:
        pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values))
        return pts

    # Rejilla horizontal + etiquetas Y
    grid = []
    n_grid = 4
    for g in range(n_grid + 1):
        gy = pad_t + h * g / n_grid
        val = ymax - (ymax - ymin) * g / n_grid
        grid.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{pad_l + w}" y2="{gy:.1f}" class="grid"/>'
            f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" class="axis-label" text-anchor="end">{_esc(fmt_money(val, "", 0))}</text>'
        )

    # Etiquetas X: primera, mitad, última
    xlabels = []
    idxs = sorted({0, n // 2, n - 1}) if n > 1 else [0]
    for i in idxs:
        anchor = "start" if i == 0 else ("end" if i == n - 1 else "middle")
        xlabels.append(
            f'<text x="{x(i):.1f}" y="{pad_t + h + 22}" class="axis-label" text-anchor="{anchor}">'
            f'{_esc(fmt_date(days[i].day))}</text>'
        )

    # Línea de capital inicial
    baseline = ""
    if pad_t <= y(capital_start(totals)) <= pad_t + h:
        yb = y(capital_start(totals))
        baseline = f'<line x1="{pad_l}" y1="{yb:.1f}" x2="{pad_l + w}" y2="{yb:.1f}" class="baseline"/>'

    return f"""
<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="Evolución diaria del capital">
  <rect x="{pad_l}" y="{pad_t}" width="{w}" height="{h}" class="plot-bg"/>
  {''.join(grid)}
  {baseline}
  <polyline points="{polyline(cashes)}" class="line-cash" fill="none"/>
  <polyline points="{polyline(totals)}" class="line-total" fill="none"/>
  {''.join(xlabels)}
</svg>
<div class="legend">
  <span class="key key-total"></span> Capital total
  <span class="key key-cash"></span> Efectivo
  <span class="key key-base"></span> Capital inicial
</div>
"""


def capital_start(totals: list[float]) -> float:
    return totals[0] if totals else 0.0


# --------------------------------------------------------------------------- #
# HTML
# --------------------------------------------------------------------------- #


def render_html(result: CapitalResult, *, title: str = "Evolución de mi capital",
                source_file: str | None = None, generated_at: datetime | None = None) -> str:
    s = result.summary
    ccy = result.account_currency
    days = result.days
    generated_at = generated_at or datetime.now()

    # ---- Tarjetas de resumen ----
    change_color = "pos" if s.absolute_change >= 0 else "neg"
    cards = [
        ("Capital final", fmt_money(s.capital_final, ccy), ""),
        ("Capital inicial", fmt_money(s.capital_inicial, ccy), ""),
        ("Cambio", fmt_money(s.absolute_change, ccy), change_color),
        ("Rentabilidad", fmt_pct(s.pct_change), change_color),
        ("Resultado sin aportaciones", fmt_money(s.pnl_excluding_inflows, ccy),
         "pos" if s.pnl_excluding_inflows >= 0 else "neg"),
        ("Efectivo", fmt_money(s.cash_final, ccy), ""),
        ("Activos + P/L CFD", fmt_money(s.holdings_value_final, ccy), ""),
        ("Máx. caída", fmt_pct(s.max_drawdown_pct), "neg"),
    ]
    cards_html = "".join(
        f'<div class="card"><div class="card-label">{_esc(label)}</div>'
        f'<div class="card-value {cls}">{_esc(value)}</div></div>'
        for label, value, cls in cards
    )

    # ---- Aportaciones / costes ----
    flows = [
        ("Aportaciones", fmt_money(s.total_deposits, ccy)),
        ("Retiradas", fmt_money(s.total_withdrawals, ccy)),
        ("Aportación neta", fmt_money(s.net_inflows, ccy)),
        ("Comisiones", fmt_money(s.total_commissions, ccy)),
        ("Otros gastos", fmt_money(s.total_fees, ccy)),
        ("Dividendos", fmt_money(s.total_dividends, ccy)),
        ("Intereses", fmt_money(s.total_interest, ccy)),
    ]
    flows_html = "".join(
        f"<tr><td>{_esc(k)}</td><td class='num'>{_esc(v)}</td></tr>" for k, v in flows
    )

    # ---- Tabla día a día ----
    rows_html = []
    for d in reversed(days):  # más reciente arriba
        cls = "pos" if d.day_change >= 0 else "neg"
        rows_html.append(
            "<tr>"
            f"<td>{fmt_date(d.day)}</td>"
            f"<td class='num'>{_esc(fmt_money(d.cash, ccy))}</td>"
            f"<td class='num'>{_esc(fmt_money(d.holdings_value, ccy))}</td>"
            f"<td class='num strong'>{_esc(fmt_money(d.total, ccy))}</td>"
            f"<td class='num {cls}'>{_esc(fmt_money(d.day_change, ccy))}</td>"
            f"<td class='num {cls}'>{_esc(fmt_pct(d.day_change_pct))}</td>"
            "</tr>"
        )
    table_html = "".join(rows_html)

    # ---- Posiciones abiertas al final ----
    pos_html = _positions_table(s.open_positions, ccy)

    # ---- Símbolos ----
    sym_rows = "".join(
        "<tr>"
        f"<td>{_esc(r['xtb_ticker'])}</td>"
        f"<td>{_esc(r['symbol_used'])}</td>"
        f"<td>{_esc(r['instrument_currency'])}</td>"
        f"<td class='num'>{_esc(r['n_prices'])}</td>"
        "</tr>"
        for r in result.resolved_symbols
    )

    # ---- Avisos ----
    if result.warnings:
        warn_items = "".join(f"<li>{_esc(w)}</li>" for w in result.warnings)
        warnings_html = f'<ul class="warnings">{warn_items}</ul>'
    else:
        warnings_html = '<p class="muted">Sin avisos.</p>'

    chart_html = svg_chart(days, ccy)

    meta_rows = [
        ("Periodo", f"{fmt_date(s.start_date)} → {fmt_date(s.end_date)} ({s.n_days} días)"),
        ("Moneda de la cuenta", ccy),
        ("Fuente de precios", _esc(result.provider)),
        ("Operaciones de efectivo", str(result.cash_operations_count)),
        ("Eventos de posición", str(result.holdings_events_count)),
        ("Archivo origen", _esc(source_file or "—")),
        ("Generado", generated_at.strftime("%d/%m/%Y %H:%M")),
    ]
    meta_html = "".join(f"<tr><td>{_esc(k)}</td><td>{v}</td></tr>" for k, v in meta_rows)

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
  :root {{
    --bg:#0f172a; --panel:#1e293b; --text:#e2e8f0; --muted:#94a3b8;
    --pos:#22c55e; --neg:#ef4444; --accent:#38bdf8; --cash:#a78bfa;
    --grid:#334155; --border:#334155;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text);
         font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }}
  .wrap {{ max-width: 1080px; margin: 0 auto; padding: 28px 20px 60px; }}
  h1 {{ font-size: 1.7rem; margin: 0 0 4px; }}
  h2 {{ font-size: 1.15rem; margin: 34px 0 12px; border-bottom:1px solid var(--border); padding-bottom:6px; }}
  .subtitle {{ color: var(--muted); margin: 0 0 24px; font-size:.95rem; }}
  .muted {{ color: var(--muted); }}
  .cards {{ display:grid; grid-template-columns: repeat(auto-fit,minmax(190px,1fr)); gap:12px; }}
  .card {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:14px 16px; }}
  .card-label {{ color:var(--muted); font-size:.78rem; text-transform:uppercase; letter-spacing:.04em; }}
  .card-value {{ font-size:1.25rem; font-weight:600; margin-top:6px; }}
  .pos {{ color: var(--pos); }} .neg {{ color: var(--neg); }} .strong {{ font-weight:600; }}
  .panel {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:16px; }}
  .chart {{ width:100%; height:auto; }}
  .plot-bg {{ fill: transparent; }}
  .grid {{ stroke: var(--grid); stroke-width:1; }}
  .baseline {{ stroke: var(--muted); stroke-width:1; stroke-dasharray:4 4; }}
  .axis-label {{ fill: var(--muted); font-size:11px; }}
  .line-total {{ stroke: var(--accent); stroke-width:2; }}
  .line-cash {{ stroke: var(--cash); stroke-width:1.5; stroke-dasharray:3 3; }}
  .legend {{ color:var(--muted); font-size:.85rem; margin-top:8px; display:flex; gap:18px; flex-wrap:wrap; }}
  .key {{ display:inline-block; width:14px; height:3px; margin-right:6px; vertical-align:middle; }}
  .key-total {{ background: var(--accent); }} .key-cash {{ background: var(--cash); }} .key-base {{ background: var(--muted); }}
  table {{ width:100%; border-collapse: collapse; font-size:.9rem; }}
  th, td {{ padding:7px 10px; border-bottom:1px solid var(--border); text-align:left; }}
  th {{ color:var(--muted); font-weight:600; font-size:.78rem; text-transform:uppercase; letter-spacing:.03em; }}
  td.num, th.num {{ text-align:right; font-variant-numeric: tabular-nums; }}
  .table-wrap {{ max-height: 560px; overflow:auto; border:1px solid var(--border); border-radius:12px; }}
  .table-wrap thead th {{ position: sticky; top:0; background: var(--panel); }}
  .two-col {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; }}
  @media (max-width: 800px) {{ .two-col {{ grid-template-columns:1fr; }} }}
  .warnings {{ color:#fbbf24; background:#1e293b; border:1px solid #78350f; border-radius:10px; padding:12px 18px 12px 30px; }}
  .warnings li {{ margin:4px 0; }}
  footer {{ margin-top:40px; color:var(--muted); font-size:.8rem; }}
  code {{ background:#0b1220; padding:2px 6px; border-radius:5px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>{_esc(title)}</h1>
  <p class="subtitle">
    Evolución día a día del capital total (efectivo + valor de posiciones a precio de cierre),
    calculado desde tu exportación de XTB. Periodo {fmt_date(s.start_date)} → {fmt_date(s.end_date)}.
    Moneda: <strong>{_esc(ccy)}</strong>.
  </p>

  <div class="cards">{cards_html}</div>

  <h2>Evolución diaria</h2>
  <div class="panel">{chart_html}</div>

  <h2>Movimientos y resultados</h2>
  <div class="two-col">
    <div class="panel"><table><tbody>{flows_html}</tbody></table></div>
    <div class="panel"><table><tbody>{meta_html}</tbody></table></div>
  </div>

  <h2>Posiciones abiertas al final del periodo</h2>
  <div class="panel">{pos_html}</div>

  <h2>Detalle día a día</h2>
  <div class="table-wrap">
    <table>
      <thead><tr>
        <th>Fecha</th><th class="num">Efectivo</th><th class="num">Activos + P/L CFD</th>
        <th class="num">Capital total</th><th class="num">Δ día</th><th class="num">Δ %</th>
      </tr></thead>
      <tbody>{table_html}</tbody>
    </table>
  </div>

  <h2>Equivalencia de símbolos (XTB → proveedor)</h2>
  <div class="panel">
    <table>
      <thead><tr><th>Ticker XTB</th><th>Símbolo proveedor</th><th>Moneda activo</th><th class="num">Cierres</th></tr></thead>
      <tbody>{sym_rows or '<tr><td colspan="4" class="muted">Sin activos con posición.</td></tr>'}</tbody>
    </table>
  </div>

  <h2>Avisos</h2>
  {warnings_html}

  <footer>
    Informe generado por <code>xtb-capital</code>. Precios de cierre diarios obtenidos de
    <strong>{_esc(result.provider)}</strong>. No es asesoramiento financiero.
    Los valores pueden diferir ligeramente de los que muestra XTB (divisas, splits, redondeo).
  </footer>
</div>
</body>
</html>
"""


def _positions_table(positions: list[PositionSnapshot], currency: str) -> str:
    if not positions:
        return '<p class="muted">Sin posiciones abiertas al final del periodo.</p>'
    rows = "".join(
        "<tr>"
        f"<td>{_esc(p.category or '—')}</td>"
        f"<td>{_esc(p.ticker)}</td>"
        f"<td>{_esc(p.symbol_used)}</td>"
        f"<td class='num'>{fmt_num(p.quantity, 4)}</td>"
        f"<td class='num'>{_esc(fmt_money(p.price, p.currency))}</td>"
        f"<td class='num strong'>{_esc(fmt_money(p.value, currency)) if p.category.upper() == 'CFD' else '—'}</td>"
        f"<td class='num'>{_esc(fmt_money(p.notional_value, currency)) if p.notional_value is not None else '—'}</td>"
        f"<td class='num'>{_esc(fmt_money(p.margin_used, currency)) if p.margin_used is not None else '—'}</td>"
        + ("<td class='neg'>sin precio</td>" if p.price_missing else "<td></td>")
        + "</tr>"
        for p in positions
    )
    return (
        "<table><thead><tr><th>Tipo</th><th>Ticker</th><th>Símbolo</th><th class='num'>Cantidad</th>"
        "<th class='num'>Precio actual</th><th class='num'>P/L no realizado</th>"
        "<th class='num'>Exposición nominal</th><th class='num'>Margen</th><th></th></tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )
