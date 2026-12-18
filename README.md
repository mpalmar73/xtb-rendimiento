# xtb-capital

Genera un **informe HTML** con la **evolución día a día de tu capital** a
partir de un **Excel exportado de XTB**.

Para cada día calcula:

```
capital(d) = efectivo_al_cierre(d) + valor_de_posiciones_al_cierre(d)
```

- **Efectivo**: suma acumulada de todos tus movimientos (aportaciones,
  retiradas, compras, ventas, comisiones, dividendos, intereses, impuestos…).
- **Posiciones**: cantidad de cada activo reconstruida día a día y valorada a
  **precio de cierre** del día. Si no hay cierre (fin de semana/festivo/sin
  dato), se usa el último cierre conocido.
- **Divisas**: si un activo cotiza en otra moneda que tu cuenta, se convierte
  con el tipo de cambio de cierre del día.

El informe sale en **HTML autocontenido** (sin internet para verlo): gráfico,
resumen, movimientos, posiciones abiertas, tabla día a día, equivalencia de
símbolos y avisos. Opcionalmente también JSON.

---

## Requisitos

- Python 3.10+
- Dependencias: `pandas`, `openpyxl`, `requests`
- **Internet** para descargar precios de cierre (Yahoo Finance, sin clave),
  salvo que uses el modo offline con CSV propios.

## Instalación

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .          # instala deps + comando `xtb-capital`
# o sin instalar el paquete:
python -m pip install -r requirements.txt
```

> En Windows, si `python` no funciona prueba `py -3` o la ruta completa a
> `python.exe`. El alias `python.exe` de la Microsoft Store no sirve.

## Uso rápido

1. **Exporta de XTB** a Excel:
   En XTB (xStation web), *Cuenta → Histórico / Informes → Exportar a Excel*
   (o *Export* en *Operaciones de efectivo / Posiciones*). Guarda el `.xlsx`.
   Funciona en inglés y en español; no hace falta limpiar nada.
2. **Déjalo en `data/`** (o en cualquier ruta). La carpeta `data/` está en
   `.gitignore`, así tus datos no se suben a git.
3. **Ejecuta**:

   ```powershell
   xtb-capital data\mi_exportacion_xtb.xlsx -o output\evolucion.html
   # o, sin instalar el paquete:
   python -m xtb_capital data\mi_exportacion_xtb.xlsx -o output\evolucion.html
   ```

4. **Abre** `output\evolucion.html` en el navegador.

### Opciones

```
xtb-capital EXPORT.xlsx [-o salida.html]
    --start AAAA-MM-DD          Fecha inicial (def.: primera operación)
    --end   AAAA-MM-DD|today    Fecha final   (def.: última operación; 'today' = hoy)
    --currency EUR              Moneda de tu cuenta XTB (def.: EUR)
    --provider yahoo|stooq|csv  Fuente de precios (def.: yahoo)
    --offline                   Modo offline: usa CSV locales, sin red
    --prices-dir prices         Carpeta de CSV cuando --provider csv/--offline
    --symbol-map symbol_map.csv Equivalencias ticker XTB -> símbolo proveedor
    --cache-dir .prices-cache   Caché de precios descargados
    --no-cache                  No usar ni escribir caché
    --title "Mi capital"        Título del informe
    --json                      Además del HTML, escribe un .json con los datos
    -q, --quiet                 Silencioso
```

Ejemplo con posición abierta valorada hasta hoy:

```powershell
xtb-capital data\xtb.xlsx -o output\evolucion.html --end today
```

---

## Formato de la exportación XTB

El parser es **tolerante** (inglés/español, acentos, mayúsculas, varios
nombres de hoja/columna). Estructura típica:

- **Operaciones de efectivo / Cash Operations**
  `Tipo/Type` · `Ticker` · `Fecha/Time` · `Importe/Amount` · `Comentario/Comment` · `ID`
  Tipos reconocidos (EN/ES): Deposit/Depósito, Withdrawal/Retirada,
  Stock purchase/Compra, Stock sell/Venta, Commission/Comisión, Dividend/Dividendo,
  Interest/Interés, Fee/Tasa, Tax/Impuesto, Swap, Rollover…
  **El efectivo se calcula sumando el `Importe` de TODAS las filas**; no es
  necesario clasificar el tipo.
- **Posiciones cerradas / Closed Positions**: `Símbolo`, `Tipo` (BUY/SELL…),
  `Volumen`, `Hora apertura`, `Precio apertura`, `Hora cierre`, `Precio cierre`.
- **Posiciones abiertas / Open Positions**: `Símbolo`, `Tipo`, `Volumen`,
  `Hora apertura`, `Precio apertura`.

La **reconstrucción de posiciones** usa *Posiciones cerradas + abiertas*.
Si esas hojas no existen, se intenta deducir de las operaciones de
compra/venta de efectivo (volumen explícito o deducido del comentario).

Si solo exportas **una hoja**, el proveedor de precios sigue funcionando;
lo único que se pierde es precisión en la valoración de posiciones.

---

## Precios de cierre

Por defecto, **Yahoo Finance** (API pública, sin clave), con caché en disco
(`.prices-cache/`, ignorado por git).

### Resolución de símbolo

XTB usa tickers propios; probamos el ticker tal cual y varios sufijos de
bolsa (`.MC`, `.DE`, `.AS`, `.PA`, `.L`, `.MI`, `.SW`, `.ST`…). Si un activo
no se encuentra, crea `symbol_map.csv`:

```csv
ticker,symbol,currency
SAN,SAN.MC,EUR
AAPL,AAPL,USD
VOW3,VOW3.DE,EUR
```

### Divisas

Si la moneda del activo difiere de la de tu cuenta, se convierte con el tipo
de cambio diario (Yahoo `EURUSD=X`, etc.). Indica tu moneda con `--currency`.

### Modo offline

```powershell
xtb-capital data\xtb.xlsx --offline --prices-dir prices
```

Con `--provider csv`, coloca un CSV por símbolo `SYMBOL.csv` (o un único
`prices.csv` con columna `symbol`) en `prices/`, con columnas `date,close`
(alias aceptados) y opcional `currency`. Para FX offline, añade
`EURUSD=X.csv`, etc.

---

## Ejemplo sintético (sin datos reales)

```powershell
python examples/make_sample.py
xtb-capital examples/xtb_sample.xlsx -o output/ejemplo.html `
    --offline --prices-dir examples/prices
```

O con internet (descarga SAN.MC real de Yahoo; el `symbol_map.csv` evita
confundir la acción española con la ADR estadounidense `SAN`):

```powershell
python examples/make_sample.py
xtb-capital examples/xtb_sample.xlsx -o output/ejemplo.html `
    --symbol-map examples/symbol_map.csv
```

---

## Estructura del proyecto

```
src/xtb_capital/
  xtb.py       # Lectura tolerante del Excel XTB + reconstrucción de posiciones
  prices.py    # Proveedores de precios (Yahoo/Stooq/CSV), símbolos, FX, caché
  capital.py   # Cálculo día a día del capital
  report.py    # Informe HTML autocontenido
  cli.py       # Interfaz de línea de comandos
examples/      # Generador de ejemplo sintético + precios de muestra
tests/         # Tests (pytest), con proveedor de precios falso, sin red
```

## Aplicación Angular interactiva (`web/`)

Además del HTML autocontenido, hay una **app Angular** que carga **JSON** y da
"vida" a los datos. El pipeline es: **Python genera JSON; Angular lo carga**.

```powershell
python scripts/regenerate.py            # 1) xtb/*.xlsx -> web/public/data/*.json (+manifest) [+ HTML]
cd web
npm install                             # 2) (una vez)
npm start                               # 3) http://localhost:4200
# producción: npm run build             # web/dist/web
```

**Qué hace la app:**
- **Filtrar por fechas** (desde/hasta) con `<input type="date">`; rangos
  rápidos (30d/90d/1año/YTD/todo); selector de cuenta + **TOTAL combinado**.
- **Recalcula beneficios/pérdidas en ese rango**: capital inicial/final,
  cambio, rentabilidad, **resultado sin aportaciones** (¿beneficio/perdida?),
  aportaciones/retiradas/traspasos, comisiones, otros gastos, dividendos,
  intereses, impuestos, mín/máx, **máx. caída**, posiciones abiertas.
- **Gráfico SVG reactivo** (componente `app-capital-chart`) que se actualiza
  al filtrar; tabla día a día; equivalencia de símbolos; avisos.
- **Convención fin de día** idéntica al backend Python; `net_inflow` por día
  para que el P&L del rango cuadre (`d1 < x <= d2`).
- Para los **CFDs**, el capital suma el efectivo y el P/L no realizado; el
  nominal y el margen quedan separados y no se contabilizan como capital.
  El corte actual usa el P/L neto del informe XTB; los días anteriores se
  estiman con precios diarios y el informe advierte que no incluyen el swap
  histórico exacto.

**JSON emitido** (`web/public/data/`): por cuenta `<nombre>.json`,
`capital_TOTAL_<MONEDA>.json`, `manifest.json`. Cada `day` incluye
`cash/holdings_value/total/day_change/day_change_pct`, `deposits/withdrawals/
transfers/net_inflow`, `commissions/fees/dividends/interest/taxes`, `positions`
(incluye categoría, P/L CFD, exposición nominal y margen). También incluye
`day`, `cashMovement` (movimientos originales y normalizados), `opens` (filas
Excel activas con precio abierto/cierre, unidades, tipo y operación) y
`totalValue` (patrimonio calculado).
Flags: `--no-json`, `--no-html`, `--json-dir`. `web/public/data/` en `.gitignore`.

**Regenerar al actualizar XTB**: vuelve a `python scripts/regenerate.py`
(o `--watch`); Angular recarga el JSON (recarga la página / `ng serve`
refresca assets). Ver también skill `@xtb-regenerate`.
En el servidor web, **Regenerar datos** procesa hasta hoy y, después de cargar
el historial/cache, consulta a Yahoo la vela diaria más reciente de cada ticker
que siga abierto hoy (y el FX necesario); si la sesión sigue abierta, Yahoo
devuelve el valor actual de esa vela. Los días sin sesión usan el último cierre
real disponible.

### Servidor único (Angular + backend + gestión de ficheros)

`server.py` (Flask) **sirve la app Angular** y añade **API de gestión de los
ficheros XTB**, y **regenera los JSON automáticamente** al cambiar algo.

```powershell
python -m pip install flask flask-cors
cd web && npm install && npm run build      # construir Angular (web/dist/web)
cd ..
python server.py                            # http://127.0.0.1:5000
```

En la propia página, sección **«Mantenimiento de ficheros XTB»**:
- **📤 Subir fichero XTB (.xlsx)** (`POST /api/files/upload`, multipart;
  opcional `subdir`, p.ej. número de cuenta); solo `.xlsx`; evita `~$`. 
- **🗑 Eliminar** un fichero (`DELETE /api/files/<rel>`, anti path-traversal). 
- **🔄 Regenerar datos** (`POST /api/regenerate`). 
- Lista (`GET /api/files`).

La sección plegable **«Equivalencias de tickers XTB → Yahoo Finance»** permite
añadir y guardar manualmente símbolos. Al guardar, la aplicación actualiza el
CSV persistente y regenera los datos con esas equivalencias.

**Cada subida/borrado ejecuta `scripts/regenerate.py`** (`subprocess`, cwd=raíz;
XTB→`web/public/data/*.json` + HTML). Desactivar con `NO_REGEN_ON_CHANGE=1`.
La app sirve `/data/<json>`. La app Angular se sirve en `/`. 

API:
```
GET    /api/health
GET    /api/files
GET    /api/symbol-mappings
PUT    /api/symbol-mappings     # JSON: {"mappings":[{"ticker":"SAN","symbol":"SAN.MC"}]}
POST   /api/files/upload        # form-data file[,subdir]
DELETE /api/files/<rel>
POST   /api/regenerate
GET    /api/manifest
GET    /data/<name>
GET    /<path...>               # Angular (fallback index.html)
```
Config por entorno: `HOST`, `PORT`, `XTB_DIR`, `SYMBOL_MAP_FILE`,
`NO_REGEN_ON_CHANGE`.

### Docker / Portainer

El `Dockerfile` compila Angular y crea una imagen que ejecuta `server.py`.
`compose.yaml` está preparado para desplegarse como Stack en Portainer y
mantiene los Excel, los JSON generados, la caché y las equivalencias de símbolos
en volúmenes persistentes (`xtb-symbol-map`, montado en `/app/config`).

- En Portainer: **Stacks → Add stack → Repository**, selecciona este
  repositorio y usa `compose.yaml` como archivo de Compose.
- Despliega el Stack y abre `http://<IP-del-servidor>:5000`.
- Sube los Excel desde **Mantenimiento de ficheros XTB** y regenera los datos.
- Para cambiar el puerto publicado, configura la variable `HOST_PORT` del
  Stack (el puerto interno del contenedor sigue siendo 5000).

También se puede iniciar desde una máquina con Docker Compose:

```sh
docker compose up -d --build
```

La aplicación no incluye autenticación; mantenla en una red privada y no
expongas directamente el puerto 5000 a Internet.

## Regenerar informes al actualizar los .xlsx

Cuando vuelvas a exportar de XTB (o añadas/quites ficheros `.xlsx` en
`xtb/`), no hace falta repetir comandos: un script escanea `xtb/`, recalcula
y regenera los HTML en `output/` (por cuenta + combinado). Tus datos no se
versionan.

```powershell
python scripts/regenerate.py                 # una vez
.\scripts\regenerate.ps1                     # wrapper Windows
python scripts/regenerate.py --end today     # hasta hoy
python scripts/regenerate.py --watch         # vigilar la carpeta y regenerar al cambiar
```

Opciones: `--xtb-dir`, `--output-dir`, `--combined-currency EUR`,
`--no-combined`, `--offline --prices-dir`, `--no-cache`, `--symbol-map`,
`--start/--end`, `--watch --interval`. Ver `python scripts/regenerate.py -h`.

**Skill de OpenCode**: `.opencode/skills/xtb-regenerate/SKILL.md`. El agente
lo carga automáticamente (`@xtb-regenerate`) y sabe exactamente qué hacer
cuando cambian los ficheros XTB: ejecutar `python scripts/regenerate.py`.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

---

## Notas y limitaciones

- **Convención fin de día**: una operación del día *d* cuenta ya en *d*; la
  posición se valora al cierre de *d*. Consistente entre efectivo y activos.
- **Varias cuentas**: por defecto el informe es **por cuenta**. Si tienes
  varias (p.ej. EUR + USD) y haces `Transfer` entre ellas, en una sola
  cuenta verás bajones puntuales. **Modo combinado** suma todas en una
  moneda y cancela los traspasos internos:
  ```powershell
  xtb-capital cuenta_EUR.xlsx cuenta_USD.xlsx -o output\total.html --combined-currency EUR
  ```
  La moneda de cada cuenta se infiere del nombre (`EUR_...`, `USD_...`) o
  `--currency`; se convierte día a día a la moneda combinada con FX.
- **XTB**: lee `Instrument` (nombre) + `Ticker` (símbolo, p.ej. `SAN1.ES`,
  `AIR.FR`, `ASML.NL`), 4 filas de título, fila `Total`, `Transfer`,
  `Tax IFTT`, `Withholding tax`, `Free funds interest[ tax]`… Resuelve a
  símbolos Yahoo (`.ES`→`.MC`, `SAN1.ES`→`SAN.MC`, `ASML.NL`→`ASML.AS`, …).
  Comisión dentro de `Amount` y en `Commission`.
- **Splits**: se usa precio `close` (no `adjclose`, que también ajusta
  dividendos que ya contamos como efectivo). Los splits no se ajustan
  automáticamente; si un activo tuvo splits, revisa esa serie.
- Los valores pueden diferir ligeramente de XTB (divisas, redondeo, husos).
- No es asesoramiento financiero.

## Git

El repo está preparado: `.gitignore` excluye entornos, cachés, **tus
exportaciones `.xlsx`**, datos (`data/`, `output/`, `prices/`) y
`.prices-cache/`. Solo se versionan código, docs y el ejemplo sintético.
Tus datos reales no se suben. Licencia MIT.
