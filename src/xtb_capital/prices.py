"""Proveedores de precios de cierre diarios.

Por defecto se usa **Yahoo Finance** (API pública, sin clave). También hay
proveedores **Stooq** y **CSV local** (modo offline). La interfaz es
pequeña a propósito:

    fetch_daily(symbol, start, end) -> DailyCloses

Un `PriceService` añade encima:

  - **Resolución de símbolo**: XTB usa tickers propios; probamos el ticker
    tal cual y varios sufijos de bolsa (``.MC``, ``.DE``, ``.AS``...).
    Un fichero ``symbol_map.csv`` permite forzar la equivalencia.
  - **Caché en disco** (``.prices-cache/``) para no repetir descargas.
  - **Divisas (FX)**: si el activo cotiza en otra moneda que la cuenta,
    convertimos con el tipo de cambio diario de cierre.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Protocol

from .textutils import normalize_text, parse_date, parse_number

__all__ = [
    "DailyCloses",
    "ResolvedPrices",
    "PriceProvider",
    "YahooProvider",
    "StooqProvider",
    "CsvProvider",
    "FakeProvider",
    "PriceService",
    "PriceUnavailable",
    "load_symbol_map",
    "symbol_candidates",
]

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

# Sufijos de bolsa que probamos si el ticker pelado no devuelve datos.
YAHOO_SUFFIXES = [
    ".MC", ".DE", ".AS", ".PA", ".L", ".MI", ".SW", ".ST", ".OL", ".CO",
    ".HE", ".LS", ".BR", ".AX", ".TO", ".V", ".US", ".HK", ".NS", ".BO",
]
STOOQ_SUFFIXES = ["", ".us", ".es", ".mc", ".de", ".uk", ".pl", ".it", ".fr", ".nl"]


class PriceUnavailable(RuntimeError):
    """No se pudieron obtener precios para un símbolo."""


@dataclass
class DailyCloses:
    """Serie diaria de cierres para un símbolo."""

    symbol: str
    closes: dict[date, float]
    currency: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class ResolvedPrices:
    """Precios resueltos para un ticker XTB."""

    xtb_ticker: str
    symbol_used: str
    instrument_currency: str | None
    closes: dict[date, float]
    warnings: list[str] = field(default_factory=list)


class PriceProvider(Protocol):
    name: str

    def fetch_daily(self, symbol: str, start: date, end: date) -> DailyCloses: ...


# --------------------------------------------------------------------------- #
# Yahoo Finance
# --------------------------------------------------------------------------- #


class YahooProvider:
    """Proveedor basado en la API pública de gráficos de Yahoo Finance."""

    name = "yahoo"
    base_url = "https://query1.finance.yahoo.com/v8/finance/chart/"

    def __init__(self, timeout: int = 20, max_retries: int = 2, session: Any = None):
        self.timeout = timeout
        self.max_retries = max_retries
        if session is not None:
            self._session = session
        else:
            import requests

            self._session = requests.Session()
            self._session.headers.update({"User-Agent": USER_AGENT})

    def fetch_daily(self, symbol: str, start: date, end: date) -> DailyCloses:
        # Pedimos un margen extra al principio para poder rellenar hacia delante.
        period1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp()) - 14 * 86400
        period2 = int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp()) + 2 * 86400
        params = {"period1": period1, "period2": period2, "interval": "1d", "events": "history"}
        return self._fetch_chart(symbol, params)

    def fetch_latest(self, symbol: str, day: date) -> DailyCloses:
        """Pide velas diarias recientes y devuelve la más reciente."""
        start = day - timedelta(days=2)
        period1 = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
        period2 = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) + 86400
        params = {"period1": period1, "period2": period2, "interval": "1d", "events": "history"}
        result = self._fetch_chart(symbol, params)
        if not result.closes:
            return result
        latest_day = max(result.closes)
        return DailyCloses(
            symbol=result.symbol,
            closes={latest_day: result.closes[latest_day]},
            currency=result.currency,
            warnings=result.warnings,
        )

    def _fetch_chart(self, symbol: str, params: dict[str, int | str]) -> DailyCloses:
        url = f"{self.base_url}{_url_quote(symbol)}"
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = self._session.get(url, params=params, timeout=self.timeout)
                if resp.status_code == 429:
                    time.sleep(1.0 * (attempt + 1))
                    continue
                # 4xx (salvo 429): símbolo inexistente etc. No reintentar.
                if 400 <= resp.status_code < 500:
                    raise PriceUnavailable(
                        f"Yahoo Finance {resp.status_code} para '{symbol}'"
                    )
                resp.raise_for_status()
                payload = resp.json()
                return self._parse(symbol, payload)
            except PriceUnavailable:
                raise  # 4xx / no data: no reintentar
            except Exception as exc:  # noqa: BLE001 - reintentar fallos transitorios
                last_exc = exc
                time.sleep(0.3 * (attempt + 1))

        raise PriceUnavailable(f"Yahoo Finance no respondió para '{symbol}': {last_exc}")

    def _parse(self, symbol: str, payload: dict[str, Any]) -> DailyCloses:
        chart = payload.get("chart") or {}
        if chart.get("error"):
            raise PriceUnavailable(f"Yahoo Finance error para '{symbol}': {chart['error']}")
        results = chart.get("result") or []
        if not results:
            return DailyCloses(symbol=symbol, closes={}, currency=None,
                               warnings=[f"Sin datos para '{symbol}'."])
        res = results[0]
        meta = res.get("meta") or {}
        currency = meta.get("currency")
        tzname = meta.get("exchangeTimezoneName") or meta.get("timezone") or "UTC"
        try:
            from zoneinfo import ZoneInfo

            tz = ZoneInfo(tzname)
        except Exception:  # noqa: BLE001
            tz = timezone.utc

        timestamps = res.get("timestamp") or []
        quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        closes_raw = quote.get("close") or []
        # Usamos 'close' (precio de cierre sin ajustar) y NO 'adjclose',
        # porque los dividendos se contabilizan aparte como efectivo.
        closes: dict[date, float] = {}
        timestamps_by_day: dict[date, int] = {}
        for t, c in zip(timestamps, closes_raw):
            if c is None:
                continue
            try:
                timestamp = int(t)
                day = datetime.fromtimestamp(timestamp, timezone.utc).astimezone(tz).date()
            except (ValueError, OverflowError, OSError):
                continue
            if timestamp >= timestamps_by_day.get(day, 0):
                timestamps_by_day[day] = timestamp
                closes[day] = float(c)

        warnings: list[str] = []
        if not closes:
            warnings.append(f"Yahoo no devolvió cierres para '{symbol}'.")
        return DailyCloses(symbol=meta.get("symbol") or symbol, closes=closes, currency=currency, warnings=warnings)


# --------------------------------------------------------------------------- #
# Stooq
# --------------------------------------------------------------------------- #


class StooqProvider:
    """Proveedor CSV de Stooq (sin clave)."""

    name = "stooq"
    base_url = "https://stooq.com/q/d/l/"

    def __init__(self, timeout: int = 30, session: Any = None):
        self.timeout = timeout
        if session is not None:
            self._session = session
        else:
            import requests

            self._session = requests.Session()
            self._session.headers.update({"User-Agent": USER_AGENT})

    def fetch_daily(self, symbol: str, start: date, end: date) -> DailyCloses:
        params = {
            "s": symbol.lower(),
            "i": "d",
            "d1": (start - timedelta(days=14)).strftime("%Y%m%d"),
            "d2": (end + timedelta(days=1)).strftime("%Y%m%d"),
        }
        try:
            resp = self._session.get(self.base_url, params=params, timeout=self.timeout)
            resp.raise_for_status()
            text = resp.text
        except Exception as exc:  # noqa: BLE001
            raise PriceUnavailable(f"Stooq no respondió para '{symbol}': {exc}") from exc

        closes = _parse_stooq_csv(text)
        warnings = [] if closes else [f"Stooq no devolvió cierres para '{symbol}'."]
        return DailyCloses(symbol=symbol, closes=closes, currency=None, warnings=warnings)


def _parse_stooq_csv(text: str) -> dict[date, float]:
    import csv
    import io

    closes: dict[date, float] = {}
    reader = csv.reader(io.StringIO(text))
    header: list[str] | None = None
    for row in reader:
        if not row:
            continue
        if header is None:
            header = [normalize_text(h) for h in row]
            continue
        # Stooq devuelve "No data" cuando no hay serie
        if len(row) == 1:
            continue
        cols = {h: row[i] for i, h in enumerate(header) if i < len(row)}
        d = parse_date(cols.get("date"))
        c = parse_number(cols.get("close"))
        if d is not None and c is not None:
            closes[d] = c
    return closes


# --------------------------------------------------------------------------- #
# CSV local (offline)
# --------------------------------------------------------------------------- #


class CsvProvider:
    """Lee precios de CSV locales (modo offline).

    Busca ``<prices_dir>/<symbol>.csv`` (símbolo normalizado) o un único
    ``<prices_dir>/prices.csv`` con columna ``symbol``. Columnas aceptadas:
    ``date`` + ``close`` (alias: ``adj close``, ``price``, ``cierre``) y
    opcionalmente ``currency``/``symbol``.
    """

    name = "csv"

    def __init__(self, prices_dir: str | Path):
        self.prices_dir = Path(prices_dir)

    def fetch_daily(self, symbol: str, start: date, end: date) -> DailyCloses:
        if not self.prices_dir.exists():
            raise PriceUnavailable(f"No existe el directorio de precios: {self.prices_dir}")

        try:
            closes, currency = self._read_for(symbol)
        except PriceUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - CSV corrupto etc.
            raise PriceUnavailable(f"No se pudo leer precios CSV para '{symbol}': {exc}") from exc
        # Filtramos al rango pedido pero dejamos un margen para rellenar.
        lo = start - timedelta(days=14)
        filtered = {d: v for d, v in closes.items() if lo <= d <= end + timedelta(days=1)}
        warnings = [] if filtered else [f"CSV local sin datos para '{symbol}'."]
        return DailyCloses(symbol=symbol, closes=filtered, currency=currency, warnings=warnings)

    def _read_for(self, symbol: str) -> tuple[dict[date, float], str | None]:
        norm = _safe_filename(symbol)
        candidates = [
            self.prices_dir / f"{norm}.csv",
            self.prices_dir / f"{symbol}.csv",
            self.prices_dir / f"{norm.lower()}.csv",
        ]
        for path in candidates:
            if path.exists():
                return _read_price_csv(path, symbol=None)
        combined = self.prices_dir / "prices.csv"
        if combined.exists():
            return _read_price_csv(combined, symbol=symbol)
        raise PriceUnavailable(f"CSV local no encontrado para '{symbol}' en {self.prices_dir}")


def _safe_filename(symbol: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.=+-]", "_", symbol)


def _read_price_csv(path: Path, symbol: str | None) -> tuple[dict[date, float], str | None]:
    import pandas as pd

    df = pd.read_csv(path, dtype=object)
    cols = {normalize_text(c): c for c in df.columns}

    def pick(aliases: list[str]) -> str | None:
        for a in aliases:
            if a in cols:
                return cols[a]
        return None

    date_col = pick(["date", "fecha", "time", "dia", "day", "datetime"])
    close_col = pick(["close", "cierre", "precio cierre", "adj close", "adjclose", "price", "precio", "close price", "ultimo", "last"])
    sym_col = pick(["symbol", "ticker", "simbolo", "instrumento"])
    cur_col = pick(["currency", "moneda", "ccy", "divisa"])
    if date_col is None or close_col is None:
        raise PriceUnavailable(f"CSV '{path}' sin columnas date/close reconocibles.")

    closes: dict[date, float] = {}
    currency: str | None = None
    for _, row in df.iterrows():
        if symbol is not None and sym_col is not None:
            if normalize_text(row.get(sym_col)) != normalize_text(symbol):
                continue
        d = parse_date(row.get(date_col))
        c = parse_number(row.get(close_col))
        if d is None or c is None:
            continue
        closes[d] = c
        if cur_col is not None and row.get(cur_col) is not None and str(row.get(cur_col)).strip():
            currency = str(row.get(cur_col)).strip().upper()
    return closes, currency


# --------------------------------------------------------------------------- #
# FakeProvider (tests / ejemplos)
# --------------------------------------------------------------------------- #


class FakeProvider:
    """Proveedor en memoria para tests. No usa red."""

    name = "fake"

    def __init__(self, data: dict[str, dict[date, float]] | None = None, currency: str = "EUR",
                 currencies: dict[str, str] | None = None):
        # data: {symbol: {date: close}}
        self.data = data or {}
        self.currency = currency
        self.currencies = currencies or {}

    def fetch_daily(self, symbol: str, start: date, end: date) -> DailyCloses:
        series = self.data.get(symbol) or self.data.get(symbol.upper()) or {}
        lo = start - timedelta(days=14)
        filtered = {d: v for d, v in series.items() if lo <= d <= end + timedelta(days=1)}
        warnings = [] if filtered else [f"FakeProvider sin datos para '{symbol}'."]
        currency = self.currencies.get(symbol, self.currencies.get(symbol.upper(), self.currency))
        return DailyCloses(symbol=symbol, closes=filtered, currency=currency, warnings=warnings)


# --------------------------------------------------------------------------- #
# Mapa de símbolos
# --------------------------------------------------------------------------- #


@dataclass
class SymbolMapping:
    symbol: str
    currency: str | None = None


def load_symbol_map(path: str | Path | None) -> dict[str, SymbolMapping]:
    """Carga ``symbol_map.csv``: columnas ticker + symbol [+ currency]."""
    mapping: dict[str, SymbolMapping] = {}
    if not path:
        return mapping
    p = Path(path)
    if not p.exists():
        return mapping
    try:
        import pandas as pd

        df = pd.read_csv(p, dtype=object)
    except Exception:  # noqa: BLE001
        return mapping
    cols = {normalize_text(c): c for c in df.columns}
    ticker_col = cols.get("ticker") or cols.get("xtb ticker") or cols.get("simbolo") or cols.get("symbol")
    symbol_col = cols.get("symbol") or cols.get("provider symbol") or cols.get("yahoo") or cols.get("mapped symbol") or cols.get("mapping")
    currency_col = cols.get("currency") or cols.get("moneda")
    if ticker_col is None:
        return mapping
    for _, row in df.iterrows():
        key = str(row.get(ticker_col)).strip().upper()
        if not key or key == "NAN":
            continue
        target = row.get(symbol_col) if symbol_col else None
        target = str(target).strip() if target is not None and str(target).strip() and str(target).strip().lower() != "nan" else key
        currency = None
        if currency_col is not None and row.get(currency_col) is not None and str(row.get(currency_col)).strip().lower() not in ("", "nan"):
            currency = str(row.get(currency_col)).strip().upper()
        mapping[key] = SymbolMapping(symbol=target, currency=currency)
    return mapping


def symbol_candidates(ticker: str, provider_name: str, symbol_map: dict[str, SymbolMapping]) -> list[str]:
    """Lista ordenada de símbolos candidatos para un ticker XTB."""
    key = ticker.strip().upper()
    mapped = symbol_map.get(key)
    if mapped is not None:
        return [mapped.symbol]

    base = ticker.strip()
    seen: set[str] = set()
    ordered: list[str] = []

    def add(sym: str | None) -> None:
        if sym and sym not in seen:
            seen.add(sym)
            ordered.append(sym)

    def variants_of(name: str) -> list[str]:
        # XTB a veces usa guiones/puntos distintos que el proveedor
        out = [name, name.replace(".", "-"), name.replace("-", "."), name.replace(" ", "")]
        return [v for v in out if v]

    # Ticker tal cual (con su sufijo XTB si lo tiene)
    for v in variants_of(base):
        add(v)

    # XTB usa sufijos de bolsa propios (.ES, .NL, .FR, .DE, .PT, .IT...).
    # Lo separamos para probar equivalencias del proveedor.
    stem = base
    xtb_suffix: str | None = None
    if "." in base:
        stem, suf = base.rsplit(".", 1)
        if len(suf) <= 4 and suf.isalpha():
            xtb_suffix = suf.upper()
    # XTB a veces añade un '1' al ticker (SAN1.ES -> SAN, IBE1.ES -> IBE)
    stem_variants = [stem]
    if stem.endswith("1") and len(stem) > 1 and stem[:-1].isalpha():
        stem_variants.append(stem[:-1])

    is_yahoo = provider_name != "stooq"

    if is_yahoo:
        # Sufijo XTB -> sufijo Yahoo
        if xtb_suffix is not None:
            mapped = _XTB_TO_YAHOO_SUFFIX.get("." + xtb_suffix)
            for sv in stem_variants:
                if mapped is not None:
                    add(sv if mapped == "" else sv + mapped)
                add(sv)  # también el ticker sin sufijo
        # Añadir todos los sufijos Yahoo al stem
        for sv in stem_variants:
            for ysuf in YAHOO_SUFFIXES:
                if ysuf:
                    add(sv + ysuf)
            add(sv)
    else:
        # Stooq
        for sv in stem_variants:
            for ssuf in STOOQ_SUFFIXES:
                add(sv + ssuf)
            add(sv)
    return ordered


# XTB -> Yahoo: equivalencias de sufijo de bolsa.
_XTB_TO_YAHOO_SUFFIX = {
    ".ES": ".MC", ".MAD": ".MC", ".SPAIN": ".MC",
    ".NL": ".AS", ".AMS": ".AS", ".NETH": ".AS",
    ".FR": ".PA", ".EPA": ".PA", ".PAR": ".PA",
    ".DE": ".DE", ".XETRA": ".DE", ".XETR": ".DE", ".FRA": ".F", ".ETR": ".DE",
    ".PT": ".LS", ".LIS": ".LS",
    ".IT": ".MI", ".MIL": ".MI", ".BIT": ".MI",
    ".UK": ".L", ".LSE": ".L", ".GB": ".L", ".LON": ".L",
    ".US": "", ".NYSE": "", ".NASDAQ": "", ".ARCA": "",
    ".CH": ".SW", ".SWX": ".SW", ".SWI": ".SW",
    ".SE": ".ST", ".STO": ".ST", ".NO": ".OL", ".DK": ".CO", ".FI": ".HE",
    ".BE": ".BR", ".AU": ".AX", ".CA": ".TO", ".PL": ".WA", ".WA": ".WA",
    ".BR": ".SA", ".MX": ".MX", ".HK": ".HK",
}


def _url_quote(symbol: str) -> str:
    import urllib.parse

    return urllib.parse.quote(symbol, safe="")


# --------------------------------------------------------------------------- #
# PriceService
# --------------------------------------------------------------------------- #


class PriceService:
    """Resuelve símbolos, cachea y devuelve cierres + divisas."""

    def __init__(
        self,
        provider: PriceProvider,
        account_currency: str = "EUR",
        cache_dir: str | Path | None = None,
        symbol_map: dict[str, SymbolMapping] | None = None,
        use_cache: bool = True,
    ):
        self.provider = provider
        self.account_currency = (account_currency or "EUR").upper()
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.use_cache = use_cache and cache_dir is not None
        self.symbol_map = symbol_map or {}
        self._mem_cache: dict[str, DailyCloses] = {}
        self._resolved: dict[str, ResolvedPrices] = {}
        self.warnings: list[str] = []
        if self.use_cache:
            (self.cache_dir / self.provider.name).mkdir(parents=True, exist_ok=True)  # type: ignore[arg-type]

    # -- API pública ----------------------------------------------------- #

    def ticker_closes(self, xtb_ticker: str, start: date, end: date) -> ResolvedPrices:
        """Cierres diarios para un ticker XTB en el rango [start, end]."""
        key = f"{xtb_ticker}|{start}|{end}"
        if key in self._resolved:
            return self._resolved[key]

        mapped_currency: str | None = None
        mapped = self.symbol_map.get(xtb_ticker.strip().upper())
        if mapped is not None:
            mapped_currency = mapped.currency

        candidates = symbol_candidates(xtb_ticker, self.provider.name, self.symbol_map)
        # Limitamos el número de sondeos para no saturar la red.
        max_candidates = 8
        probe_candidates = candidates[:max_candidates]
        warnings: list[str] = []
        chosen: DailyCloses | None = None
        last_error: Exception | None = None

        for cand in probe_candidates:
            try:
                dc = self._fetch_cached(cand, start, end)
            except PriceUnavailable as exc:
                last_error = exc
                continue
            warnings.extend(dc.warnings)
            if dc.closes:
                chosen = dc
                break
            # Guardamos el primero por si ninguno trae datos
            if chosen is None:
                chosen = dc

        if chosen is None:
            msg = f"No se pudieron obtener precios para '{xtb_ticker}' (probados: {', '.join(candidates[:6])}...)."
            if last_error:
                msg += f" Último error: {last_error}"
            warnings.append(msg)
            resolved = ResolvedPrices(xtb_ticker=xtb_ticker, symbol_used=candidates[0] if candidates else xtb_ticker,
                                      instrument_currency=mapped_currency or self.account_currency,
                                      closes={}, warnings=warnings)
            self.warnings.extend(warnings)
            self._resolved[key] = resolved
            return resolved

        instrument_currency = (mapped_currency or chosen.currency or self.account_currency).upper()
        resolved = ResolvedPrices(
            xtb_ticker=xtb_ticker,
            symbol_used=chosen.symbol,
            instrument_currency=instrument_currency,
            closes=chosen.closes,
            warnings=warnings,
        )
        self.warnings.extend(warnings)
        self._resolved[key] = resolved
        return resolved

    def refresh_latest_close(self, xtb_ticker: str, start: date, end: date) -> ResolvedPrices:
        """Actualiza el último precio Yahoo tras resolver el ticker en la primera pasada."""
        key = f"{xtb_ticker}|{start}|{end}"
        resolved = self.ticker_closes(xtb_ticker, start, end)
        latest = self._refresh_latest_symbol(resolved.symbol_used, end)
        closes = dict(resolved.closes)
        closes.update(latest.closes)
        updated = ResolvedPrices(
            xtb_ticker=resolved.xtb_ticker,
            symbol_used=resolved.symbol_used,
            instrument_currency=(resolved.instrument_currency or latest.currency or self.account_currency).upper(),
            closes=closes,
            warnings=[*resolved.warnings, *latest.warnings],
        )
        self._resolved[key] = updated
        self._mem_cache[f"{resolved.symbol_used}|{start}|{end}"] = DailyCloses(
            symbol=latest.symbol,
            closes=closes,
            currency=latest.currency or resolved.instrument_currency,
            warnings=list(updated.warnings),
        )
        self.warnings.extend(latest.warnings)
        return updated

    def refresh_latest_fx(self, from_ccy: str, to_ccy: str, day: date) -> dict[date, float]:
        from_ccy = (from_ccy or to_ccy).upper()
        to_ccy = (to_ccy or from_ccy).upper()
        if from_ccy == to_ccy:
            return {}
        pair = f"{from_ccy}{to_ccy}=X"
        return self._refresh_latest_symbol(pair, day).closes

    def _refresh_latest_symbol(self, symbol: str, day: date) -> DailyCloses:
        fetch_latest = getattr(self.provider, "fetch_latest", None)
        if not callable(fetch_latest):
            raise PriceUnavailable(f"El proveedor '{self.provider.name}' no admite actualización de cotizaciones.")
        fetched = fetch_latest(symbol, day)
        closes = {d: value for d, value in fetched.closes.items() if d <= day}
        if not closes:
            raise PriceUnavailable(f"Yahoo no devolvió una cotización reciente para '{symbol}'.")

        cache_file = self._cache_path(symbol) if self.use_cache else None
        cached = self._load_cache(cache_file) if cache_file else None
        merged_closes = dict(cached.closes) if cached else {}
        merged_closes.update(closes)
        merged = DailyCloses(
            symbol=fetched.symbol or (cached.symbol if cached else symbol),
            closes=merged_closes,
            currency=fetched.currency or (cached.currency if cached else None),
            warnings=list(fetched.warnings),
        )
        if cache_file is not None:
            self._save_cache(cache_file, merged)
        return merged

    def fx_rates(self, from_ccy: str, to_ccy: str, start: date, end: date) -> tuple[dict[date, float], list[str]]:
        """Tipo de cambio diario de cierre ``from_ccy``->``to_ccy``.

        Devuelve (serie, avisos). Si ``from==to`` devuelve ``{d:1.0}``.
        """
        from_ccy = (from_ccy or to_ccy).upper()
        to_ccy = (to_ccy or from_ccy).upper()
        if from_ccy == to_ccy:
            return {}, []
        pair = f"{from_ccy}{to_ccy}=X"
        warnings: list[str] = []
        try:
            dc = self._fetch_cached(pair, start, end)
            series = dc.closes
            if not series:
                warnings.append(f"Sin datos FX para {pair}; asumo paridad 1.0.")
        except PriceUnavailable as exc:
            warnings.append(f"No se pudo obtener FX {pair}: {exc}. Asumo paridad 1.0.")
            series = {}
        self.warnings.extend(warnings)
        return series, warnings

    # -- Interno --------------------------------------------------------- #

    def _fetch_cached(self, symbol: str, start: date, end: date) -> DailyCloses:
        key = f"{symbol}|{start}|{end}"
        if key in self._mem_cache:
            return self._mem_cache[key]

        cache_file = self._cache_path(symbol) if self.use_cache else None
        cached = self._load_cache(cache_file) if cache_file else None
        if cached and cached.closes:
            # ¿Cubre el rango pedido? Si no, refetch y mergeamos.
            if _covers(cached, start, end):
                dc = self._filter_range(cached, start, end)
                self._mem_cache[key] = dc
                return dc

        fetched = self.provider.fetch_daily(symbol, start, end)
        merged = fetched
        if cached and cached.closes:
            merged_closes = dict(cached.closes)
            merged_closes.update(fetched.closes)
            merged = DailyCloses(
                symbol=fetched.symbol or cached.symbol,
                closes=merged_closes,
                currency=fetched.currency or cached.currency,
                warnings=fetched.warnings,
            )
        if cache_file is not None and merged.closes:
            self._save_cache(cache_file, merged)
        result = self._filter_range(merged, start, end)
        self._mem_cache[key] = result
        return result

    def _filter_range(self, dc: DailyCloses, start: date, end: date) -> DailyCloses:
        lo = start - timedelta(days=14)
        filtered = {d: v for d, v in dc.closes.items() if lo <= d <= end + timedelta(days=1)}
        return DailyCloses(symbol=dc.symbol, closes=filtered, currency=dc.currency, warnings=list(dc.warnings))

    def _cache_path(self, symbol: str) -> Path:
        assert self.cache_dir is not None
        return self.cache_dir / self.provider.name / f"{_safe_filename(symbol)}.json"

    def _load_cache(self, path: Path) -> DailyCloses | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        closes: dict[date, float] = {}
        for k, v in (raw.get("closes") or {}).items():
            d = parse_date(k)
            if d is not None:
                try:
                    closes[d] = float(v)
                except (ValueError, TypeError):
                    continue
        return DailyCloses(symbol=raw.get("symbol", path.stem), closes=closes, currency=raw.get("currency"))

    def _save_cache(self, path: Path, dc: DailyCloses) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "symbol": dc.symbol,
                "currency": dc.currency,
                "closes": {d.isoformat(): v for d, v in sorted(dc.closes.items())},
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }
            path.write_text(json.dumps(payload, indent=0), encoding="utf-8")
        except OSError:
            pass


def _covers(dc: DailyCloses, start: date, end: date) -> bool:
    """¿La serie cacheada cubre el rango hasta el último día laborable esperado?"""
    if not dc.closes:
        return False
    days = sorted(dc.closes)
    expected_last_day = end
    while expected_last_day.weekday() >= 5:
        expected_last_day -= timedelta(days=1)
    # No se modelan festivos bursátiles: si falta un cierre de día laborable,
    # volvemos a consultar al proveedor en vez de asumir que la caché está al día.
    return days[0] <= start and days[-1] >= expected_last_day

