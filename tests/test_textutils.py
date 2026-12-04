from __future__ import annotations

from datetime import date, datetime

import pytest

from xtb_capital.textutils import (
    normalize_text,
    parse_date,
    parse_datetime,
    parse_number,
    strip_accents,
)


def test_strip_accents():
    assert strip_accents("Operación") == "Operacion"
    assert strip_accents("Comisión") == "Comision"
    assert strip_accents("Título") == "Titulo"


def test_normalize_text():
    assert normalize_text("  Cash   Operations ") == "cash operations"
    assert normalize_text("Posiciones Cerradas") == "posiciones cerradas"
    assert normalize_text("Importe (EUR)") == "importe eur"
    assert normalize_text(None) == ""


@pytest.mark.parametrize(
    "value,expected",
    [
        (123, 123.0),
        (123.45, 123.45),
        ("123.45", 123.45),
        ("123,45", 123.45),          # decimal con coma (español)
        ("1.234,56", 1234.56),       # miles punto + decimal coma
        ("1,234.56", 1234.56),       # miles coma + decimal punto
        ("1.234.567", 1234567.0),    # miles punto
        ("1,234,567", 1234567.0),    # miles coma
        ("-50.0", -50.0),
        ("(1.234,56)", -1234.56),    # negativo entre paréntesis
        ("1 234,56", 1234.56),       # miles con espacio
        ("100 €", 100.0),
        ("", None),
        ("abc", None),
        (None, None),
    ],
)
def test_parse_number(value, expected):
    result = parse_number(value)
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)


def test_parse_number_native():
    assert parse_number(3.5) == 3.5
    assert parse_number("nan") is None


@pytest.mark.parametrize(
    "value,expected",
    [
        ("2024-01-02", date(2024, 1, 2)),
        ("2024-01-02 10:30:00", date(2024, 1, 2)),
        ("02/01/2024", date(2024, 1, 2)),       # DD/MM/YYYY
        ("02/01/2024 10:30", date(2024, 1, 2)),
        ("2024-01-02T10:30:00", date(2024, 1, 2)),
        ("2024-01-02 10:30:00 UTC", date(2024, 1, 2)),
        (datetime(2024, 1, 2, 10, 30), date(2024, 1, 2)),
        (date(2024, 1, 2), date(2024, 1, 2)),
        ("", None),
        (None, None),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


def test_parse_datetime_iso():
    dt = parse_datetime("2024-01-02 10:30:00")
    assert dt == datetime(2024, 1, 2, 10, 30, 0)
