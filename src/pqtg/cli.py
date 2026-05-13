from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .pipeline import build_report, load_config


def main() -> int:
    ap = argparse.ArgumentParser(description="Publishing Quality & Trust Gate (PQTG)")
    ap.add_argument("--input", required=True, help="Path to input JSON payload")
    ap.add_argument("--output", required=True, help="Path to write report.json")
    ap.add_argument("--config", default=None, help="Optional config JSON path")
    ap.add_argument("--no-llm", action="store_true", help="Disable Groq LLM scoring")
    ap.add_argument("--pretty", action="store_true", help="Pretty-print JSON output")
    args = ap.parse_args()

    in_path = Path(args.input)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload = json.loads(in_path.read_text(encoding="utf-8"))
    config = load_config(args.config)

    use_llm = not args.no_llm
    if use_llm and not os.environ.get("GROQ_API_KEY"):
        # Still run; pipeline will fall back to rules-only and record an llm.error finding.
        pass

    report = build_report(payload, config=config, use_llm=use_llm)
    data = report.model_dump()

    out_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2 if args.pretty else None),
        encoding="utf-8",
    )

    _print_summary(data)
    return 0


def _print_summary(report: dict) -> None:
    s = (report.get("summary") or {})
    counts = s.get("decisions") or {}
    top = s.get("top_finding_codes") or []

    print("PQTG report written.")
    print(f"- tenant_id: {report.get('tenant_id')}")
    print(f"- stories: {report.get('story_count')}")
    print(f"- llm_enabled: {s.get('llm_enabled')}, model: {s.get('model')}")
    print("- decisions:", ", ".join([f"{k}={counts.get(k, 0)}" for k in ["auto_approve", "autofix", "needs_review", "block"]]))
    if top:
        print("- top findings:")
        for x in top[:5]:
            print(f"  - {x.get('code')}: {x.get('count')}")


if __name__ == "__main__":
    raise SystemExit(main())

