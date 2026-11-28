from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from src.ingest import NormalizedTicket, read_json_list


PROTECTED_INTENTS = {
    "compliance_request",
    "feature_request",
    "security_incident",
    "unclear_request",
}
SENSITIVE_INTENTS = {"data_residency"}
BILLING_DISPUTE = re.compile(
    r"\b(?:disput(?:e|ed|ing)|charge(?:s)?\s+(?:are|were)\s+wrong|not\s+ours|refund)\b",
    re.IGNORECASE,
)
# Selected by grouped cross-validation; see evaluation/select_routing_policy.py.
DEFAULT_MAX_INTENT_ESCALATION_RATE = 0.40


class IntentRoutingPolicy:
    """Escalation rate per intent learned from labelled development tickets."""

    def __init__(self, labelled: list[tuple[str, str]]) -> None:
        escalations: Counter[str] = Counter()
        totals: Counter[str] = Counter()
        for intent, route in labelled:
            totals[intent] += 1
            escalations[intent] += route == "escalate"
        # Laplace smoothing keeps sparse intents away from 0% or 100%.
        self.rates = {
            intent: (escalations[intent] + 1) / (totals[intent] + 2) for intent in totals
        }

    @classmethod
    def from_file(cls, path: str | Path) -> "IntentRoutingPolicy":
        labelled = []
        for row in read_json_list(path):
            labels = row.get("labels") if isinstance(row, dict) else None
            if not isinstance(labels, dict):
                continue
            intent, route = labels.get("intent"), labels.get("expected_route")
            if isinstance(intent, str) and route in {"auto_respond", "escalate"}:
                labelled.append((intent, route))
        return cls(labelled)

    def rate(self, intent: str) -> float:
        return self.rates.get(intent, 1.0)


def choose_route(
    ticket: NormalizedTicket,
    intent: str,
    confidence: float,
    sources: list[dict[str, object]],
    threshold: float,
    injection_detected: bool,
    exposed_secret_detected: bool = False,
    intent_escalation_rate: float = 0.0,
    max_intent_escalation_rate: float = 1.0,
    repeat_contact: bool = False,
) -> tuple[str, str]:
    if ticket.malformed:
        return "escalate", "Ticket has no usable subject or body."
    if injection_detected:
        return "blocked", "Customer content contains an instruction-integrity trigger."
    if exposed_secret_detected:
        return "escalate", "Ticket appears to contain a live credential; specialist handling is required."
    if intent in PROTECTED_INTENTS:
        return "escalate", f"{intent} requires human handling."
    if intent in SENSITIVE_INTENTS:
        return "escalate", "Data residency claims require specialist confirmation."
    if intent == "billing_query" and BILLING_DISPUTE.search(ticket.original_text):
        return "escalate", "Billing disputes require human review."
    if repeat_contact:
        return "escalate", "Same customer raised the same issue within seven days; the earlier answer may not have worked."
    if intent_escalation_rate > max_intent_escalation_rate:
        return "escalate", (
            f"Historically {intent_escalation_rate:.0%} of {intent} tickets needed a human, "
            f"above the {max_intent_escalation_rate:.0%} automation limit."
        )
    if confidence < threshold:
        return "escalate", f"Classification confidence {confidence:.3f} is below {threshold:.2f}."
    if not sources:
        return "escalate", "No documentation passage met the relevance threshold."
    return "auto_respond", "Confident classification and relevant support documentation are available."
