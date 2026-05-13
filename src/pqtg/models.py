from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


MediaType = Literal["image", "video", "unknown"]


class StoryAction(BaseModel):
    cta: str | None = None
    url: str | None = None


class StoryPage(BaseModel):
    page_id: str
    type: MediaType = "unknown"
    asset_url: str | None = None
    action: StoryAction | None = None
    metadata: dict[str, Any] | None = None


class StoryContext(BaseModel):
    categories: list[str] | None = None
    tenant: str | None = None
    publish_date: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class StoryItem(BaseModel):
    story_id: str
    story_title: str | None = None
    pages: list[StoryPage] = Field(default_factory=list)
    context: StoryContext | None = None
    metadata: dict[str, Any] | None = None


class TenantPayload(BaseModel):
    tenant_id: str
    tenant_name: str | None = None
    last_synced_at: str | None = None
    stories: list[StoryItem] = Field(default_factory=list)


class Finding(BaseModel):
    code: str
    severity: Literal["info", "low", "medium", "high"] = "low"
    message: str
    path: str | None = None
    data: dict[str, Any] | None = None


class LLMJudgement(BaseModel):
    # Higher = more confident it is safe to publish (aligns with top-level publish_confidence).
    publish_confidence: int = Field(ge=0, le=100)
    labels: list[str] = Field(default_factory=list)
    recommended_action: Literal["auto_approve", "autofix", "needs_review", "block"]
    reasons: list[str] = Field(default_factory=list)
    suggested_fixes: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class StoryDecision(BaseModel):
    tenant_id: str
    story_id: str
    content_hash: str
    decision: Literal["auto_approve", "autofix", "needs_review", "block"]
    publish_confidence: int = Field(ge=0, le=100)
    findings: list[Finding] = Field(default_factory=list)
    llm: LLMJudgement | None = None
    debug: dict[str, Any] = Field(default_factory=dict)


class Report(BaseModel):
    generated_at: str
    tenant_id: str
    tenant_name: str | None = None
    story_count: int
    decisions: list[StoryDecision]
    summary: dict[str, Any]

