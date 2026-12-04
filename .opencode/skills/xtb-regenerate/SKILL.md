---
name: xtb-regenerate
description: >-
  Regenera los informes HTML de evolución diaria del capital (proyecto
  xtb-capital) cuando el usuario actualiza, vuelve a exportar o añade ficheros
  .xlsx de XTB. Úsalo cuando se mencione actualizar movimientos XTB, volver a
  generar los HTML, regenerar output, nuevos ficheros en xtb/, o saber qué
  hacer tras cambiar los Excel. Conoce la carpeta xtb/, los dos/varias cuentas
  (EUR/USD), la subcuenta CRYPTO, los transfers entre cuentas y el modo
  combinado.
---

# Regenerar informes XTB

Cuando el usuario **actualiza los movimientos `.xlsx`** (vuelve a exportar de
XTB, añade ficheros, mueve carpetas, o pide "volver a crear los ficheros de
salida"), **no reconstruyas nada a mano**: ejecuta el script que escanea
`xtb/`, recalcula la evolución diaria del capital y regenera los HTML en
`output/`.

## Qué hacer (un solo comando)

Desde la raíz del repo `bolsa-example`:

```powershell
python scripts/regenerate.py
# o con el wrapper de Windows:
.\scripts\regenerate.ps1
# sin instalar el paquete, el script ya añade src/ a sys.path
```

Equivalente con el paquete instalado (`pip install -e .`): el script usa los
módulos de `src/xtb_capital`. Requiere internet para precios de Yahoo **salvo
`--offline`**.

## Dónde van los ficheros

- **Entrada**: `xtb/` (recursivo). Se procesan todos los `*.xlsx`; se ignoran
  temporales `~$*`, `output/`, `.prices-cache/`, `.git`, `.venv`.
  No es necesario renombrar. Moneda por cuenta inferida del nombre
  (`EUR_50800779...`, `USD_51247635...`, `CRYPTO_...`); si no, `--currency`.
- **Salida**: `output/`. Por cada cuenta `output/<nombre-del-fichero>.html`.
  Si hay **más de una cuenta**, también `output/capital_TOTAL_<MONEDA>.html`.
  `output/` está en `.gitignore`.
- **JSON para la app Angular**: además emite `web/public/data/<nombre>.json`
  + `manifest.json` (por cuenta + combinado). `web/public/data/` está en
  `.gitignore`. Desactivar con `--no-json`; solo JSON con `--no-html`;
  otra carpeta con `--json-dir`.

## Tus cuentas (este repo)

- `xtb/50800779/EUR_50800779_....xlsx` → cuenta **EUR**
- `xtb/50800779/CRYPTO_56793805_....xlsx` → subcuenta **CRYPTO** (puede estar vacía; no rompe)
- `xtb/51247635/USD_51247635_....xlsx` → cuenta **USD**

Hay `Transfer` de dinero **entre tus propias cuentas**; el informe **por
cuenta** muestra bajones puntuales, pero el **combinado** los cancela.

## Opciones útiles

```powershell
python scripts/regenerate.py --end today            # capital hasta hoy (activos abiertos)
python scripts/regenerate.py --start 2024-01-01     # desde una fecha
python scripts/regenerate.py --combined-currency EUR
python scripts/regenerate.py --no-combined          # solo por cuenta
python scripts/regenerate.py --offline --prices-dir prices   # sin red, CSV locales
python scripts/regenerate.py --no-cache             # forzar recarga de precios
python scripts/regenerate.py --symbol-map symbol_map.csv
python scripts/regenerate.py --xtb-dir xtb --output-dir output
```

## Modo vigilancia (cuando cambie el fichero, regenerar solo)

```powershell
python scripts/regenerate.py --watch --interval 5
```

Regenera una vez y luego vigila `xtb/`; al **cambiar/aparecer/quitar** un
`.xlsx`, vuelve a generar todo. `Ctrl+C` para salir. (No usa servicios
externos; sondea mtime/tamaño.)

## Servidor único con gestión de ficheros (Angular + backend)

```powershell
cd web; npm install; npm run build; cd ..
python server.py            # http://127.0.0.1:5000
```
Flask sirve la app Angular + API. En la página, **«Mantenimiento de ficheros
XTB»**: subir `.xlsx`, eliminar, regenerar. **Cada cambio dispara
`scripts/regenerate.py`.** API `GET/POST /api/files`, `POST /api/files/upload`,
`DELETE /api/files/<rel>`, `POST /api/regenerate`. Si el usuario pide "subir/
borrar XTB desde la web" o "servidor para servir Angular + gestionar ficheros",
usa `server.py`. 

## Regenerar solo una cuenta a mano (sin el script)

Si se prefiere el CLI directo (ver `src/xtb_capital/cli.py`):

```powershell
xtb-capital xtb\50800779\EUR_50800779_2006-01-01_2026-12-04.xlsx -o output\EUR.html --currency EUR --end today
```

## Notas

- El proyecto ya ignora `/xtb/`, `*.xlsx`, `output/`, `.prices-cache/` en git:
  **tus datos reales no se versionan**. No hagas `git add` de los `.xlsx`.
- `symbol_map.csv` (opcional) fuerza equivalencias ticker XTB → símbolo Yahoo.
- No hace falta instalar `watchdog`; `--watch` usa sondeo estándar.
- Ver `README.md` y `docs` del proyecto. El informe es HTML autocontenido.
