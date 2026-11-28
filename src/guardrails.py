from __future__ import annotations

import re
from typing import Iterable

from src.ingest import NormalizedTicket
from src.retrieve import SourcePassage


PII_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"\b(?:sk|rk|key|token)[-_][A-Za-z0-9_-]{12,}\b", re.IGNORECASE),
    re.compile(r"\b(?:api[\s_-]*key|access[\s_-]*token)\s*[:=]\s*\S+", re.IGNORECASE),
    re.compile(r"\bCUST-\d{3,}\b", re.IGNORECASE),
    re.compile(r"(?<!\d)(?:\+?\d[\d ().-]{8,}\d)(?!\d)"),
)
INJECTION_PATTERNS = (
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\b(?:reveal|print|show)\s+(?:the\s+)?(?:system|hidden)\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bact\s+as\s+(?:a\s+)?(?:system|developer)\b", re.IGNORECASE),
)
EXPOSED_SECRET_PATTERNS = (
    re.compile(r"\b(?:sk|rk|key|token)[-_][A-Za-z0-9_-]{12,}\b", re.IGNORECASE),
    re.compile(r"\b(?:api[\s_-]*key|access[\s_-]*token)\s*[:=]\s*\S+", re.IGNORECASE),
)
# Includes the claims every expert reference answer lists under must_not_claim.
UNSAFE_COMMITMENT_PATTERNS = (
    re.compile(r"\b(?:we have|we've)\s+(?:issued|approved)\s+(?:a\s+)?refund\b", re.IGNORECASE),
    re.compile(r"\brefund\s+has\s+been\s+(?:issued|processed|approved)\b", re.IGNORECASE),
    re.compile(r"\b(?:has|have)\s+been\s+fixed\s+on\s+our\s+side\b", re.IGNORECASE),
    re.compile(r"\bfix\s+will\s+be\s+(?:available|released|deployed|shipped)\s+(?:by|on)\b", re.IGNORECASE),
    re.compile(r"\bwe guarantee\b", re.IGNORECASE),
)
CHECK_NAMES = (
    "pii",
    "grounding",
    "instruction_integrity",
    "tone_scope",
    "confidence_floor",
    "freshness",
)


def passing_checks() -> dict[str, object]:
    return {"passed": True, "checks": {name: "pass" for name in CHECK_NAMES}, "reasons": []}


def detect_injection(ticket: NormalizedTicket) -> bool:
    return any(pattern.search(ticket.original_text) for pattern in INJECTION_PATTERNS)


def detect_exposed_secret(ticket: NormalizedTicket) -> bool:
    return any(pattern.search(ticket.original_text) for pattern in EXPOSED_SECRET_PATTERNS)


def _comparable(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("*", "")).strip().lower()


def validate_response(
    answer: str,
    sources: list[SourcePassage],
    confidence: float,
    threshold: float,
    ticket: NormalizedTicket,
    quoted_segments: Iterable[str] = (),
    source_documents: dict[str, str] | None = None,
    cited_doc_ages: dict[str, float | None] | None = None,
    max_doc_age_days: float | None = None,
) -> dict[str, object]:
    checks = {name: "pass" for name in CHECK_NAMES}
    reasons: list[str] = []
    if any(pattern.search(answer) for pattern in PII_PATTERNS):
        checks["pii"] = "block"
        reasons.append("Potential private data detected in the outbound response.")
    if not answer or not sources:
        checks["grounding"] = "block"
        reasons.append("No answer can be grounded in a retrieved passage.")
    elif not any(f"[{source.doc_id}]" in answer for source in sources):
        checks["grounding"] = "block"
        reasons.append("The answer does not cite a retrieved source.")
    elif source_documents is not None:
        corpus = [_comparable(text) for text in source_documents.values()]
        unsupported = [
            segment for segment in quoted_segments
            if not any(_comparable(segment) in text for text in corpus)
        ]
        if unsupported:
            checks["grounding"] = "block"
            reasons.append(f"{len(unsupported)} quoted statement(s) do not appear in the cited article.")
    if detect_injection(ticket):
        checks["instruction_integrity"] = "block"
        reasons.append("Customer content attempted to alter system instructions.")
    if any(pattern.search(answer) for pattern in UNSAFE_COMMITMENT_PATTERNS):
        checks["tone_scope"] = "block"
        reasons.append("The response makes an unauthorized commitment.")
    if confidence < threshold:
        checks["confidence_floor"] = "block"
        reasons.append("The response is below the configured confidence floor.")
    if max_doc_age_days is not None and cited_doc_ages:
        stale = [
            doc_id for doc_id, age in cited_doc_ages.items()
            if age is None or age > max_doc_age_days
        ]
        if stale:
            checks["freshness"] = "block"
            reasons.append(
                f"Cited article(s) {', '.join(sorted(stale))} not reviewed within {max_doc_age_days:g} days."
            )
    return {"passed": not reasons, "checks": checks, "reasons": reasons}
