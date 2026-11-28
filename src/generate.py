from __future__ import annotations

import re
from dataclasses import dataclass

from src.retrieve import DocumentationRetriever, SourcePassage


INTENT_SOURCE_HINTS = {
    "account_access": {"DOC-ACCT-001"},
    "api_key_issue": {"DOC-AUTH-004"},
    "api_usage_question": {"DOC-API-002"},
    "authentication_failure": {"DOC-AUTH-001", "DOC-AUTH-002"},
    "billing_query": {"DOC-BILL-001"},
    "compliance_request": {"DOC-SEC-003"},
    "configuration_help": {"DOC-DEPLOY-004"},
    "data_export": {"DOC-DATA-001"},
    "data_residency": {"DOC-DATA-003"},
    "database_issue": {"DOC-PERF-003", "DOC-DATA-002"},
    "deployment_failure": {"DOC-DEPLOY-001", "DOC-DEPLOY-003"},
    "integration_help": {"DOC-INT-001", "DOC-INT-002"},
    "onboarding": {"DOC-ONB-001", "DOC-ONB-002"},
    "performance_degradation": {"DOC-PERF-001", "DOC-PERF-002", "DOC-PERF-003"},
    "quota_or_overage": {"DOC-BILL-003"},
    "rate_limit": {"DOC-API-001"},
    "rollback_request": {"DOC-DEPLOY-002"},
    "security_incident": {"DOC-SEC-001"},
    "sso_configuration": {"DOC-AUTH-003"},
    "webhook_issue": {"DOC-API-003"},
}
SECTION_RE = re.compile(r"^##\s+(.+?)\s*$")
STEP_RE = re.compile(r"^\d+[.)]\s+(.*)$")


def clean_markdown(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "")).strip()


@dataclass(frozen=True)
class Article:
    doc_id: str
    title: str
    steps: tuple[str, ...]
    notes: str
    last_reviewed_days_ago: float | None


@dataclass(frozen=True)
class Draft:
    customer_text: str
    agent_text: str
    citations: tuple[dict[str, str], ...]
    quoted_segments: tuple[str, ...]
    resolution_source: SourcePassage
    article: Article
    matches_intent: bool


def parse_article(doc_id: str, title: str, content: str, age: float | None = None) -> Article:
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        heading = SECTION_RE.match(line)
        if heading:
            current = heading.group(1).strip().lower()
            sections[current] = []
        elif current and line:
            sections[current].append(line)
    steps: list[str] = []
    for line in sections.get("resolution", []):
        step = STEP_RE.match(line)
        if step:
            steps.append(clean_markdown(step.group(1)))
        elif steps:
            steps[-1] = f"{steps[-1]} {clean_markdown(line)}"
    notes = clean_markdown(" ".join(sections.get("notes", [])))
    return Article(doc_id, title, tuple(steps), notes, age)


def _steps_block(article: Article) -> str:
    lines = [f"{number}. {step}" for number, step in enumerate(article.steps, 1)]
    if article.notes:
        lines.append(f"\nNote: {article.notes}")
    return "\n".join(lines)


def draft_reply(
    sources: list[SourcePassage],
    intent: str,
    retriever: DocumentationRetriever,
) -> Draft | None:
    if not sources:
        return None
    preferred = INTENT_SOURCE_HINTS.get(intent, set())
    primary = next((source for source in sources if source.doc_id in preferred), sources[0])
    document = retriever.documents.get(primary.doc_id)
    if not document:
        return None
    article = parse_article(
        primary.doc_id,
        str(document["title"]),
        str(document["content"]),
        document.get("last_reviewed_days_ago"),  # type: ignore[arg-type]
    )
    if not article.steps:
        return None
    reference = f"[{article.doc_id}] {article.title}"
    customer_text = (
        "Hello,\n\n"
        f"Thanks for contacting CloudServe Support. Our article \"{article.title}\" "
        f"[{article.doc_id}] covers this issue. These steps usually resolve it:\n\n"
        f"{_steps_block(article)}\n\n"
        "This reply was drafted automatically from CloudServe's support documentation, so please "
        "check that the steps fit your setup before applying them. If they do not resolve the "
        "issue, reply to this message and a support specialist will follow up.\n\n"
        f"Source: {reference}"
    )
    agent_text = (
        f"Suggested reply for agent review (not sent). Based on {reference}:\n\n"
        f"{_steps_block(article)}"
    )
    segments = article.steps + ((article.notes,) if article.notes else ())
    resolution_text = " ".join(f"{n}. {step}" for n, step in enumerate(article.steps, 1))
    if article.notes:
        resolution_text = f"{resolution_text} Notes: {article.notes}"
    return Draft(
        customer_text=customer_text,
        agent_text=agent_text,
        citations=({"doc_id": article.doc_id, "title": article.title},),
        quoted_segments=segments,
        resolution_source=SourcePassage(
            article.doc_id, article.title, resolution_text, primary.score, "resolution_expansion"
        ),
        article=article,
        matches_intent=primary.doc_id in preferred,
    )
