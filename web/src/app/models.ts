export interface PositionSnapshot {
  ticker: string;
  symbol_used: string;
  quantity: number;
  price: number | null;
  currency: string;
  value: number;
  price_missing: boolean;
  account?: string | null;
  category?: string;
  position_id?: string;
  notional_value?: number | null;
  margin_used?: number | null;
}

export interface DayMovement {
  timestamp: string;
  kind: string;
  description: string;
  amount: number | null;
  currency: string;
  ticker: string | null;
  volume: number | null;
  price: number | null;
  price_currency: string | null;
  comment: string;
  operation_id: string;
  account: string | null;
  raw?: Record<string, unknown>;
}

export interface DailyOpenPosition {
  raw: Record<string, unknown>;
  ticker: string;
  openDate: string;
  closeDate: string | null;
  tickerOpenValue: number | null;
  tickerCloseValue: number | null;
  units: number;
  type: 'CFD' | 'STD';
  operation: 'CALL' | 'PUT' | 'BUY';
  currency: string;
  valuationCurrency: string;
  fxRate: number;
  positionValue: number;
  unrealizedProfit: number | null;
  notionalValue: number | null;
  marginUsed: number | null;
  positionId: string;
  account: string | null;
}

export interface DayCapital {
  day?: string;
  cashMovement?: DayMovement[];
  opens?: DailyOpenPosition[];
  totalValue?: number;
  date: string;
  cash: number;
  holdings_value: number;
  total: number;
  net_contributed?: number;
  day_change: number;
  day_change_pct: number | null;
  deposits: number;
  withdrawals: number;
  transfers: number;
  net_inflow: number;
  commissions: number;
  fees: number;
  dividends: number;
  interest: number;
  taxes: number;
  positions?: PositionSnapshot[];
  movements?: DayMovement[];
}

export interface CapitalSummary {
  start_date: string;
  end_date: string;
  n_days: number;
  currency: string;
  capital_inicial: number;
  capital_final: number;
  cash_final: number;
  holdings_value_final: number;
  absolute_change: number;
  pct_change: number | null;
  max_capital: number;
  min_capital: number;
  max_drawdown_pct: number;
  total_deposits: number;
  total_withdrawals: number;
  net_inflows: number;
  total_commissions: number;
  total_fees: number;
  total_dividends: number;
  total_interest: number;
  pnl_excluding_inflows: number;
  open_positions?: PositionSnapshot[];
}

export interface CapitalData {
  kind: 'account' | 'combined';
  title: string;
  source: string;
  generated: string;
  summary: CapitalSummary;
  days: DayCapital[];
  warnings: string[];
  resolved_symbols: ResolvedSymbol[];
  account_currency: string;
  provider: string;
}

export interface ResolvedSymbol {
  xtb_ticker: string;
  symbol_used: string;
  instrument_currency: string;
  n_prices: number;
  symbol_warnings?: string[];
}

export interface ManifestAccount {
  id: string;
  name: string;
  file?: string;
  account_currency: string;
  json: string;
  n_days?: number;
  capital_final?: number;
}

export interface Manifest {
  generated: string;
  combined_currency: string;
  accounts: ManifestAccount[];
  combined?: ManifestAccount | null;
}

/** Resumen recalculado para un rango de fechas filtrado. */
export interface FilteredSummary {
  start_date: string;
  end_date: string;
  n_days: number;
  capital_inicial: number;
  capital_final: number;
  cash_final: number;
  holdings_value_final: number;
  cambio: number;                 // Δ capital total en el rango
  rentabilidad: number | null;    // cambio / capital_inicial
  net_inflows_window: number;     // aportaciones + retiradas + traspasos en el rango
  aportaciones: number;
  retiradas: number;
  traspasos: number;
  resultado_sin_aportaciones: number; // beneficio/pérdida excluyendo inflows externos
  comisiones: number;
  otros_gastos: number;
  dividendos: number;
  intereses: number;
  impuestos: number;
  max_capital: number;
  min_capital: number;
  max_drawdown_pct: number;
  /** ¿hay resultado positivo? */
  is_profit: boolean;
}
