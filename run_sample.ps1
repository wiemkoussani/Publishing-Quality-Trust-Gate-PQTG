$ErrorActionPreference = "Stop"

if (-not (Test-Path ".\.venv")) {
  python -m venv .venv
}

.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -e .

python -m pqtg.cli --input .\sample_input.json --output .\out\report.json --no-llm --pretty
Write-Host "`nWrote .\out\report.json"

