from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable
from urllib.parse import urlparse

from .models import Finding, StoryItem


@dataclass(frozen=True)
class TenantPolicy:
    allowed_url_domains: list[str]
    require_https: bool
    max_story_title_len: int
    max_cta_len: int
    thresholds: dict[str, int]


_MULTISPACE_RE = re.compile(r"\s+")


def _norm_space(s: str) -> str:
    return _MULTISPACE_RE.sub(" ", s).strip()


def _domain(url: str) -> str | None:
    try:
        p = urlparse(url)
        if not p.netloc:
            return None
        return p.netloc.lower()
    except Exception:
        return None


def _is_https(url: str) -> bool:
    try:
        return urlparse(url).scheme.lower() == "https"
    except Exception:
        return False


def evaluate_story_rules(story: StoryItem, policy: TenantPolicy) -> list[Finding]:
    f: list[Finding] = []

    title = (story.story_title or "").strip()
    if not title:
        f.append(Finding(code="story.missing_title", severity="high", message="Story title is missing.", path="story_title"))
    elif len(title) > policy.max_story_title_len:
        f.append(
            Finding(
                code="story.title_too_long",
                severity="medium",
                message=f"Story title exceeds {policy.max_story_title_len} characters.",
                path="story_title",
                data={"length": len(title), "max": policy.max_story_title_len},
            )
        )
    elif title != _norm_space(title):
        f.append(Finding(code="story.title_whitespace", severity="low", message="Story title has odd whitespace.", path="story_title"))

    if not story.pages:
        f.append(Finding(code="story.no_pages", severity="high", message="Story has no pages.", path="pages"))
        return f

    for i, page in enumerate(story.pages):
        base_path = f"pages[{i}]"

        if page.type not in ("image", "video", "unknown"):
            f.append(Finding(code="page.unknown_type", severity="medium", message="Unknown page type.", path=f"{base_path}.type"))

        if not (page.asset_url or "").strip():
            f.append(Finding(code="page.missing_asset_url", severity="high", message="Missing asset URL.", path=f"{base_path}.asset_url"))
        else:
            if policy.require_https and not _is_https(page.asset_url or ""):
                f.append(
                    Finding(
                        code="page.asset_non_https",
                        severity="medium",
                        message="Asset URL is not HTTPS.",
                        path=f"{base_path}.asset_url",
                        data={"asset_url": page.asset_url},
                    )
                )

        if page.action is None:
            f.append(Finding(code="page.missing_action", severity="medium", message="Missing page action (CTA + URL).", path=f"{base_path}.action"))
            continue

        cta = (page.action.cta or "").strip()
        if not cta:
            f.append(Finding(code="page.missing_cta", severity="medium", message="Missing CTA text.", path=f"{base_path}.action.cta"))
        else:
            if len(cta) > policy.max_cta_len:
                f.append(
                    Finding(
                        code="page.cta_too_long",
                        severity="low",
                        message=f"CTA exceeds {policy.max_cta_len} characters.",
                        path=f"{base_path}.action.cta",
                        data={"length": len(cta), "max": policy.max_cta_len},
                    )
                )
            if "!!!" in cta or cta.isupper():
                f.append(
                    Finding(
                        code="page.cta_unprofessional",
                        severity="medium",
                        message="CTA looks unprofessional (excess punctuation/all caps).",
                        path=f"{base_path}.action.cta",
                        data={"cta": cta},
                    )
                )

        url = (page.action.url or "").strip()
        if not url:
            f.append(Finding(code="page.missing_url", severity="high", message="Missing destination URL.", path=f"{base_path}.action.url"))
        else:
            d = _domain(url)
            if d is None:
                f.append(Finding(code="page.invalid_url", severity="high", message="Destination URL is invalid.", path=f"{base_path}.action.url"))
            else:
                if policy.require_https and not _is_https(url):
                    f.append(
                        Finding(
                            code="page.url_non_https",
                            severity="high",
                            message="Destination URL is not HTTPS.",
                            path=f"{base_path}.action.url",
                            data={"url": url},
                        )
                    )
                if policy.allowed_url_domains:
                    allowed = any(d == ad or d.endswith("." + ad) for ad in policy.allowed_url_domains)
                    if not allowed:
                        f.append(
                            Finding(
                                code="page.url_domain_not_allowed",
                                severity="high",
                                message="Destination URL domain not in allowlist.",
                                path=f"{base_path}.action.url",
                                data={"domain": d, "allowed": policy.allowed_url_domains},
                            )
                        )

    # Lightweight duplication signal
    seen_assets: set[str] = set()
    dup_assets = 0
    for p in story.pages:
        if not p.asset_url:
            continue
        if p.asset_url in seen_assets:
            dup_assets += 1
        seen_assets.add(p.asset_url)
    if dup_assets:
        f.append(
            Finding(
                code="story.duplicate_assets",
                severity="medium",
                message="Story reuses the same asset URL on multiple pages.",
                path="pages",
                data={"duplicate_count": dup_assets},
            )
        )

    return f


def baseline_confidence(findings: Iterable[Finding]) -> int:
    score = 100
    for x in findings:
        score -= {"info": 0, "low": 3, "medium": 10, "high": 25}.get(x.severity, 5)
    return max(0, min(100, score))

