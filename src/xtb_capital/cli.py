"""Interfaz de línea de comandos de ``xtb-capital``."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import __version__
from .capital import compute_capital
from .prices import CsvProvider, PriceService, StooqProvider, YahooProvider, load_symbol_map
from .report import render_html
from .textutils import parse_date
from .xtb import load_xtb

__all__ = ["main", "build_arg_parser"]


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="xtb-capital",
        description=(
            "Genera un informe HTML con la evolución día a día de tu capital "
            "a partir de un Excel exportado de XTB. Los precios de cierre "
            "diarios se obtienen automáticamente."
        ),
    )
    p.add_argument("input", nargs="+", help="Ruta(s) al Excel exportado por XTB (.xlsx). Varias = modo combinado.")
    p.add_argument("--combined-currency", default=None, metavar="EUR",
                   help="Modo combinado multi-cuenta: suma todas las cuentas en esta moneda (p.ej. EUR).")
    p.add_argument("-o", "--output", default="output/evolucion_capital.html",
                   help="Ruta del HTML de salida (por defecto output/evolucion_capital.html)")
    p.add_argument("--start", type=_parse_date_arg, default=None, metavar="AAAA-MM-DD",
                   help="Fecha inicial (por defecto, la primera operación)")
    p.add_argument("--end", type=_parse_date_arg, default=None, metavar="AAAA-MM-DD|today",
                   help="Fecha final (por defecto, la última operación; 'today' = hoy)")
    p.add_argument("--currency", "--account-currency", dest="currency", default="EUR",
                   help="Moneda de tu cuenta XTB (por defecto EUR)")
    p.add_argument("--provider", choices=["yahoo", "stooq", "csv"], default="yahoo",
                   help="Fuente de precios (por defecto yahoo)")
    p.add_argument("--prices-dir", default="prices",
                   help="Carpeta de CSV locales cuando --provider csv")
    p.add_argument("--offline", action="store_true",
                   help="Modo offline: usa CSV locales (equivale a --provider csv) sin red")
    p.add_argument("--symbol-map", default="symbol_map.csv", metavar="CSV",
                   help="CSV opcional con equivalencias ticker XTB -> símbolo proveedor")
    p.add_argument("--cache-dir", default=".prices-cache", help="Carpeta de caché de precios")
    p.add_argument("--no-cache", action="store_true", help="No usar ni escribir caché de precios")
    p.add_argument("--title", default="Evolución de mi capital", help="Título del informe")
    p.add_argument("--json", dest="json_output", action="store_true",
                   help="Además del HTML, escribe un JSON con los datos")
    p.add_argument("-q", "--quiet", action="store_true", help="No imprimir progreso")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def _parse_date_arg(value: str | None) -> date | None:
    if value is None:
        return None
    text = value.strip().lower()
    if text in ("today", "hoy", "ahora", "now"):
        return date.today()
    if text in ("", "-"):
        return None
    parsed = parse_date(value)
    if parsed is None:
        raise argparse.ArgumentTypeError(f"Fecha no válida: {value!r} (usa AAAA-MM-DD)")
    return parsed


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)

    def log(msg: str) -> None:
        if not args.quiet:
            print(msg, file=sys.stderr)

    input_paths = [Path(p) for p in args.input]
    for ip in input_paths:
        if not ip.exists():
            print(f"Error: no se encuentra el archivo {ip}", file=sys.stderr)
            return 2

    # --- Proveedor de precios ----------------------------------------- #
    provider_name = args.provider
    if args.offline:
        provider_name = "csv"

    if provider_name == "csv":
        provider = CsvProvider(args.prices_dir)
    elif provider_name == "stooq":
        provider = StooqProvider()
    else:
        provider = YahooProvider()

    symbol_map_path = Path(args.symbol_map) if args.symbol_map else None
    symbol_map = load_symbol_map(symbol_map_path) if symbol_map_path and symbol_map_path.exists() else {}
    cache_dir = None if args.no_cache else args.cache_dir

    def make_price_service(account_currency: str) -> PriceService:
        return PriceService(
            provider=provider,
            account_currency=account_currency,
            cache_dir=cache_dir,
            symbol_map=symbol_map,
            use_cache=not args.no_cache,
        )

    combined_mode = bool(args.combined_currency) or len(input_paths) > 1

    # --- Calcular ----------------------------------------------------- #
    log("Calculando evolución diaria y descargando precios de cierre ...")
    try:
        if combined_mode:
            from .combined import compute_combined_capital

            combined_currency = (args.combined_currency or args.currency or "EUR").upper()
            for ip in input_paths:
                log(f"  + {ip} ...")
            result = compute_combined_capital(
                [str(p) for p in input_paths],
                price_service_factory=make_price_service,
                combined_currency=combined_currency,
                default_account_currency=args.currency,
                start=args.start,
                end=args.end,
            )
        else:
            # --- Cargar exportación XTB ------------------------------- #
            input_path = input_paths[0]
            log(f"Leyendo {input_path} ...")
            try:
                export = load_xtb(input_path)
            except (RuntimeError, FileNotFoundError) as exc:
                print(f"Error leyendo XTB: {exc}", file=sys.stderr)
                return 1

            log(
                f"  hoja efectivo: {export.cash_sheet!r} ({len(export.cash_operations)} ops) | "
                f"cerradas: {export.closed_sheet!r} ({len(export.closed_positions)}) | "
                f"abiertas: {export.open_sheet!r} ({len(export.open_positions)})"
            )
            if export.warnings:
                for w in export.warnings:
                    log(f"  aviso: {w}")

            result = compute_capital(
                export,
                make_price_service(args.currency),
                account_currency=args.currency,
                start=args.start,
                end=args.end,
            )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # --- Informe ------------------------------------------------------ #
    source_label = ", ".join(str(p) for p in input_paths)
    html_out = render_html(
        result,
        title=args.title,
        source_file=source_label,
    )
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_out, encoding="utf-8")

    if args.json_output:
        json_path = output_path.with_suffix(output_path.suffix + ".json")
        json_path.write_text(json.dumps(result.as_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        log(f"JSON escrito en {json_path}")

    s = result.summary
    log("")
    log(f"OK. Capital inicial {s.capital_inicial:.2f} {s.currency} -> final {s.capital_final:.2f} {s.currency} "
        f"({s.absolute_change:+.2f}, {_pct(s.pct_change)})")
    log(f"Periodo {s.start_date} -> {s.end_date} ({s.n_days} días). Avisos: {len(result.warnings)}.")
    print(str(output_path.resolve()))
    return 0


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:+.2f}%"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
