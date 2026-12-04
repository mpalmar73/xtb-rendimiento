#!/usr/bin/env python3
"""Regenera los informes HTML de evolución de capital desde tus Excel XTB.

Escanea ``xtb/`` (recursivo) buscando ``*.xlsx`` exportados por XTB y, para
cada cuenta, genera ``output/<nombre>.html``; además, si hay **varias
cuentas**, genera el informe **combinado** ``output/capital_TOTAL_<MONEDA>.html``
(suma todo en una moneda, cancela traspasos internos). 

Cuando **actualizas** los movimientos ``.xlsx`` (vuelves a exportar de XTB),
vuelve a ejecutarlo. Con ``--watch`` vigila la carpeta y regenera al cambiar.

Ejemplos:
    python scripts/regenerate.py
    python scripts/regenerate.py --xtb-dir xtb --output-dir output
    python scripts/regenerate.py --combined-currency EUR --end today
    python scripts/regenerate.py --watch --interval 5
    python scripts/regenerate.py --offline --prices-dir prices

Uso rápido sin instalar el paquete: este script añade ``src/`` a sys.path.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from datetime import datetime
from pathlib import Path

# Silenciar el aviso cosmético de openpyxl sobre estilos en Excel XTB
warnings.filterwarnings("ignore", message=".*no default style.*")

# Permitir ejecutar sin `pip install -e .`
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from xtb_capital.capital import compute_capital  # noqa: E402
from xtb_capital.combined import compute_combined_capital, infer_account_currency  # noqa: E402
from xtb_capital.prices import (  # noqa: E402
    CsvProvider,
    PriceService,
    StooqProvider,
    YahooProvider,
    load_symbol_map,
)
from xtb_capital.report import render_html  # noqa: E402
from xtb_capital.textutils import parse_date  # noqa: E402
from xtb_capital.xtb import load_xtb  # noqa: E402

# Carpetas que nunca son datos XTB
_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "output", ".prices-cache", "node_modules", ".opencode", ".pytest_cache"}


def find_xtb_files(xtb_dir: Path) -> list[Path]:
    """Encuentra Excel XTB reales, excluyendo temporales de Excel (~$...)."""
    if not xtb_dir.exists():
        return []
    files: list[Path] = []
    for p in sorted(xtb_dir.rglob("*.xlsx")):
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        if p.name.startswith("~$"):  # fichero temporal abierto en Excel
            continue
        files.append(p)
    return files


def _end_value(value: str | None):
    if value is None:
        return None
    text = value.strip().lower()
    if text in ("today", "hoy", "now", "ahora"):
        from datetime import date

        return date.today()
    if text in ("", "-"):
        return None
    return parse_date(value)


def build_provider(name: str, prices_dir: Path):
    if name == "csv":
        return CsvProvider(prices_dir)
    if name == "stooq":
        return StooqProvider()
    return YahooProvider()


def regenerate(
    xtb_dir: Path,
    output_dir: Path,
    *,
    combined_currency: str = "EUR",
    default_account_currency: str = "EUR",
    provider_name: str = "yahoo",
    prices_dir: Path | None = None,
    symbol_map: Path | None = None,
    cache_dir: Path | None = None,
    use_cache: bool = True,
    start=None,
    end=None,
    title_prefix: str = "Evolución de mi capital",
    make_combined: bool = True,
    quiet: bool = False,
    emit_json: bool = True,
    json_dir: Path | None = None,
    make_html: bool = True,
) -> list[Path]:
    """Regenera todos los HTML. Devuelve las rutas escritas."""
    def log(msg: str) -> None:
        if not quiet:
            print(msg, file=sys.stderr)

    files = find_xtb_files(xtb_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    if not files:
        log(f"No se encontraron .xlsx XTB en {xtb_dir}.")
        return written

    provider = build_provider(provider_name, prices_dir or (ROOT / "prices"))
    smap = load_symbol_map(symbol_map) if symbol_map and symbol_map.exists() else {}

    def make_ps(account_currency: str) -> PriceService:
        return PriceService(
            provider=provider,
            account_currency=account_currency,
            cache_dir=cache_dir,
            symbol_map=smap,
            use_cache=use_cache,
        )

    json_dir = json_dir or (ROOT / "web" / "public" / "data")
    manifest: dict = {"generated": datetime.now().isoformat(timespec="seconds"),
                      "combined_currency": (combined_currency or "EUR").upper(),
                      "accounts": [], "combined": None}
    if emit_json:
        json_dir.mkdir(parents=True, exist_ok=True)

    log(f"Encontrados {len(files)} fichero(s) XTB en {xtb_dir}")

    # ---- Informe por cuenta ---- #
    for xlsx in files:
        account_ccy = infer_account_currency(xlsx, default_account_currency)
        try:
            export = load_xtb(xlsx)
            result = compute_capital(
                export, make_ps(account_ccy), account_currency=account_ccy,
                start=start, end=end,
            )
        except Exception as exc:  # noqa: BLE001 - no abortar todo el lote
            log(f"  ! {xlsx.name}: no se pudo procesar ({exc}); se omite.")
            continue
        if make_html:
            out = output_dir / f"{xlsx.stem}.html"
            out.write_text(render_html(result, title=f"{title_prefix} — {xlsx.stem}", source_file=str(xlsx)),
                           encoding="utf-8")
            written.append(out)
            log(f"  + {xlsx.name} [{account_ccy}] -> {out}")
        if emit_json:
            jname = f"{xlsx.stem}.json"
            jpath = json_dir / jname
            payload = _result_json(result, kind="account", title=xlsx.stem, source=str(xlsx))
            jpath.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            written.append(jpath)
            manifest["accounts"].append({
                "id": xlsx.stem, "name": xlsx.stem, "file": xlsx.name,
                "account_currency": account_ccy, "json": jname,
                "n_days": result.summary.n_days,
                "capital_final": result.summary.capital_final,
            })
            log(f"    json -> {jpath}")

    # ---- Informe combinado multi-cuenta ---- #
    if make_combined and len(files) > 1:
        combined_ccy = (combined_currency or "EUR").upper()
        try:
            combined = compute_combined_capital(
                [str(p) for p in files],
                price_service_factory=make_ps,
                combined_currency=combined_ccy,
                default_account_currency=default_account_currency,
                start=start,
                end=end,
            )
            if make_html:
                out = output_dir / f"capital_TOTAL_{combined_ccy}.html"
                out.write_text(render_html(combined, title=f"{title_prefix} — TOTAL ({combined_ccy})",
                                           source_file=", ".join(p.name for p in files)), encoding="utf-8")
                written.append(out)
                log(f"  + combinado ({len(files)} cuentas) [{combined_ccy}] -> {out}")
            if emit_json:
                jname = f"capital_TOTAL_{combined_ccy}.json"
                jpath = json_dir / jname
                payload = _result_json(combined, kind="combined", title=f"TOTAL {combined_ccy}",
                                       source=", ".join(p.name for p in files))
                jpath.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
                written.append(jpath)
                manifest["combined"] = {"id": f"capital_TOTAL_{combined_ccy}", "account_currency": combined_ccy,
                                        "json": jname, "n_accounts": len(files),
                                        "n_days": combined.summary.n_days, "capital_final": combined.summary.capital_final}
                log(f"    json -> {jpath}")
        except Exception as exc:  # noqa: BLE001
            log(f"  ! no se pudo generar el informe combinado ({exc}).")

    if emit_json:
        (json_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    return written


def _result_json(result, *, kind: str, title: str, source: str) -> dict:
    """Serializa un CapitalResult a JSON estable para consumir desde la web."""
    data = result.as_dict()
    return {
        "kind": kind,
        "title": title,
        "source": source,
        "generated": datetime.now().isoformat(timespec="seconds"),
        **data,
    }


def snapshot(files: list[Path]) -> dict[str, tuple[float, int]]:
    snap: dict[str, tuple[float, int]] = {}
    for p in files:
        try:
            st = p.stat()
            snap[str(p)] = (st.st_mtime, st.st_size)
        except OSError:
            snap[str(p)] = (0.0, 0)
    return snap


def watch(xtb_dir: Path, output_dir: Path, interval: float, **kwargs) -> None:
    """Vigila ``xtb_dir`` y regenera al cambiar/aparecer/quitar ficheros."""
    print(f"Vigilando {xtb_dir} cada {interval}s (Ctrl+C para salir)...", file=sys.stderr)
    print("Esperando cambios...", file=sys.stderr)
    last = snapshot(find_xtb_files(xtb_dir))
    # Generación inicial
    regenerate(xtb_dir, output_dir, **kwargs)
    try:
        while True:
            time.sleep(interval)
            current = snapshot(find_xtb_files(xtb_dir))
            if current != last:
                print("\nDetectado cambio en los ficheros XTB; regenerando...", file=sys.stderr)
                # Pequeño margen por si Excel aún está escribiendo
                time.sleep(1.0)
                regenerate(xtb_dir, output_dir, **kwargs)
                last = snapshot(find_xtb_files(xtb_dir))
            else:
                last = current
    except KeyboardInterrupt:
        print("\nDetenido.", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Regenera informes HTML de evolución de capital desde Excel XTB.")
    p.add_argument("--xtb-dir", default="xtb", help="Carpeta con los .xlsx XTB (recursivo). Def: xtb")
    p.add_argument("--output-dir", default="output", help="Carpeta de salida HTML. Def: output")
    p.add_argument("--combined-currency", default="EUR", help="Moneda del informe combinado. Def: EUR")
    p.add_argument("--currency", default="EUR", help="Moneda por defecto si no se infiere. Def: EUR")
    p.add_argument("--end", default=None, help="Fecha final (AAAA-MM-DD o 'today'). Def: última operación")
    p.add_argument("--start", default=None, help="Fecha inicial (AAAA-MM-DD). Def: primera operación")
    p.add_argument("--provider", choices=["yahoo", "stooq", "csv"], default="yahoo", help="Fuente de precios")
    p.add_argument("--offline", action="store_true", help="Usa CSV locales (--provider csv) sin red")
    p.add_argument("--prices-dir", default="prices", help="Carpeta de precios CSV para offline")
    p.add_argument("--symbol-map", default="symbol_map.csv", help="CSV de equivalencia de símbolos")
    p.add_argument("--cache-dir", default=".prices-cache", help="Caché de precios")
    p.add_argument("--no-cache", action="store_true", help="No usar caché de precios")
    p.add_argument("--no-combined", action="store_true", help="No generar informe combinado")
    p.add_argument("--no-json", action="store_true", help="No emitir JSON (solo HTML)")
    p.add_argument("--no-html", action="store_true", help="No emitir HTML (solo JSON)")
    p.add_argument("--json-dir", default=None, help="Carpeta de salida JSON. Def: web/public/data")
    p.add_argument("--title", default="Evolución de mi capital", help="Título")
    p.add_argument("--watch", action="store_true", help="Vigilar la carpeta y regenerar al cambiar")
    p.add_argument("--interval", type=float, default=5.0, help="Segundos entre comprobaciones en --watch. Def: 5")
    p.add_argument("-q", "--quiet", action="store_true", help="Silencioso")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    xtb_dir = (ROOT / args.xtb_dir) if not Path(args.xtb_dir).is_absolute() else Path(args.xtb_dir)
    output_dir = (ROOT / args.output_dir) if not Path(args.output_dir).is_absolute() else Path(args.output_dir)
    prices_dir = (ROOT / args.prices_dir) if not Path(args.prices_dir).is_absolute() else Path(args.prices_dir)
    symbol_map = (ROOT / args.symbol_map) if not Path(args.symbol_map).is_absolute() else Path(args.symbol_map)
    cache_dir = (ROOT / args.cache_dir) if not Path(args.cache_dir).is_absolute() else Path(args.cache_dir)

    provider_name = "csv" if args.offline else args.provider

    kwargs = dict(
        combined_currency=args.combined_currency,
        default_account_currency=args.currency,
        provider_name=provider_name,
        prices_dir=prices_dir,
        symbol_map=symbol_map,
        cache_dir=None if args.no_cache else cache_dir,
        use_cache=not args.no_cache,
        start=parse_date(args.start) if args.start else None,
        end=_end_value(args.end),
        title_prefix=args.title,
        make_combined=not args.no_combined,
        quiet=args.quiet,
        emit_json=not args.no_json,
        make_html=not args.no_html,
        json_dir=((ROOT / args.json_dir) if args.json_dir and not Path(args.json_dir).is_absolute() else (Path(args.json_dir) if args.json_dir else None)),
    )

    if args.watch:
        watch(xtb_dir, output_dir, args.interval, **kwargs)
        return 0

    written = regenerate(xtb_dir, output_dir, **kwargs)
    print(f"\n{len(written)} informe(s) escrito(s) en {output_dir}", file=sys.stderr)
    for w in written:
        print(str(w))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
