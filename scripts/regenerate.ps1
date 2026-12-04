<#
.SYNOPSIS
  Regenera los informes HTML de evolución de capital desde los Excel XTB.

.DESCRIPTION
  Wrapper de scripts/regenerate.py. Pasa todos los argumentos tal cual.
  Usa `py -3` (lanzador de Python en Windows) o `python` como respaldo.

.EXAMPLE
  ./scripts/regenerate.ps1
  ./scripts/regenerate.ps1 -CombinedCurrency EUR   # no; usa --combined-currency EUR
  ./scripts/regenerate.ps1 --watch --interval 5
  ./scripts/regenerate.ps1 --end today
#>
[CmdletBinding()]
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$RemainingArgs
)

$script = Join-Path $PSScriptRoot "regenerate.py"

$py = Get-Command py -ErrorAction SilentlyContinue
if ($py) {
    & py -3 $script @RemainingArgs
} else {
    $python = Get-Command python -ErrorAction SilentlyContinue
    if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
    if (-not $python) { Write-Error "No se encuentra Python. Instala Python 3.10+."; exit 1 }
    & $python.Source $script @RemainingArgs
}
