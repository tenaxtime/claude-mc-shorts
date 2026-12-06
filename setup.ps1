$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$installer = Join-Path $scriptDir "install.py"

if (Get-Command python -ErrorAction SilentlyContinue) {
    & python $installer @args
    exit $LASTEXITCODE
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $installer @args
    exit $LASTEXITCODE
} elseif (Get-Command python3 -ErrorAction SilentlyContinue) {
    & python3 $installer @args
    exit $LASTEXITCODE
} else {
    Write-Error "Python 3.9+ is required. Install it from https://www.python.org/downloads/ or run: winget install Python.Python.3.12"
    exit 1
}
