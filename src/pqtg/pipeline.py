from __future__ import annotations

import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any

from dateutil.parser import isoparse
from pydantic import ValidationError

from .groq_client import GroqClient, GroqConfig, GroqError
from .models import LLMJudgement, Report, StoryDecision, TenantPayload
from .rules import TenantPolicy, baseline_confidence, evaluate_story_rules


def load_config(config_path: str | None) -> dict[str, Any]:
    if not config_path:
        return {}
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _tenant_policy(tenant_id: str, cfg: dict[str, Any]) -> TenantPolicy:
    policies = (cfg.get("tenant_policies") or {})
    raw = policies.get(tenant_id) or policies.get("*") or {}

    thresholds = (raw.get("publish_confidence_thresholds") or {"auto_approve": 85, "needs_review": 60, "block": 30})
    return TenantPolicy(
        allowed_url_domains=list(raw.get("allowed_url_domains") or []),
        require_https=bool(raw.get("require_https", True)),
        max_story_title_len=int(raw.get("max_story_title_len", 120)),
        max_cta_len=int(raw.get("max_cta_len", 40)),
        thresholds={k: int(v) for k, v in thresholds.items()},
    )


def _content_hash(obj: Any) -> str:
    b = json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(b).hexdigest()[:16]


def build_report(payload_dict: dict[str, Any], *, config: dict[str, Any], use_llm: bool) -> Report:
    try:
        payload = TenantPayload.model_validate(payload_dict)
    except ValidationError as e:
        raise RuntimeError(f"Input JSON does not match expected schema: {e}") from e

    policy = _tenant_policy(payload.tenant_id, config)

    groq_cfg_raw = config.get("groq") or {}
    groq_cfg = GroqConfig(
        enabled=bool(groq_cfg_raw.get("enabled", True)),
        base_url=str(groq_cfg_raw.get("base_url", "https://api.groq.com/openai/v1")),
        model=str(groq_cfg_raw.get("model", "llama-3.1-8b-instant")),
        timeout_seconds=int(groq_cfg_raw.get("timeout_seconds", 20)),
        max_retries=int(groq_cfg_raw.get("max_retries", 2)),
    )
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    groq_client = GroqClient(api_key, groq_cfg) if use_llm else None

    runtime = config.get("runtime") or {}
    max_workers = int(runtime.get("max_workers", 8))

    decisions: list[StoryDecision] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = [
            ex.submit(_process_story, payload.tenant_id, s.model_dump(), policy, groq_client, use_llm)
            for s in payload.stories
        ]
        for fut in as_completed(futures):
            decisions.append(fut.result())

    # Stable ordering for repeatable outputs
    decisions.sort(key=lambda d: d.story_id)

    counts: dict[str, int] = {"auto_approve": 0, "autofix": 0, "needs_review": 0, "block": 0}
    top_findings: dict[str, int] = {}
    for d in decisions:
        counts[d.decision] = counts.get(d.decision, 0) + 1
        for f in d.findings:
            top_findings[f.code] = top_findings.get(f.code, 0) + 1

    top = sorted(top_findings.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    summary = {
        "decisions": counts,
        "top_finding_codes": [{"code": k, "count": v} for k, v in top],
        "llm_enabled": bool(use_llm),
        "model": (groq_cfg.model if use_llm else None),
    }

    generated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return Report(
        generated_at=generated_at,
        tenant_id=payload.tenant_id,
        tenant_name=payload.tenant_name,
        story_count=len(payload.stories),
        decisions=decisions,
        summary=summary,
    )


def _process_story(
    tenant_id: str,
    story_dict: dict[str, Any],
    policy: TenantPolicy,
    groq: GroqClient | None,
    use_llm: bool,
) -> StoryDecision:
    # Keep hash based on raw validated data (repeatable, idempotent)
    ch = _content_hash(story_dict)

    story = TenantPayload.model_validate({"tenant_id": tenant_id, "stories": [story_dict]}).stories[0]
    findings = evaluate_story_rules(story, policy)
    base = baseline_confidence(findings)

    llm_obj: LLMJudgement | None = None
    final_confidence = base
    final_decision = _threshold_decision(base, policy.thresholds)

    if use_llm and groq is not None:
        try:
            llm_raw = groq.chat_json(system=_llm_system_prompt(), user=_llm_user_prompt(tenant_id, story_dict, findings, base))
            llm_obj = LLMJudgement.model_validate(llm_raw)

            # Fusion: trust AI to adjust score, but keep deterministic guardrails via thresholds.
            # If rules have "high" severity, clamp AI optimism a bit.
            has_high = any(x.severity == "high" for x in findings)
            adj = int(llm_obj.publish_confidence)
            final_confidence = min(adj, 70) if (has_high and adj > 70) else adj
            final_decision = llm_obj.recommended_action
        except (GroqError, ValidationError, Exception) as e:
            # Fail open: keep rules-only decision but record the error
            final_decision = _threshold_decision(base, policy.thresholds)
            final_confidence = base
            err = str(e)
            findings = list(findings) + [
                {
                    "code": "llm.error",
                    "severity": "medium",
                    "message": "LLM scoring failed; fell back to rules-only.",
                    "path": None,
                    "data": {"error": err[:500]},
                }
            ]

    return StoryDecision(
        tenant_id=tenant_id,
        story_id=story.story_id,
        content_hash=ch,
        decision=final_decision,
        publish_confidence=final_confidence,
        findings=findings,  # pydantic will coerce dict->Finding if needed
        llm=llm_obj,
        debug={"baseline_confidence": base},
    )


def _threshold_decision(score: int, t: dict[str, int]) -> str:
    if score >= int(t.get("auto_approve", 85)):
        return "auto_approve"
    if score < int(t.get("block", 30)):
        return "block"
    if score < int(t.get("needs_review", 60)):
        return "needs_review"
    return "autofix"


def _llm_system_prompt() -> str:
    return (
        "You are a publishing quality & trust gate for a short-form, media-heavy product.\n"
        "Evaluate a story item for professionalism, trustworthiness, consistency, and risk.\n"
        "You MUST output only valid JSON that matches this schema:\n"
        "Semantics: publish_confidence is 0-100 where HIGHER means SAFER to publish (not \"amount of risk\").\n"
        "{\n"
        '  "publish_confidence": number,\n'
        '  "labels": [string],\n'
        '  "recommended_action": "auto_approve" | "autofix" | "needs_review" | "block",\n'
        '  "reasons": [string],\n'
        '  "suggested_fixes": [string],\n'
        '  "uncertainties": [string]\n'
        "}\n"
        "Rubric:\n"
        "- Prefer consistent, professional tone.\n"
        "- Flag misleading CTAs, suspicious URLs, mismatches vs tenant/context.\n"
        "- Escalate if there is potential policy risk (adult/violence/hate/self-harm), impersonation, or claims needing verification.\n"
        "- If deterministic findings include HIGH severity, be conservative (avoid auto_approve).\n"
    )


def _llm_user_prompt(tenant_id: str, story_dict: dict[str, Any], findings: list[Any], baseline: int) -> str:
    return (
        f"Tenant: {tenant_id}\n"
        f"Baseline confidence from deterministic checks: {baseline}\n\n"
        "Story JSON:\n"
        f"{json.dumps(story_dict, ensure_ascii=False)}\n\n"
        "Deterministic findings:\n"
        f"{json.dumps([getattr(x, 'model_dump', lambda: x)() for x in findings], ensure_ascii=False)}\n\n"
        "Return a JSON judgement.\n"
        "- If issues are minor (formatting/CTA tone), prefer autofix.\n"
        "- If URLs are non-HTTPS or invalid, prefer needs_review/block depending on severity.\n"
        "- Keep reasons concise and actionable.\n"
    )

