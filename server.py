#!/usr/bin/env python3
"""Servidor único: sirve la app Angular + API de gestión de ficheros XTB.

Un solo proceso hace las dos cosas:

  1. **Entrega la app Angular** compilada (`web/dist/web`, o `web/public`
     en desarrollo si no hay build) en `/`.
  2. **Backend** para gestionar los ficheros XTB en `xtb/`:

       GET    /api/files                 -> lista ficheros .xlsx XTB
       POST   /api/files/upload          -> sube un .xlsx (multipart `file`; opcional `subdir`)
       DELETE /api/files/<rel>           -> borra un fichero .xlsx
       POST   /api/regenerate            -> re-ejecuta scripts/regenerate.py (XTB -> JSON)
       GET    /api/manifest              -> manifest.json generado
       GET    /data/<name>               -> JSON generado (web/public/data)

Cada **subida** o **borrado** dispara automáticamente la regeneración
(`scripts/regenerate.py`) que crea los JSON para Angular.

Ejecutar:
    cd web && npm install && npm run build     # construir Angular
    python server.py                           # http://localhost:5000

Sin build, se sirve `web/public` y la app podría no funcionar; usa `ng serve`
aparte + `python server.py` con CORS si prefieres, pero lo recomendado es el
build único. Variables: HOST, PORT, XTB_DIR, NO_REGEN_ON_CHANGE=1.
"""

from __future__ import annotations

import os
import csv
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
from werkzeug.utils import secure_filename

ROOT = Path(__file__).resolve().parent
XTB_DIR = Path(os.environ.get("XTB_DIR", ROOT / "xtb")).resolve()
SYMBOL_MAP_FILE = Path(os.environ.get("SYMBOL_MAP_FILE", ROOT / "symbol_map.csv")).resolve()
WEB_DIST = ROOT / "web" / "dist" / "web"
WEB_PUBLIC = ROOT / "web" / "public"
DATA_DIR = WEB_PUBLIC / "data"                 # web/public/data
REGENERATE = ROOT / "scripts" / "regenerate.py"
ALLOWED_EXT = {".xlsx"}

sys.path.insert(0, str(ROOT / "src"))
from xtb_capital.textutils import normalize_text  # noqa: E402

try:
    from xtb_capital.combined import infer_account_currency  # noqa: E402
except Exception:  # noqa: BLE001
    def infer_account_currency(path, default="EUR"):  # type: ignore
        return default

app = Flask(__name__, static_folder=None)
CORS(app)
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024 * 1024  # 100 MB por subida

REGEN_ON_CHANGE = os.environ.get("NO_REGEN_ON_CHANGE", "").lower() not in ("1", "true", "yes")


# --------------------------------------------------------------------------- #
# Utilidades de ficheros
# --------------------------------------------------------------------------- #


def _safe_join(base: Path, name: str) -> Path:
    """Une `base` + `name` impidiendo escapar de `base` (path traversal)."""
    base = base.resolve()
    target = (base / name).resolve()
    if target != base and base not in target.parents:
        raise ValueError("Ruta no permitida")
    return target


def _is_skippable(p: Path) -> bool:
    parts = {x.lower() for x in p.parts}
    return p.name.startswith("~$") or any(x in parts for x in {".git", ".venv", "node_modules", "__pycache__"})


def list_xtb_files() -> list[dict]:
    """Lista los .xlsx XTB en XTB_DIR (recursivo)."""
    files: list[dict] = []
    if not XTB_DIR.exists():
        return files
    for p in sorted(XTB_DIR.rglob("*.xlsx")):
        if _is_skippable(p):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        rel = p.relative_to(XTB_DIR).as_posix()
        files.append({
            "id": rel,
            "name": p.name,
            "rel": rel,
            "subdir": p.parent.relative_to(XTB_DIR).as_posix() if p.parent != XTB_DIR else "",
            "size": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "account_currency": infer_account_currency(p, "EUR"),
        })
    return files


# --------------------------------------------------------------------------- #
# Regeneración (scripts/regenerate.py)
# --------------------------------------------------------------------------- #


def run_regenerate() -> dict:
    """Ejecuta scripts/regenerate.py (XTB -> JSON + HTML)."""
    if not REGENERATE.exists():
        return {"ok": False, "error": f"No se encuentra {REGENERATE}"}
    try:
        proc = subprocess.run(
            [sys.executable, str(REGENERATE), "--end", "today", "--symbol-map", str(SYMBOL_MAP_FILE)],
            cwd=str(ROOT), capture_output=True, text=True, timeout=600,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "regenerate.py excedió el tiempo (600s)"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-4000:],
        "data_dir": str(DATA_DIR),
        "files": [f["id"] for f in list_xtb_files()],
    }


def _maybe_regen() -> dict | None:
    if REGEN_ON_CHANGE:
        return run_regenerate()
    return None


def read_symbol_mappings() -> list[dict[str, str]]:
    """Lee las equivalencias existentes, aceptando las cabeceras históricas."""
    if not SYMBOL_MAP_FILE.exists():
        return []
    with SYMBOL_MAP_FILE.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        columns = {normalize_text(name): name for name in reader.fieldnames or []}
        ticker_col = columns.get("ticker") or columns.get("xtb ticker") or columns.get("simbolo")
        symbol_col = (
            columns.get("symbol") or columns.get("provider symbol") or columns.get("yahoo")
            or columns.get("mapped symbol") or columns.get("mapping")
        )
        currency_col = columns.get("currency") or columns.get("moneda")
        if ticker_col is None:
            raise ValueError("El CSV de equivalencias debe tener una columna ticker.")

        mappings = []
        for row in reader:
            ticker = (row.get(ticker_col) or "").strip()
            if not ticker:
                continue
            symbol = (row.get(symbol_col) or "").strip() if symbol_col else ""
            mapping = {"ticker": ticker, "symbol": symbol or ticker}
            currency = (row.get(currency_col) or "").strip() if currency_col else ""
            if currency:
                mapping["currency"] = currency
            mappings.append(mapping)
        return mappings


def validate_symbol_mappings(value: object) -> list[dict[str, str]]:
    if not isinstance(value, list):
        raise ValueError("Se esperaba una lista de equivalencias.")
    mappings: list[dict[str, str]] = []
    seen: set[str] = set()
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"La equivalencia {index} no es válida.")
        ticker = item.get("ticker")
        symbol = item.get("symbol")
        if not isinstance(ticker, str) or not isinstance(symbol, str):
            raise ValueError(f"La equivalencia {index} necesita ticker XTB y símbolo Yahoo.")
        ticker = ticker.strip()
        symbol = symbol.strip()
        if not ticker or not symbol:
            raise ValueError(f"Completa el ticker XTB y el símbolo Yahoo de la fila {index}.")
        if len(ticker) > 100 or len(symbol) > 100 or any(ord(char) < 32 for char in ticker + symbol):
            raise ValueError(f"El ticker y el símbolo de la fila {index} no pueden exceder 100 caracteres.")
        key = ticker.upper()
        if key in seen:
            raise ValueError(f"El ticker XTB '{ticker}' está repetido.")
        seen.add(key)
        mapping = {"ticker": ticker, "symbol": symbol}
        currency = item.get("currency")
        if currency is not None:
            if not isinstance(currency, str):
                raise ValueError(f"La moneda de la fila {index} no es válida.")
            if currency.strip():
                mapping["currency"] = currency.strip().upper()
        mappings.append(mapping)
    return mappings


def write_symbol_mappings(mappings: list[dict[str, str]]) -> None:
    """Guarda el mapa de forma atómica para evitar dejar un CSV parcial."""
    SYMBOL_MAP_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="", dir=SYMBOL_MAP_FILE.parent,
            prefix=f".{SYMBOL_MAP_FILE.name}.", suffix=".tmp", delete=False,
        ) as file:
            temporary_path = Path(file.name)
            writer = csv.DictWriter(file, fieldnames=["ticker", "symbol", "currency"])
            writer.writeheader()
            for mapping in mappings:
                writer.writerow({
                    "ticker": mapping["ticker"],
                    "symbol": mapping["symbol"],
                    "currency": mapping.get("currency", ""),
                })
        os.replace(temporary_path, SYMBOL_MAP_FILE)
    except OSError:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "xtb_dir": str(XTB_DIR), "data_dir": str(DATA_DIR),
                    "web_dist": WEB_DIST.exists(), "regen_on_change": REGEN_ON_CHANGE})


@app.get("/api/files")
def api_list_files():
    return jsonify({"xtb_dir": str(XTB_DIR), "files": list_xtb_files()})


@app.get("/api/symbol-mappings")
def api_get_symbol_mappings():
    try:
        mappings = read_symbol_mappings()
    except (OSError, csv.Error, ValueError) as exc:
        return jsonify({"ok": False, "error": f"No se pudieron leer las equivalencias: {exc}"}), 500
    return jsonify({"ok": True, "file": str(SYMBOL_MAP_FILE), "mappings": mappings})


@app.put("/api/symbol-mappings")
def api_save_symbol_mappings():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or "mappings" not in payload:
        return jsonify({"ok": False, "error": "El cuerpo debe contener la lista 'mappings'."}), 400
    try:
        mappings = validate_symbol_mappings(payload["mappings"])
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    try:
        write_symbol_mappings(mappings)
    except OSError as exc:
        return jsonify({"ok": False, "error": f"No se pudieron guardar las equivalencias: {exc}"}), 500
    return jsonify({
        "ok": True,
        "file": str(SYMBOL_MAP_FILE),
        "mappings": mappings,
        "regenerated": run_regenerate(),
    })


@app.post("/api/files/upload")
def api_upload():
    """Sube un .xlsx XTB. multipart `file` (o `files`); opcional `subdir`."""
    incoming = []
    if "file" in request.files:
        incoming.append(request.files["file"])
    if "files" in request.files:
        incoming.extend(request.files.getlist("files"))
    if not incoming:
        return jsonify({"ok": False, "error": "No se recibió ningún fichero (campo 'file'/'files')."}), 400

    subdir = (request.form.get("subdir") or "").strip().strip("/\\")
    saved = []
    XTB_DIR.mkdir(parents=True, exist_ok=True)

    for f in incoming:
        if not f or not f.filename:
            continue
        filename = secure_filename(f.filename)
        if Path(filename).suffix.lower() not in ALLOWED_EXT:
            return jsonify({"ok": False, "error": f"Solo se admiten .xlsx: {f.filename}"}), 400
        # Evitar temporales de Excel
        if filename.startswith("~$"):
            continue
        try:
            target_dir = _safe_join(XTB_DIR, subdir) if subdir else XTB_DIR
            target_dir.mkdir(parents=True, exist_ok=True)
            target = _safe_join(target_dir, filename)
            f.save(target)
            saved.append(target.relative_to(XTB_DIR).as_posix())
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        except OSError as exc:
            return jsonify({"ok": False, "error": f"No se pudo guardar: {exc}"}), 500

    if not saved:
        return jsonify({"ok": False, "error": "Ningún fichero .xlsx válido."}), 400

    regen = _maybe_regen()
    return jsonify({"ok": True, "saved": saved, "regenerated": regen, "files": list_xtb_files()})


@app.delete("/api/files/<path:rel>")
def api_delete(rel: str):
    """Borra un .xlsx XTB por ruta relativa dentro de XTB_DIR."""
    try:
        target = _safe_join(XTB_DIR, rel)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    if target.suffix.lower() not in ALLOWED_EXT:
        return jsonify({"ok": False, "error": "Solo se pueden borrar .xlsx."}), 400
    if not target.exists():
        return jsonify({"ok": False, "error": "No existe."}), 404
    try:
        target.unlink()
    except OSError as exc:
        return jsonify({"ok": False, "error": f"No se pudo borrar: {exc}"}), 500
    regen = _maybe_regen()
    return jsonify({"ok": True, "deleted": rel, "regenerated": regen, "files": list_xtb_files()})


@app.post("/api/regenerate")
def api_regenerate():
    """Fuerza la regeneración de los JSON (XTB -> web/public/data)."""
    return jsonify(run_regenerate())


@app.get("/api/manifest")
def api_manifest():
    manifest = DATA_DIR / "manifest.json"
    if not manifest.exists():
        return jsonify({"error": "Sin manifest. Ejecuta /api/regenerate."}), 404
    return send_from_directory(DATA_DIR, "manifest.json")


@app.get("/data/<name>")
def serve_data(name: str):
    """Sirve JSON generado de web/public/data."""
    return send_from_directory(DATA_DIR, name)


# --------------------------------------------------------------------------- #
# Servir la app Angular
# --------------------------------------------------------------------------- #


def angular_root() -> Path:
    """Carpeta con index.html + assets de la app Angular construida."""
    # Angular 17+ genera <outputPath>/browser; versiones antiguas, <outputPath>.
    candidates = [WEB_DIST / "browser", WEB_DIST, WEB_PUBLIC]
    for cand in candidates:
        if (cand / "index.html").exists():
            return cand
    return WEB_DIST


@app.route("/", defaults={"path": ""})
@app.route("/<path:path>")
def serve_angular(path: str):
    """Sirve ficheros estáticos de Angular; fallback a index.html (SPA)."""
    # no interceptar API/data (tienen rutas propias; por si acaso)
    if path.startswith("api/") or path.startswith("data/"):
        return jsonify({"error": "Not found"}), 404
    root = angular_root()
    if path:
        try:
            full = _safe_join(root, path)
        except ValueError:
            full = root / "__never__"
        if full.is_file():
            return send_from_directory(root, path)
    index = root / "index.html"
    if index.exists():
        return send_from_directory(root, "index.html")
    return jsonify({"error": "Angular no está construido. Ejecuta: cd web && npm install && npm run build"}), 503


# --------------------------------------------------------------------------- #


def main() -> None:
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    XTB_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Servidor en http://{host}:{port}")
    print(f"  Angular: {angular_root()}")
    print(f"  XTB dir: {XTB_DIR}")
    print(f"  Data:    {DATA_DIR}")
    app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    main()
