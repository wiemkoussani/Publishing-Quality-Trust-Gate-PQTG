## Publishing Quality & Trust Gate (PQTG)

Automated quality/trust checks for high-volume, media-heavy story publishing.

### What it does
- Ingests continuously-updating story JSON (like the take-home example)
- Runs **deterministic checks** (schema, metadata consistency, URL hygiene, duplication signals)
- Optionally calls **Groq** for rubric-based scoring and recommended actions (structured JSON)
- Produces a **repeatable report** you can store, dashboard, and route (approve / autofix / review / block)

### Quickstart (Windows PowerShell)

1) Create a venv and install the package:

```bash
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

2) (Optional) enable Groq scoring (model configurable in `config.example.json`):

```bash
$env:GROQ_API_KEY="YOUR_KEY"
```

3) Run on the included sample input (writes `.\out\report.json`):

```bash
pqtg --input .\sample_input.json --config .\config.example.json --output .\out\report.json --pretty
```

4) Or run without Groq (rules-only):

```bash
pqtg --input .\sample_input.json --output .\out\report.json --no-llm --pretty
```

### Outputs
- `report.json`: machine-readable decisions and evidence
- Console summary: counts by decision + top issues

### Configuration
Use `config.example.json` as a starting point.

```bash
python -m pqtg.cli --input data.json --config .\config.example.json --output .\out\report.json
```

### Notes on “at scale”
This repo ships a CLI for the take-home. In production you’d run the same pipeline in workers
behind a queue (Kafka/SQS/PubSub), keyed by content hash for idempotent reprocessing.

