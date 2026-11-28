from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from src.classify import STOPWORDS, TOKEN_RE
from src.ingest import read_json_list


INTENT_QUERY_HINTS = {
    "account_access": "project role member access permissions",
    "api_key_issue": "API key credential token rotation scope",
    "api_usage_question": "API pagination cursor request results",
    "authentication_failure": "login authentication MFA password credential",
    "billing_query": "invoice billing usage charges breakdown",
    "compliance_request": "audit compliance evidence security records",
    "configuration_help": "environment configuration secrets variables",
    "data_export": "data export records scheduled extract",
    "data_residency": "data residency regional storage location",
    "database_issue": "database restore connection pool unavailable",
    "deployment_failure": "container deployment health check build failure",
    "feature_request": "feature roadmap product capability request",
    "integration_help": "integration CI monitoring connector log forwarding",
    "onboarding": "first deployment getting started initial setup walkthrough",
    "performance_degradation": "latency performance slow scaling",
    "quota_or_overage": "quota usage limit spend cap overage",
    "rate_limit": "API rate limits throttling requests",
    "rollback_request": "rollback previous release revert deployment",
    "security_incident": "security compromise breach exposed credentials",
    "sso_configuration": "SSO SAML identity provider single sign-on",
    "unclear_request": "",
    "webhook_issue": "webhook signature delivery retries",
}


@dataclass(frozen=True)
class SourcePassage:
    doc_id: str
    title: str
    text: str
    score: float
    kind: str = "retrieved"

    def as_dict(self) -> dict[str, object]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "text": self.text,
            "score": round(self.score, 6),
            "kind": self.kind,
        }


def _terms(text: str) -> list[str]:
    return [
        word.lower()
        for word in TOKEN_RE.findall(text)
        if word.lower() not in STOPWORDS and len(word) > 1
    ]


def _passages(document: dict[str, object], limit: int = 900) -> list[str]:
    content = str(document.get("content", ""))
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in content.splitlines() if p.strip()]
    chunks: list[str] = []
    current = ""
    for paragraph in paragraphs:
        if current and len(current) + len(paragraph) + 1 > limit:
            chunks.append(current)
            current = ""
        if len(paragraph) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(paragraph[start : start + limit] for start in range(0, len(paragraph), limit))
        else:
            current = f"{current} {paragraph}".strip()
    if current:
        chunks.append(current)
    return chunks or [str(document.get("title", ""))]


class DocumentationRetriever:
    def __init__(self, documents_path: str | Path) -> None:
        documents = read_json_list(documents_path)
        self.passages: list[tuple[str, str, str, Counter[str]]] = []
        self.documents: dict[str, dict[str, object]] = {}
        document_frequency: Counter[str] = Counter()
        for document in documents:
            if not isinstance(document, dict):
                continue
            doc_id = str(document.get("doc_id", "")).strip()
            title = str(document.get("title", "")).strip()
            if not doc_id or not title:
                continue
            age = document.get("last_reviewed_days_ago")
            self.documents[doc_id] = {
                "title": title,
                "content": str(document.get("content", "")),
                "last_reviewed_days_ago": age if isinstance(age, (int, float)) else None,
            }
            for passage in _passages(document):
                terms = Counter(_terms(f"{title} {title} {title} {passage}"))
                self.passages.append((doc_id, title, passage, terms))
                document_frequency.update(terms.keys())
        self.document_count = len(self.passages)
        self.idf = {
            term: math.log(1 + (self.document_count + 1) / (count + 1))
            for term, count in document_frequency.items()
        }

    def search(
        self,
        query: str,
        top_k: int = 5,
        min_score: float = 0.06,
        intent: str | None = None,
    ) -> list[SourcePassage]:
        query = f"{query} {INTENT_QUERY_HINTS.get(intent or '', '')}".strip()
        query_terms = Counter(_terms(query))
        if not query_terms:
            return []
        query_weights = {term: (1 + math.log(count)) * self.idf.get(term, 0.0) for term, count in query_terms.items()}
        query_norm = math.sqrt(sum(weight * weight for weight in query_weights.values()))
        if query_norm == 0:
            return []
        matches: list[SourcePassage] = []
        for doc_id, title, text, terms in self.passages:
            overlap = set(query_weights).intersection(terms)
            if not overlap:
                continue
            passage_weights = {
                term: (1 + math.log(terms[term])) * self.idf.get(term, 0.0)
                for term in terms
            }
            passage_norm = math.sqrt(sum(weight * weight for weight in passage_weights.values()))
            if not passage_norm:
                continue
            dot = sum(query_weights[term] * passage_weights[term] for term in overlap)
            score = dot / (query_norm * passage_norm)
            if score >= min_score:
                matches.append(SourcePassage(doc_id, title, text, score))
        matches.sort(key=lambda result: (-result.score, result.doc_id, result.text))
        return matches[: max(0, top_k)]
