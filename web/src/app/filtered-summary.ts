import { DayCapital, FilteredSummary } from './models';

/**
 * Recalcula el resumen para un rango de fechas filtrado, con la misma
 * convención que el backend Python (fin de día):
 *
 *   capital_inicial = total del día anterior al primer día del rango
 *   capital_final   = total del último día
 *   cambio          = capital_final - capital_inicial
 *   resultado_sin_aportaciones = cambio - inflows externos EN el rango (d1 < x <= d2)
 *      donde inflows = aportaciones + retiradas + traspasos, incluido el primer día
 *
 * Si no hay datos anteriores al rango, el capital inicial es cero.
 */
export function computeFilteredSummary(
  window: DayCapital[],
  currency = 'EUR',
  previousDayTotal = 0,
): FilteredSummary {
  if (window.length === 0) {
    return {
      start_date: '', end_date: '', n_days: 0, capital_inicial: 0, capital_final: 0,
      cash_final: 0, holdings_value_final: 0, cambio: 0, rentabilidad: null,
      net_inflows_window: 0, aportaciones: 0, retiradas: 0, traspasos: 0,
      resultado_sin_aportaciones: 0, comisiones: 0, otros_gastos: 0, dividendos: 0,
      intereses: 0, impuestos: 0, max_capital: 0, min_capital: 0, max_drawdown_pct: 0, is_profit: true,
    };
  }

  const sorted = [...window].sort((a, b) => a.date.localeCompare(b.date));
  const first = sorted[0];
  const last = sorted[sorted.length - 1];
  const capital_inicial = previousDayTotal;
  const capital_final = last.total;
  const cambio = capital_final - capital_inicial;
  const rentabilidad = Math.abs(capital_inicial) > 1e-9 ? cambio / capital_inicial : null;

  let aportaciones = 0, retiradas = 0, traspasos = 0, net_inflows_window = 0;
  let comisiones = 0, otros_gastos = 0, dividendos = 0, intereses = 0, impuestos = 0;
  // inflows que afectan al cambio: excluimos el primer día (ya está en capital_inicial)
  let pnl_net_inflows = 0;

  sorted.forEach((d) => {
    aportaciones += d.deposits;
    retiradas += d.withdrawals;       // negativo en XTB
    traspasos += d.transfers;
    net_inflows_window += d.net_inflow;
    comisiones += d.commissions;
    otros_gastos += d.fees;
    dividendos += d.dividends;
    intereses += d.interest;
    impuestos += d.taxes;
    pnl_net_inflows += d.net_inflow;
  });

  // máxima caída dentro del rango
  let peak = capital_inicial, max_dd = 0;
  const totals = sorted.map((d) => d.total);
  for (const t of totals) {
    peak = Math.max(peak, t);
    if (peak > 0) max_dd = Math.max(max_dd, (peak - t) / peak);
  }

  const resultado_sin_aportaciones = cambio - pnl_net_inflows;

  return {
    start_date: first.date,
    end_date: last.date,
    n_days: sorted.length,
    capital_inicial,
    capital_final,
    cash_final: last.cash,
    holdings_value_final: last.holdings_value,
    cambio,
    rentabilidad,
    net_inflows_window,
    aportaciones,
    retiradas: -retiradas, // módulo
    traspasos,
    resultado_sin_aportaciones,
    comisiones,
    otros_gastos,
    dividendos,
    intereses,
    impuestos,
    max_capital: Math.max(...totals),
    min_capital: Math.min(...totals),
    max_drawdown_pct: max_dd,
    is_profit: resultado_sin_aportaciones >= 0,
  };
}
