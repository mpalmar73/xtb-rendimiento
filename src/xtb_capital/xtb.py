"""Lectura y normalización de exportaciones XTB a Excel.

XTB exporta los informes de cuenta (``.xlsx``) en varias hojas. Los nombres
de hoja y de columna dependen del idioma de la cuenta (inglés/español) y de
la versión. Este módulo es *tolerante*: detecta la hoja correcta, encuentra
la fila de cabeceras y mapea columnas por alias (inglés + español, sin
acentos, insensible a mayúsculas).

Estructura típica de una exportación XTB (nombres EN / ES):

  - **Cash Operations / Operaciones de efectivo**
      Type/Tipo · Ticker · Time/Fecha · Amount/Importe · Comment/Comentario · ID
  - **Closed Positions / Posiciones cerradas**
      Position · Symbol/Ticker · Type/Tipo · Volume/Volumen ·
      Open time/Hora apertura · Open price/Precio apertura ·
      Close time/Hora cierre · Close price/Precio cierre · ...
  - **Open Positions / Posiciones abiertas**
      Position · Symbol/Ticker · Type/Tipo · Volume/Volumen ·
      Open time/Hora apertura · Open price/Precio apertura · ...

Para reconstruir el capital necesitamos dos cosas:

  1. **Efectivo**: sumamos TODOS los ``Amount`` de *Cash Operations* hasta
     cada día. No hace falta clasificar el tipo para el efectivo.
  2. **Posiciones**: reconstruimos la cantidad de cada activo día a día.
     Fuente principal: *Closed Positions* + *Open Positions* (tienen
     volumen y fechas). Fuente alternativa si no existen esas hojas:
     filas de compra/venta de *Cash Operations* con volumen explícito o
     deducible del comentario.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from .textutils import normalize_header, normalize_text, parse_datetime, parse_number

__all__ = [
    "CashOperation",
    "Position",
    "HoldingEvent",
    "XTBExport",
    "OperationKind",
    "load_xtb",
    "classify_operation",
    "build_holding_events",
]


# --------------------------------------------------------------------------- #
# Tipos de operación
# --------------------------------------------------------------------------- #


class OperationKind:
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    STOCK_PURCHASE = "stock_purchase"
    STOCK_SELL = "stock_sell"
    COMMISSION = "commission"
    FEE = "fee"
    DIVIDEND = "dividend"
    DIVIDEND_TAX = "dividend_tax"
    INTEREST = "interest"
    INTEREST_TAX = "interest_tax"
    SWAP = "swap"
    ROLLOVER = "rollover"
    TAX = "tax"
    TRANSFER = "transfer"
    CORRECTION = "correction"
    OTHER = "other"


# Palabras clave (normalizadas: sin acentos, minúsculas) por tipo.
# El orden importa: se comprueban las más específicas primero.
_KIND_KEYWORDS: list[tuple[str, list[str]]] = [
    (OperationKind.DIVIDEND_TAX, [
        "dividend tax", "impuesto sobre dividendo", "impuesto dividendo",
        "retencion dividendo", "retencion sobre dividendo", "wht", "withholding",
        "impuesto sobre dividendos", "dividendo impuesto",
    ]),
    (OperationKind.DIVIDEND, [
        "dividend", "dividendo", "dividendos", "dividendo accionario",
    ]),
    (OperationKind.INTEREST_TAX, [
        "interest tax", "impuesto sobre interes", "impuesto interes",
        "retencion interes", "free funds interest tax", "impuesto sobre intereses",
    ]),
    (OperationKind.COMMISSION, [
        "commission", "comision", "comisiones", "comision de", "comission",
    ]),
    (OperationKind.FEE, [
        "fee", "tasa", "gasto", "coste", "costo", "cuota",
        "mantenimiento", "financing fee", "administration", "administrativ",
    ]),
    (OperationKind.INTEREST, [
        "interest", "interes", "intereses", "free funds interest",
        "interes libre", "interes sobre saldo", "credit interest",
    ]),
    # STOCK_SELL antes que STOCK_PURCHASE: "close buy" contiene "buy".
    (OperationKind.STOCK_SELL, [
        "stock sell", "stock sale", "venta de accion", "venta accion",
        "venta de acciones", "venta acciones", "venta", "sell", "sale",
        "open sell", "close buy", "close sell", "short", "vendita", "vente",
    ]),
    (OperationKind.STOCK_PURCHASE, [
        "stock purchase", "compra de accion", "compra accion",
        "compra de acciones", "compra acciones", "compra", "purchase",
        "open buy", "buy", "long", "acquisto", "achat", "koop",
    ]),
    (OperationKind.DEPOSIT, [
        "deposit", "deposito", "depositos", "ingreso", "consignacion",
        "transfer in", "incoming transfer", "credit", "abono", "recarga",
        "cash deposit", "deposito en efectivo",
    ]),
    (OperationKind.WITHDRAWAL, [
        "withdrawal", "withdraw", "retirada", "extraccion", "retiro",
        "transfer out", "outgoing transfer", "debit",
        "cash withdrawal", "retirada de efectivo",
    ]),
    (OperationKind.SWAP, ["swap", "rollover swap", "overnight", "financing"]),
    (OperationKind.ROLLOVER, ["rollover", "rolado"]),
    (OperationKind.TAX, [
        "tax", "impuesto", "irpf", "fiscal", "retencion", "withholding tax",
        "sell tax", "tax on",
    ]),
    (OperationKind.TRANSFER, ["transfer", "traspaso", "transferencia", "traspaso de"]),
    (OperationKind.CORRECTION, ["correction", "correccion", "ajuste", "adjustment", "cancel"]),
]


def classify_operation(raw_type: Any) -> str:
    """Clasifica el tipo de operación XTB en una categoría normalizada."""
    text = normalize_text(raw_type)
    if not text:
        return OperationKind.OTHER
    for kind, keywords in _KIND_KEYWORDS:
        for kw in keywords:
            if kw in text:
                return kind
    return OperationKind.OTHER


# --------------------------------------------------------------------------- #
# Alias de columnas (normalizados)
# --------------------------------------------------------------------------- #

CASH_SHEET_ALIASES = [
    "cash operations", "cash operation", "operaciones de efectivo",
    "operaciones efectivo", "movimientos de efectivo", "movimientos efectivo",
    "cash", "caja", "account history", "historico de efectivo",
    "historial de efectivo", "operaciones", "cash ops", "movimientos",
    "extracto", "account statement", "statement", "ledger",
]
CLOSED_SHEET_ALIASES = [
    "closed positions", "closed position", "posiciones cerradas",
    "posiciones cerrada", "closed trades", "operaciones cerradas",
    "posiciones cerradas ", "historial de posiciones", "closed",
]
OPEN_SHEET_ALIASES = [
    "open positions", "open position", "posiciones abiertas",
    "posiciones abierta", "open trades", "posiciones abiertas",
    "posiciones actuales", "open", "posiciones",
]

# Columnas de Operaciones de efectivo
CASH_TYPE_ALIASES = ["type", "tipo", "operation", "operacion", "kind", "categoria", "category", "movimiento"]
# NOTA: NO incluir "instrument"/"instrumento" aquí. XTB tiene columna
# `Instrument` (nombre del activo, p.ej. "Airbus") SEPARADA de `Ticker`
# (símbolo, p.ej. "AIR.FR"). El ticker correcto está en `Ticker`/`Symbol`.
CASH_TICKER_ALIASES = ["ticker", "symbol", "simbolo", "symbolname", "activo", "asset"]
CASH_TIME_ALIASES = [
    "time", "fecha", "hora", "timestamp", "date", "fecha y hora", "fecha hora",
    "fecha operacion", "fecha de operacion", "fecha y hora operacion",
    "operation time", "date time", "datetime", "booking date", "value date",
]
CASH_AMOUNT_ALIASES = [
    "amount", "importe", "cantidad", "monto", "cash",
    "amount eur", "importe eur", "effective amount", "net amount", "importe neto",
    "cash amount", "monto total", "total", "saldo movimiento",
]
CASH_COMMENT_ALIASES = ["comment", "comentario", "notas", "note", "notes", "description", "descripcion", "detalle", "detail", "observaciones"]
CASH_ID_ALIASES = ["id", "identificador", "numero", "operation id", "id operacion", "id de operacion", "referencia", "reference", "transaction id"]
CASH_VOLUME_ALIASES = ["volume", "volumen", "qty", "quantity", "units", "titulos", "num titulos", "numero de titulos", "size", "shares", "acciones", "nominal"]
CASH_PRICE_ALIASES = ["price", "precio", "rate", "tipo de cambio", "open price", "precio apertura", "precio unitario"]

# Columnas de posiciones
POS_TICKER_ALIASES = ["ticker", "symbol", "simbolo", "symbolname", "activo", "asset"]
POS_TYPE_ALIASES = ["type", "tipo", "direction", "direccion", "side", "posicion type", "order type", "buy sell", "compra venta"]
POS_VOLUME_ALIASES = ["volume", "volumen", "qty", "quantity", "cantidad", "units", "titulos", "num titulos", "numero de titulos", "size", "shares", "acciones", "nominal", "lots"]
POS_ID_ALIASES = ["position", "posicion", "position id", "id", "identificador"]
POS_OPEN_TIME_ALIASES = [
    "open time", "open date", "hora apertura", "hora de apertura", "fecha apertura",
    "fecha de apertura", "open time utc", "opened",
]
POS_OPEN_PRICE_ALIASES = [
    "open price", "open rate", "precio apertura", "precio de apertura",
    "precio de compra", "purchase price", "entry price", "precio entrada", "open price ", "price open",
]
POS_CLOSE_TIME_ALIASES = [
    "close time", "close date", "hora cierre", "hora de cierre", "fecha cierre",
    "fecha de cierre", "close time utc", "closed",
]
POS_CLOSE_PRICE_ALIASES = [
    "close price", "close rate", "precio cierre", "precio de cierre",
    "precio de venta", "sale price", "exit price", "precio salida", "close price ", "price close",
]
POS_COMMISSION_ALIASES = ["commission", "comision", "comisiones", "comision de", "fee", "tasa"]
POS_CATEGORY_ALIASES = ["category", "categoria", "categoría"]
POS_CURRENT_PRICE_ALIASES = ["current price", "precio actual", "precio de mercado"]
POS_CURRENT_VALUE_ALIASES = ["value", "current value", "market value", "valor actual", "valor de mercado"]
POS_NET_PROFIT_ALIASES = ["net profit", "profit/loss", "profit loss", "beneficio neto", "ganancia neta"]
POS_GROSS_PROFIT_ALIASES = ["gross profit", "beneficio bruto", "ganancia bruta"]
POS_MARGIN_ALIASES = ["margin", "margen"]
POS_SWAP_ALIASES = ["swap"]
POS_ROLLOVER_ALIASES = ["rollover"]

# Valores de dirección
_BUY_VALUES = {"buy", "compra", "long", "1", "b", "c", "bought", "comprado", "acquisto", "achat"}
_SELL_VALUES = {"sell", "venta", "short", "0", "s", "v", "sold", "vendido", "vendita", "vente"}


# --------------------------------------------------------------------------- #
# Estructuras de datos
# --------------------------------------------------------------------------- #


@dataclass
class CashOperation:
    """Una fila de *Cash Operations* normalizada."""

    kind: str
    raw_type: str
    ticker: str | None
    timestamp: datetime
    amount: float
    comment: str = ""
    op_id: str = ""
    volume: float | None = None
    price: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def date(self):  # noqa: D401 - conveniencia
        return self.timestamp.date()


@dataclass
class Position:
    """Una posición cerrada o abierta normalizada."""

    ticker: str
    direction: str  # "BUY" o "SELL"
    volume: float
    open_time: datetime
    open_price: float | None = None
    close_time: datetime | None = None
    close_price: float | None = None
    position_id: str = ""
    commission: float | None = None
    category: str = ""
    current_price: float | None = None
    current_value: float | None = None
    net_profit: float | None = None
    gross_profit: float | None = None
    margin: float | None = None
    swap: float | None = None
    rollover: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_closed(self) -> bool:
        return self.close_time is not None


@dataclass
class HoldingEvent:
    """Evento de cambio de posición sobre un activo."""

    ticker: str
    timestamp: datetime
    delta: float  # +qty compra / -qty venta
    price_hint: float | None = None  # precio conocido, para rellenar huecos

    @property
    def date(self):
        return self.timestamp.date()


@dataclass
class XTBExport:
    """Contenido normalizado de una exportación XTB."""

    cash_operations: list[CashOperation] = field(default_factory=list)
    closed_positions: list[Position] = field(default_factory=list)
    open_positions: list[Position] = field(default_factory=list)
    sheets: dict[str, list[list[Any]]] = field(default_factory=dict)
    cash_sheet: str | None = None
    closed_sheet: str | None = None
    open_sheet: str | None = None
    open_positions_as_of: datetime | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def has_positions_sheets(self) -> bool:
        return bool(self.closed_positions or self.open_positions)


# --------------------------------------------------------------------------- #
# Carga del Excel
# --------------------------------------------------------------------------- #


def load_xtb(path: str | Path) -> XTBExport:
    """Lee un Excel exportado por XTB y lo normaliza."""
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError(
            "Se necesita 'pandas' y 'openpyxl' para leer el Excel de XTB. "
            "Instálalos con: pip install pandas openpyxl"
        ) from exc

    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"No se encuentra el archivo: {path}")

    # Leemos todas las hojas sin cabecera para localizar la fila de cabeceras.
    try:
        raw_sheets: dict[str, Any] = pd.read_excel(path, sheet_name=None, header=None, dtype=object)
    except Exception as exc:
        raise RuntimeError(f"No se pudo leer el Excel '{path}': {exc}") from exc

    export = XTBExport()
    export.sheets = {name: df.values.tolist() for name, df in raw_sheets.items()}

    if not raw_sheets:
        export.warnings.append("El Excel no contiene hojas.")
        return export

    cash_name = _find_sheet(raw_sheets, CASH_SHEET_ALIASES, exclude=("closed", "open", "cerrad", "abiert"))
    closed_name = _find_sheet(raw_sheets, CLOSED_SHEET_ALIASES, require_any=("closed", "cerrad"))
    open_name = _find_sheet(raw_sheets, OPEN_SHEET_ALIASES, require_any=("open", "abiert", "actual"))

    export.cash_sheet = cash_name
    export.closed_sheet = closed_name
    export.open_sheet = open_name

    if cash_name is not None:
        rows = _sheet_rows(raw_sheets[cash_name])
        header_idx, colmap = _detect_header(rows, required_any=[CASH_AMOUNT_ALIASES, CASH_TIME_ALIASES])
        if header_idx is None:
            export.warnings.append(
                f"Hoja '{cash_name}': no se encontró la fila de cabeceras "
                "(se necesitan al menos columnas de importe y fecha)."
            )
        else:
            export.cash_operations = _parse_cash_operations(
                rows[header_idx + 1:], colmap, headers=rows[header_idx],
            )
    else:
        export.warnings.append(
            "No se encontró la hoja de operaciones de efectivo "
            f"(buscado entre: {CASH_SHEET_ALIASES[:6]}...). Hojas: {list(raw_sheets)}"
        )

    if closed_name is not None:
        rows = _sheet_rows(raw_sheets[closed_name])
        header_idx, colmap = _detect_header(rows, required_any=[POS_VOLUME_ALIASES, POS_OPEN_TIME_ALIASES, POS_TICKER_ALIASES])
        if header_idx is not None:
            export.closed_positions = _parse_positions(
                rows[header_idx + 1:], colmap, closed=True, headers=rows[header_idx],
            )
        else:
            export.warnings.append(f"Hoja '{closed_name}': no se encontró la fila de cabeceras.")

    if open_name is not None:
        rows = _sheet_rows(raw_sheets[open_name])
        export.open_positions_as_of = _parse_positions_as_of(rows)
        header_idx, colmap = _detect_header(rows, required_any=[POS_VOLUME_ALIASES, POS_OPEN_TIME_ALIASES, POS_TICKER_ALIASES])
        if header_idx is not None:
            export.open_positions = _parse_positions(
                rows[header_idx + 1:], colmap, closed=False, headers=rows[header_idx],
            )
        else:
            export.warnings.append(f"Hoja '{open_name}': no se encontró la fila de cabeceras.")

    return export


# --------------------------------------------------------------------------- #
# Helpers de detección
# --------------------------------------------------------------------------- #


def _sheet_rows(df: Any) -> list[list[Any]]:
    rows = df.values.tolist() if hasattr(df, "values") else list(df)
    return [list(r) for r in rows]


def _norm_sheet(name: Any) -> str:
    return normalize_text(str(name))


def _find_sheet(sheets: dict[str, Any], aliases: list[str], exclude: tuple[str, ...] = (), require_any: tuple[str, ...] = ()) -> str | None:
    """Encuentra el nombre real de la hoja comparando alias normalizados."""
    norm_aliases = [normalize_text(a) for a in aliases]
    best: tuple[int, str] | None = None
    for name in sheets:
        nname = _norm_sheet(name)
        if any(x in nname for x in exclude):
            continue
        if require_any and not any(x in nname for x in require_any):
            continue
        score = 0
        for alias in norm_aliases:
            if not alias:
                continue
            if nname == alias:
                score = max(score, 100)
            elif nname.startswith(alias) or nname.endswith(alias):
                score = max(score, 80)
            elif alias in nname:
                score = max(score, 60)
        if score and (best is None or score > best[0]):
            best = (score, name)
    return best[1] if best else None


def _norm_cell(cell: Any) -> str:
    header = normalize_header(cell)
    return f"{header} percent" if "%" in str(cell) else header


def _match_column(headers: list[str], aliases: list[str]) -> int | None:
    """Devuelve el índice de la columna que mejor casa con los alias."""
    norm_aliases = [normalize_header(a) for a in aliases if normalize_header(a)]
    # 1) coincidencia exacta
    for i, h in enumerate(headers):
        if h in norm_aliases:
            return i
    # 2) el alias está contenido en la cabecera
    for i, h in enumerate(headers):
        if not h:
            continue
        for alias in norm_aliases:
            if alias and alias in h:
                return i
    return None


def _detect_header(rows: list[list[Any]], required_any: list[list[str]], scan: int = 15) -> tuple[int | None, dict[str, int]]:
    """Busca la fila de cabeceras en las primeras ``scan`` filas.

    Devuelve (índice_fila, mapa). El mapa contiene claves semánticas
    ('amount','time','type','ticker','volume',...) -> índice de columna.
    """
    best: tuple[int, int, dict[str, int]] | None = None
    for idx in range(min(scan, len(rows))):
        headers = [_norm_cell(c) for c in rows[idx]]
        if not any(headers):
            continue
        score = 0
        for group in required_any:
            if _match_column(headers, group) is not None:
                score += 1
        # La fila de cabeceras tiene varias celdas de texto no vacías
        nonempty = sum(1 for h in headers if h)
        if score == 0:
            continue
        if best is None or (score, nonempty) > (best[0], best[1]):
            best = (score, nonempty, idx)

    if best is None:
        return None, {}

    header_idx = best[2]
    headers = [_norm_cell(c) for c in rows[header_idx]]
    colmap = _build_colmap(headers)
    return header_idx, colmap


def _build_colmap(headers: list[str]) -> dict[str, int]:
    """Mapea claves semánticas a índices de columna."""
    specs = {
        # efectivo
        "amount": CASH_AMOUNT_ALIASES,
        "time": CASH_TIME_ALIASES,
        "type": CASH_TYPE_ALIASES,
        "ticker": CASH_TICKER_ALIASES,
        "comment": CASH_COMMENT_ALIASES,
        "id": CASH_ID_ALIASES,
        "volume": CASH_VOLUME_ALIASES,
        "price": CASH_PRICE_ALIASES,
        # posiciones
        "pticker": POS_TICKER_ALIASES,
        "ptype": POS_TYPE_ALIASES,
        "pvolume": POS_VOLUME_ALIASES,
        "pid": POS_ID_ALIASES,
        "pcommission": POS_COMMISSION_ALIASES,
        "pcategory": POS_CATEGORY_ALIASES,
        "open_time": POS_OPEN_TIME_ALIASES,
        "open_price": POS_OPEN_PRICE_ALIASES,
        "close_time": POS_CLOSE_TIME_ALIASES,
        "close_price": POS_CLOSE_PRICE_ALIASES,
        "current_price": POS_CURRENT_PRICE_ALIASES,
        "current_value": POS_CURRENT_VALUE_ALIASES,
        "net_profit": POS_NET_PROFIT_ALIASES,
        "gross_profit": POS_GROSS_PROFIT_ALIASES,
        "margin": POS_MARGIN_ALIASES,
        "swap": POS_SWAP_ALIASES,
        "rollover": POS_ROLLOVER_ALIASES,
    }
    colmap: dict[str, int] = {}
    # Las columnas de fecha se resuelven antes que las numéricas para evitar
    # que una cabecera como "Value date" se confunda con "Amount".
    ordered_keys = sorted(specs, key=lambda k: 0 if "time" in k or k.endswith("date") else 1)
    for key in ordered_keys:
        aliases = specs[key]
        if key == "pid":
            aliases = [alias for alias in aliases if normalize_header(alias) not in ("position", "posicion")]
        idx = _match_column(headers, aliases)
        if idx is None and key == "pid":
            idx = next((i for i, header in enumerate(headers) if header in ("position", "posicion")), None)
        if idx is not None:
            colmap[key] = idx
    return colmap


def _cell(row: list[Any], idx: int | None) -> Any:
    if idx is None or idx >= len(row):
        return None
    return row[idx]


def _json_value(value: Any) -> Any:
    if value is None or type(value).__name__ in ("NAType", "NaTType"):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _raw_record(headers: list[Any], row: list[Any]) -> dict[str, Any]:
    raw: dict[str, Any] = {}
    for index, value in enumerate(row):
        header = _clean_category(headers[index]) if index < len(headers) else ""
        key = header or f"column_{index + 1}"
        if key in raw:
            key = f"{key}_{index + 1}"
        raw[key] = _json_value(value)
    return raw


def _clean_ticker(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in ("nan", "none", "-"):
        return None
    return text.upper()


def _clean_category(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if not text or normalize_text(text) in ("nan", "none", "-"):
        return ""
    return text


# --------------------------------------------------------------------------- #
# Parseo de filas
# --------------------------------------------------------------------------- #


def _parse_cash_operations(
    rows: list[list[Any]],
    colmap: dict[str, int],
    headers: list[Any] | None = None,
) -> list[CashOperation]:
    headers = headers or []
    ops: list[CashOperation] = []
    for row in rows:
        if not any(c is not None and str(c).strip() for c in row):
            continue
        amount = parse_number(_cell(row, colmap.get("amount")))
        ts = parse_datetime(_cell(row, colmap.get("time")))
        raw_type = _cell(row, colmap.get("type"))
        # Filas sin importe o sin fecha no aportan capital; las ignoramos.
        if amount is None or ts is None:
            continue
        # Filas de subtotal/resumen que XTB a veces añade
        if normalize_text(raw_type) in ("total", "subtotal", "suma"):
            continue
        kind = classify_operation(raw_type)
        ticker = _clean_ticker(_cell(row, colmap.get("ticker")))
        comment = "" if _cell(row, colmap.get("comment")) is None else str(_cell(row, colmap.get("comment"))).strip()
        op_id = "" if _cell(row, colmap.get("id")) is None else str(_cell(row, colmap.get("id"))).strip()
        volume = parse_number(_cell(row, colmap.get("volume")))
        price = parse_number(_cell(row, colmap.get("price")))
        raw = _raw_record(headers, row)
        ops.append(CashOperation(
            kind=kind,
            raw_type="" if raw_type is None else str(raw_type).strip(),
            ticker=ticker,
            timestamp=ts,
            amount=amount,
            comment=comment,
            op_id=op_id,
            volume=volume,
            price=price,
            raw=raw,
        ))
    ops.sort(key=lambda o: o.timestamp)
    return ops


def _norm_direction(value: Any) -> str:
    text = normalize_text(value)
    if text in _SELL_VALUES or any(v in text for v in ("sell", "venta", "short", "vendita")):
        return "SELL"
    if text in _BUY_VALUES or any(v in text for v in ("buy", "compra", "long", "acquisto")):
        return "BUY"
    return "BUY"  # por defecto


def _parse_positions(
    rows: list[list[Any]],
    colmap: dict[str, int],
    closed: bool,
    headers: list[Any] | None = None,
) -> list[Position]:
    headers = headers or []
    positions: list[Position] = []
    ticker_key = "pticker" if "pticker" in colmap else "ticker"
    categories: dict[str, str] = {}
    for row in rows:
        ticker = _clean_ticker(_cell(row, colmap.get(ticker_key)))
        category = _clean_category(_cell(row, colmap.get("pcategory")))
        if ticker and category:
            categories[ticker] = category
    for row in rows:
        if not any(c is not None and str(c).strip() for c in row):
            continue
        ticker = _clean_ticker(_cell(row, colmap.get(ticker_key)))
        if ticker is None:
            continue
        volume = parse_number(_cell(row, colmap.get("pvolume")))
        open_time = parse_datetime(_cell(row, colmap.get("open_time")))
        if volume is None or volume == 0 or open_time is None:
            continue
        direction = _norm_direction(_cell(row, colmap.get("ptype")))
        open_price = parse_number(_cell(row, colmap.get("open_price")))
        close_time = parse_datetime(_cell(row, colmap.get("close_time"))) if closed else None
        close_price = parse_number(_cell(row, colmap.get("close_price"))) if closed else None
        pos_id = "" if _cell(row, colmap.get("pid")) is None else str(_cell(row, colmap.get("pid"))).strip()
        commission = parse_number(_cell(row, colmap.get("pcommission")))
        category = _clean_category(_cell(row, colmap.get("pcategory"))) or categories.get(ticker, "")
        raw = _raw_record(headers, row)
        positions.append(Position(
            ticker=ticker,
            direction=direction,
            volume=abs(volume),
            open_time=open_time,
            open_price=open_price,
            close_time=close_time,
            close_price=close_price,
            position_id=pos_id,
            commission=commission,
            category=category,
            current_price=parse_number(_cell(row, colmap.get("current_price"))),
            current_value=parse_number(_cell(row, colmap.get("current_value"))),
            net_profit=parse_number(_cell(row, colmap.get("net_profit"))),
            gross_profit=parse_number(_cell(row, colmap.get("gross_profit"))),
            margin=parse_number(_cell(row, colmap.get("margin"))),
            swap=parse_number(_cell(row, colmap.get("swap"))),
            rollover=parse_number(_cell(row, colmap.get("rollover"))),
            raw=raw,
        ))
    positions.sort(key=lambda p: p.open_time)
    return positions


def _parse_positions_as_of(rows: list[list[Any]]) -> datetime | None:
    for row in rows:
        if not row:
            continue
        label = normalize_text(row[0])
        if "data as of report generated" in label or "datos a fecha de generacion" in label:
            if len(row) > 1:
                return parse_datetime(row[1])
    return None


# --------------------------------------------------------------------------- #
# Reconstrucción de posiciones (holdings)
# --------------------------------------------------------------------------- #


def build_holding_events(export: XTBExport) -> tuple[list[HoldingEvent], list[str]]:
    """Construye la lista de eventos de cambio de posición por activo.

    Fuente principal: *Closed Positions* + *Open Positions*.
    Fuente alternativa (si no hay esas hojas): filas de compra/venta de
    *Cash Operations* con volumen explícito o deducible del comentario.
    """
    warnings: list[str] = []
    events: list[HoldingEvent] = []

    def add(ticker: str, ts: datetime, delta: float, hint: float | None) -> None:
        if ticker and delta:
            events.append(HoldingEvent(ticker=ticker, timestamp=ts, delta=delta, price_hint=hint))

    if export.has_positions_sheets:
        for pos in export.closed_positions:
            sign = 1.0 if pos.direction == "BUY" else -1.0
            add(pos.ticker, pos.open_time, sign * pos.volume, pos.open_price)
            if pos.close_time is not None:
                add(pos.ticker, pos.close_time, -sign * pos.volume, pos.close_price)
        for pos in export.open_positions:
            sign = 1.0 if pos.direction == "BUY" else -1.0
            add(pos.ticker, pos.open_time, sign * pos.volume, pos.open_price)
    else:
        # Fallback: reconstruir desde operaciones de efectivo de compra/venta.
        trades = [o for o in export.cash_operations if o.kind in (OperationKind.STOCK_PURCHASE, OperationKind.STOCK_SELL)]
        if trades:
            for op in trades:
                if not op.ticker:
                    warnings.append(
                        f"Operación de {op.raw_type!r} sin ticker ({op.timestamp}, {op.amount}); "
                        "no se puede contar para el valor de las posiciones."
                    )
                    continue
                vol = _operation_volume(op)
                if vol is None or vol == 0:
                    warnings.append(
                        f"No se pudo determinar el volumen de {op.raw_type!r} {op.ticker} "
                        f"({op.timestamp}); se ignora para el valor de las posiciones."
                    )
                    continue
                sign = 1.0 if op.kind == OperationKind.STOCK_PURCHASE else -1.0
                hint = op.price
                if hint is None:
                    hint = abs(op.amount) / vol if vol else None
                add(op.ticker, op.timestamp, sign * vol, hint)
        elif not export.cash_operations:
            warnings.append("No hay operaciones ni posiciones; el capital será siempre el efectivo.")

    events.sort(key=lambda e: e.timestamp)
    return events, warnings


_VOL_PATTERNS = [
    re.compile(r"(?i)(?:open|close|apertura|cierre|compra|venta|buy|sell)\s+(?:buy|sell|long|short)?\s*([0-9]+(?:[.,][0-9]+)?)"),
    re.compile(r"(?i)\b([0-9]+(?:[.,][0-9]+)?)\s*(?:shares|acciones|titulos|units|unidades)\b"),
    re.compile(r"(?i)(?:qty|quantity|volume|volumen|cantidad)\s*[:=]?\s*([0-9]+(?:[.,][0-9]+)?)"),
]


def _operation_volume(op: CashOperation) -> float | None:
    """Volumen de una operación de compra/venta: explícito o deducido."""
    if op.volume is not None and op.volume != 0:
        return abs(op.volume)
    # Buscar en el comentario
    for text in (op.comment, op.raw_type):
        if not text:
            continue
        for pat in _VOL_PATTERNS:
            m = pat.search(text)
            if m:
                val = parse_number(m.group(1))
                if val:
                    return abs(val)
    # Último recurso: importe / precio unitario
    if op.price and op.price > 0 and op.amount:
        qty = abs(op.amount) / op.price
        if qty > 0:
            return qty
    return None
