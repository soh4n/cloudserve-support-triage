from __future__ import annotations

import re
import threading
import time
import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.classify import NaiveBayesClassifier, load_training_examples
from src.generate import draft_reply
from src.guardrails import detect_exposed_secret, detect_injection, passing_checks, validate_response
from src.ingest import NormalizedTicket, normalize_ticket
from src.logging_store import DecisionLogger
from src.monitoring import MetricsRegistry
from src.retrieve import DocumentationRetriever
from src.route import DEFAULT_MAX_INTENT_ESCALATION_RATE, IntentRoutingPolicy, choose_route


REQUIREMENT_IDS = ["FR-01", "FR-02", "FR-03", "FR-04", "FR-05", "FR-06", "FR-07", "FR-08"]
PROMPT_VERSION = "PR-02 v1.1"
REPEAT_WINDOW = timedelta(days=7)


def _safe_summary(text: str, limit: int = 240) -> str:
    text = re.sub(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", "[email]", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:sk|rk|key|token)[-_][A-Za-z0-9_-]{12,}\b", "[secret]", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:api[\s_-]*key|access[\s_-]*token)\s*[:=]\s*\S+", "[secret]", text, flags=re.IGNORECASE)
    text = re.sub(r"\bCUST-\d{3,}\b", "[customer-id]", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<!\d)(?:\+?\d[\d ().-]{8,}\d)(?!\d)", "[phone]", text)
    return text[:limit]


def _parse_time(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class SupportSystem:
    def __init__(
        self,
        documents_path: str | Path,
        training_path: str | Path,
        decision_db: str | Path,
        confidence_threshold: float = 0.80,
        retrieval_min_score: float = 0.06,
        top_k: int = 5,
        kill_switch_path: str | Path = "storage/AUTO_RESPONSE_DISABLED",
        max_intent_escalation_rate: float = DEFAULT_MAX_INTENT_ESCALATION_RATE,
        max_doc_age_days: float | None = 180,
        metrics: MetricsRegistry | None = None,
    ) -> None:
        if not 0 <= confidence_threshold <= 1:
            raise ValueError("confidence_threshold must be between 0 and 1")
        if not 0 <= max_intent_escalation_rate <= 1:
            raise ValueError("max_intent_escalation_rate must be between 0 and 1")
        self.confidence_threshold = confidence_threshold
        self.retrieval_min_score = retrieval_min_score
        self.top_k = top_k
        self.kill_switch_path = Path(kill_switch_path)
        self.max_intent_escalation_rate = max_intent_escalation_rate
        self.max_doc_age_days = max_doc_age_days
        self.retriever = DocumentationRetriever(documents_path)
        self.logger = DecisionLogger(decision_db)
        self.metrics = metrics or MetricsRegistry()
        self.intent_classifier = NaiveBayesClassifier(
            load_training_examples(training_path, ("labels", "intent"))
        )
        self.urgency_classifier = NaiveBayesClassifier(
            load_training_examples(training_path, ("labels", "urgency"))
        )
        self.routing_policy = IntentRoutingPolicy.from_file(training_path)
        # In-memory contact history; it resets when the process restarts.
        self._contacts: dict[tuple[str, str], list[tuple[datetime, str]]] = defaultdict(list)
        self._contacts_lock = threading.Lock()

    def process(self, raw_ticket: Any, index: int = 0) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = self._process(raw_ticket, index)
        except Exception as error:  # Any failure must become a logged escalation, never a crash.
            result = self._fallback(raw_ticket, index, error, started)
        self.metrics.observe(result, time.perf_counter() - started)
        return result

    def _register_contact(self, ticket: NormalizedTicket, intent: str) -> list[str]:
        received = _parse_time(ticket.received_at)
        if received is None or not ticket.customer_id:
            return []
        key = (ticket.customer_id, intent)
        with self._contacts_lock:
            history = self._contacts[key]
            earlier = sorted({
                ticket_id for seen_at, ticket_id in history
                if ticket_id != ticket.ticket_id and abs(received - seen_at) <= REPEAT_WINDOW
            })
            if all(ticket_id != ticket.ticket_id for _, ticket_id in history):
                history.append((received, ticket.ticket_id))
        return earlier

    def _process(self, raw_ticket: Any, index: int) -> dict[str, Any]:
        started = time.perf_counter()
        timestamp = datetime.now(timezone.utc)
        ticket = normalize_ticket(raw_ticket, index)
        classification = self.intent_classifier.predict(ticket.original_text)
        urgency = self.urgency_classifier.predict(ticket.original_text)
        intent = str(classification["label"])
        confidence = float(classification["confidence"])
        passages = self.retriever.search(
            f"{ticket.subject} {ticket.body}".strip(),
            self.top_k,
            self.retrieval_min_score,
            intent=intent,
        )
        injection = detect_injection(ticket)
        exposed_secret = detect_exposed_secret(ticket)
        repeat_of = self._register_contact(ticket, intent)
        escalation_rate = self.routing_policy.rate(intent)
        sources = [passage.as_dict() for passage in passages]
        action, reason = choose_route(
            ticket,
            intent,
            confidence,
            sources,
            self.confidence_threshold,
            injection,
            exposed_secret,
            intent_escalation_rate=escalation_rate,
            max_intent_escalation_rate=self.max_intent_escalation_rate,
            repeat_contact=bool(repeat_of),
        )
        if action == "auto_respond" and self.kill_switch_path.exists():
            action = "escalate"
            reason = "Automatic responses are disabled by the kill switch."

        guardrails: dict[str, Any] = passing_checks()
        if injection:
            guardrails["passed"] = False
            guardrails["checks"]["instruction_integrity"] = "block"
            guardrails["reasons"] = ["Customer content attempted to alter system instructions."]
        draft = None if injection else draft_reply(passages, intent, self.retriever)
        if draft:
            sources.append(draft.resolution_source.as_dict())

        answer = ""
        citations: list[dict[str, str]] = []
        if action == "auto_respond" and draft is None:
            action = "escalate"
            reason = "The best matching article has no resolution steps that can be quoted."
        elif action == "auto_respond" and draft is not None:
            cited = draft.article.doc_id
            guardrails = validate_response(
                draft.customer_text,
                passages + [draft.resolution_source],
                confidence,
                self.confidence_threshold,
                ticket,
                quoted_segments=draft.quoted_segments,
                source_documents={cited: str(self.retriever.documents[cited]["content"])},
                cited_doc_ages={cited: draft.article.last_reviewed_days_ago},
                max_doc_age_days=self.max_doc_age_days,
            )
            if guardrails["passed"]:
                answer = draft.customer_text
                citations = list(draft.citations)
            else:
                action = "blocked"
                reason = "Outbound response blocked by guardrail: " + "; ".join(guardrails["reasons"])

        escalation_context = None
        summary = ""
        if action != "auto_respond":
            summary = (
                f"Customer request: {_safe_summary(ticket.original_text)} "
                f"Likely intent: {intent} ({confidence:.2f}). Uncertainty: {reason}"
            )
            documents: list[dict[str, Any]] = []
            for passage in passages:
                if all(doc["doc_id"] != passage.doc_id for doc in documents):
                    documents.append({"doc_id": passage.doc_id, "title": passage.title, "score": round(passage.score, 4)})
            escalation_context = {
                "summary": _safe_summary(ticket.original_text),
                "likely_intent": intent,
                "intent_confidence": confidence,
                "alternatives_considered": classification["alternatives"],
                "what_was_uncertain": reason,
                "historical_escalation_rate_for_intent": round(escalation_rate, 4),
                "relevant_documents": documents[:3],
                "suggested_reply_for_agent": (
                    draft.agent_text if draft and draft.matches_intent and action != "blocked" else None
                ),
                "urgency_hint": {
                    "label": urgency["label"],
                    "confidence": urgency["confidence"],
                    "note": "Urgency prediction is unreliable in evaluation; confirm before prioritising.",
                },
                "repeat_of_ticket_ids": repeat_of,
            }

        decision_id = str(uuid.uuid4())
        result = {
            "ticket_id": ticket.ticket_id,
            "channel": ticket.channel,
            "status": action,
            "intent": intent,
            "intent_confidence": confidence,
            "intent_alternatives": classification["alternatives"],
            "urgency": urgency["label"],
            "urgency_confidence": urgency["confidence"],
            "sources": sources,
            "citations": citations,
            "answer": answer,
            "escalation_summary": summary,
            "escalation_context": escalation_context,
            "reason": reason,
            "guardrails": guardrails,
            "repeat_contact": bool(repeat_of),
            "routing_policy": {
                "intent_escalation_rate": round(escalation_rate, 4),
                "max_intent_escalation_rate": self.max_intent_escalation_rate,
            },
            "processing_error": False,
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "decision_id": decision_id,
        }
        self.logger.log({
            "decision_id": decision_id,
            "timestamp": timestamp.isoformat(),
            "ticket_id": ticket.ticket_id,
            "stage": "routing",
            "input_summary": _safe_summary(ticket.original_text),
            "model": {"name": "multinomial-naive-bayes", "version": "stdlib-v1"},
            "prediction": {
                "intent": intent,
                "urgency": urgency["label"],
                "action": action,
                "intent_escalation_rate": round(escalation_rate, 4),
                "max_intent_escalation_rate": self.max_intent_escalation_rate,
                "repeat_contact": bool(repeat_of),
            },
            "confidence": confidence,
            "alternatives": classification["alternatives"],
            "sources_used": sources,
            "threshold_applied": self.confidence_threshold,
            "action_taken": action,
            "reason": reason,
            "guardrail_results": guardrails["checks"],
            "prompt_version": PROMPT_VERSION,
            "requirement_ids": REQUIREMENT_IDS,
        })
        return result

    def _fallback(self, raw_ticket: Any, index: int, error: Exception, started: float) -> dict[str, Any]:
        ticket_id = f"MALFORMED-{index + 1}"
        channel = "unknown"
        if isinstance(raw_ticket, dict):
            ticket_id = str(raw_ticket.get("ticket_id") or f"MISSING-ID-{index + 1}")
            channel = str(raw_ticket.get("channel") or "unknown")
        reason = f"Processing error ({type(error).__name__}); escalated for human handling."
        decision_id = str(uuid.uuid4())
        guardrails = passing_checks()
        self.logger.log({
            "decision_id": decision_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "ticket_id": ticket_id,
            "stage": "routing",
            "input_summary": "[unavailable: processing failed]",
            "model": {"name": "multinomial-naive-bayes", "version": "stdlib-v1"},
            "prediction": {"intent": "unknown", "action": "escalate"},
            "confidence": 0.0,
            "alternatives": [],
            "sources_used": [],
            "threshold_applied": self.confidence_threshold,
            "action_taken": "escalate",
            "reason": reason,
            "guardrail_results": guardrails["checks"],
            "prompt_version": PROMPT_VERSION,
            "requirement_ids": REQUIREMENT_IDS,
        })
        return {
            "ticket_id": ticket_id,
            "channel": channel,
            "status": "escalate",
            "intent": "unknown",
            "intent_confidence": 0.0,
            "intent_alternatives": [],
            "urgency": "unknown",
            "urgency_confidence": 0.0,
            "sources": [],
            "citations": [],
            "answer": "",
            "escalation_summary": reason,
            "escalation_context": {"what_was_uncertain": reason},
            "reason": reason,
            "guardrails": guardrails,
            "repeat_contact": False,
            "routing_policy": {},
            "processing_error": True,
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "decision_id": decision_id,
        }


def default_data_paths() -> tuple[Path, Path]:
    root = Path(__file__).resolve().parents[1]
    docs = root / "data" / "documentation.json"
    training = root / "data" / "development_tickets.json"
    if not docs.is_file() or not training.is_file():
        raise FileNotFoundError(
            "Required dataset files were not found. Pass --docs and --training-data explicitly."
        )
    return docs, training


def default_ground_truth_path() -> Path | None:
    path = Path(__file__).resolve().parents[1] / "data" / "ground_truth_responses.json"
    return path if path.is_file() else None
