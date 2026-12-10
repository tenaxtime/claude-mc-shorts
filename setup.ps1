# mc-shorts installer wrapper (Windows PowerShell). Passes every option to install.py.
#
#   .\setup.ps1                                    interactive menu
#   .\setup.ps1 --folder                           copy into .\mc-shorts of the folder you run it from
#   .\setup.ps1 --dir C:\videos                    copy into C:\videos\mc-shorts
#   .\setup.ps1 --global --targets claude,gemini   install into those AI agents
#   .\setup.ps1 --global --all --cleanup           ...then delete this downloaded folder
#   .\setup.ps1 --help                             every option
#
# It never changes the working directory (folder installs go into the folder you run it from)
# and does nothing after install.py returns except exit, so it still works when install.py has
# deleted this folder. Windows can't delete a folder your terminal is in: run it from elsewhere,
# e.g.  & "$HOME\Downloads\ai-mc-shorts\setup.ps1" --global --cleanup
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
