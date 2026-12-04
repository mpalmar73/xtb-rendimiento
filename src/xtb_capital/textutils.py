"""Utilidades de normalización de texto, números y fechas.

XTB exporta sus informes tanto en inglés como en español, con acentos,
distintos separadores de miles/decimales y varios formatos de fecha.
Aquí centralizamos la "higiene" de los datos para poder ser tolerantes
con el formato concreto de cada exportación.
"""

from __future__ import annotations

import math
import re
import unicodedata
from datetime import date, datetime, time
from typing import Any

__all__ = [
    "normalize_text",
    "normalize_header",
    "parse_number",
    "parse_datetime",
    "parse_date",
    "strip_accents",
]


def strip_accents(text: str) -> str:
    """Elimina tildes/diacríticos: 'Operación' -> 'Operacion'."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_text(text: Any) -> str:
    """Normaliza un texto: minúsculas, sin acentos, espacios colapsados."""
    if text is None:
        return ""
    raw = str(text)
    raw = raw.replace("\xa0", " ")  # espacio duro de Excel
    raw = strip_accents(raw).lower()
    raw = re.sub(r"[^0-9a-zA-Z]+", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def normalize_header(text: Any) -> str:
    """Normaliza el nombre de una columna para comparar con alias."""
    return normalize_text(text)


# --------------------------------------------------------------------------- #
# Números
# --------------------------------------------------------------------------- #


def parse_number(value: Any) -> float | None:
    """Convierte un valor (número o texto) a float, tolerando formatos.

    Soporta:
      - números nativos de Excel (int/float)
      - separador decimal con punto o coma
      - separador de miles con punto, coma o espacio
      - negativos entre paréntesis: ``(1.234,56)``
      - símbolos de moneda y porcentaje sueltos
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        result = float(value)
        # pandas usa NaN para celdas vacías; no es un número válido
        if math.isnan(result) or math.isinf(result):
            return None
        return result
    # pandas.NA / None-like
    if type(value).__name__ in ("NAType", "NaTType"):
        return None
    # Las fechas nunca son un número (aunque pandas las pase como objeto)
    if isinstance(value, (datetime, date, time)):
        return None

    text = str(value).strip()
    if not text:
        return None

    negative = False
    # Negativo entre paréntesis: (123,45)
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1].strip()

    # Signo inicial
    if text.startswith("-"):
        negative = not negative
        text = text[1:].strip()
    elif text.startswith("+"):
        text = text[1:].strip()

    # Quitar símbolos de moneda / % / letras alrededor, manteniendo dígitos . , -
    text = re.sub(r"[^\d.,\-\s\u00a0]", "", text).strip()
    if not text:
        return None

    text = _normalize_number_separators(text)

    try:
        result = float(text)
    except ValueError:
        return None
    return -result if negative else result


def _normalize_number_separators(text: str) -> str:
    """Normaliza separadores de miles/decimales a un único punto decimal.

    Reglas (en orden de prioridad):
      - Si aparecen '.' y ',': el que esté más a la derecha es el decimal.
      - Si solo aparece un separador una vez: es decimal.
      - Si un separador aparece varias veces: es de miles y se elimina.
      - Espacios (incl. espacio duro) usados como miles se eliminan.
    """
    has_dot = "." in text
    has_comma = "," in text

    if has_dot and has_comma:
        if text.rfind(".") > text.rfind(","):
            text = text.replace(",", "")  # 1,234.56 -> miles con coma
        else:
            text = text.replace(".", "").replace(",", ".")  # 1.234,56
    elif has_comma:
        if text.count(",") == 1:
            text = text.replace(",", ".")  # 123,45 decimal
        else:
            text = text.replace(",", "")  # 1,234,567 miles
    elif has_dot:
        if text.count(".") > 1:
            text = text.replace(".", "")  # 1.234.567 miles
        # un solo punto -> decimal

    # Espacios usados como separador de miles
    text = re.sub(r"(?<=\d)[\s\u00a0](?=\d{3}\b)", "", text)
    text = text.replace("\u00a0", " ").replace(" ", "")
    return text


# --------------------------------------------------------------------------- #
# Fechas
# --------------------------------------------------------------------------- #

# Formatos que XTB usa según idioma/versión. El orden importa.
_DATETIME_FORMATS = [
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H.%M.%S",
    "%Y-%m-%d %H.%M",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H.%M.%S",
    "%d/%m/%Y %H.%M",
    "%d-%m-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d.%m.%Y %H:%M:%S",
    "%d.%m.%Y %H:%M",
    "%m/%d/%Y",
    "%Y/%m/%d",
    "%Y%m%d",
    "%d %b %Y",
    "%d %B %Y",
]


def parse_datetime(value: Any) -> datetime | None:
    """Convierte un valor a datetime naive (sin zona horaria).

    Acepta datetime/date nativos, timestamps numéricos de Excel y cadenas
    en varios formatos. XTB no suele incluir zona horaria; si la trae,
    se descarta convirtiendo a hora local del informe.
    """
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if type(value).__name__ in ("NAType", "NaTType"):
        return None
    if isinstance(value, datetime):
        return _drop_tz(value)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _from_excel_serial(float(value))
    if isinstance(value, time):
        return None

    text = str(value).strip()
    if not text:
        return None

    # Limpiar sufijos de zona horaria comunes ("UTC", "GMT", "Z", "+01:00")
    cleaned = re.sub(r"\s*(UTC|GMT|CET|CEST|Z)\s*$", "", text, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"[+-]\d{2}:?\d{2}$", "", cleaned).strip()

    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue

    # Intento con pandas si está disponible (formatos raros)
    try:  # pragma: no cover - depende de pandas
        import pandas as pd

        parsed = pd.to_datetime(cleaned, dayfirst=_prefers_dayfirst(cleaned))
        if pd.isna(parsed):
            return None
        ts = parsed.to_pydatetime() if hasattr(parsed, "to_pydatetime") else parsed
        return _drop_tz(ts)
    except Exception:
        return None


def parse_date(value: Any) -> date | None:
    """Convierte un valor a date (sin hora)."""
    dt = parse_datetime(value)
    return dt.date() if dt is not None else None


def _prefers_dayfirst(text: str) -> bool:
    """Heurística para fechas DD/MM vs MM/DD en texto ambiguo."""
    m = re.match(r"\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", text)
    if m:
        first, second = int(m.group(1)), int(m.group(2))
        if first > 12:
            return True
        if second > 12:
            return False
    # Por defecto, XTB en español usa día/mes; inglés usa ISO. Ambiguo -> dayfirst.
    return True


def _drop_tz(dt: datetime) -> datetime:
    if dt.tzinfo is not None:
        return dt.replace(tzinfo=None)
    return dt


def _from_excel_serial(serial: float) -> datetime | None:
    """Convierte un número de serie de Excel (días desde 1899-12-30)."""
    if math.isnan(serial) or math.isinf(serial):
        return None
    if serial < 1 or serial > 60000:
        return None
    # Excel 1900 date system con el bug del año 1900; epoch 1899-12-30 funciona.
    from datetime import timedelta

    try:
        return datetime(1899, 12, 30) + timedelta(days=serial)
    except (OverflowError, ValueError):
        return None
