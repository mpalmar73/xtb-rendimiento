from __future__ import annotations

from datetime import date

from conftest import make_export

from xtb_capital.capital import compute_capital
from xtb_capital.prices import FakeProvider, PriceService
from xtb_capital.report import fmt_money, fmt_pct, render_html, svg_chart


def _result():
    svc = PriceService(FakeProvider({"SAN": {date(2024, 1, d): 5.0 for d in range(1, 15)}}, currency="EUR"),
                       account_currency="EUR")
    return compute_capital(make_export(), svc, account_currency="EUR",
                           start=date(2024, 1, 1), end=date(2024, 1, 7))


def test_fmt_money_spanish():
    assert fmt_money(1234.56, "EUR") == "1.234,56 EUR"
    assert fmt_money(-1000, "EUR") == "-1.000,00 EUR"
    assert fmt_money(None) == "—"


def test_fmt_pct():
    assert fmt_pct(0.05) == "5,00 %"
    assert fmt_pct(None) == "—"


def test_render_html_smoke():
    result = _result()
    html = render_html(result, title="Mi capital", source_file="xtb.xlsx")
    assert "<!DOCTYPE html>" in html
    assert 'lang="es"' in html
    assert "Mi capital" in html
    assert "Evolución diaria" in html
    assert "Detalle día a día" in html
    assert "<svg" in html
    # resumen con capital final
    assert "1.008,00" in html
    # no filtra datos sensibles raros
    assert html.count("<table") >= 1


def test_render_html_escapes():
    result = _result()
    result.warnings.append("<script>alert(1)</script>")
    html = render_html(result)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_svg_chart_empty():
    assert "Sin datos" in svg_chart([], "EUR")
