from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any


CHANNELS = {"email", "chat", "docs_comment", "forum"}


def read_json_list(path: str | Path) -> list[Any]:
    # utf-8-sig accepts files saved with or without a byte-order mark.
    with Path(path).open(encoding="utf-8-sig") as handle:
        data = json.load(handle)
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON list in {path}")
    return data


def comparable_text(subject: Any, body: Any) -> str:
    text = unicodedata.normalize("NFKC", f"{subject or ''} {body or ''}")
    return re.sub(r"\s+", " ", text).strip().lower()


@dataclass(frozen=True)
class NormalizedTicket:
    ticket_id: str
    channel: str
    subject: str
    body: str
    customer_id: str
    customer_tier: str
    customer_region: str
    language_fluency: str
    received_at: str
    original_text: str
    malformed: bool = False


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def normalize_ticket(raw: Any, index: int = 0) -> NormalizedTicket:
    if not isinstance(raw, dict):
        return NormalizedTicket(
            ticket_id=f"MALFORMED-{index + 1}",
            channel="unknown",
            subject="",
            body="",
            customer_id="",
            customer_tier="unknown",
            customer_region="unknown",
            language_fluency="unknown",
            received_at="",
            original_text="",
            malformed=True,
        )

    channel = _text(raw.get("channel")).strip().lower()
    if channel not in CHANNELS:
        channel = "unknown"
    subject = _text(raw.get("subject"))
    body = _text(raw.get("body"))
    # Keep the submitted content intact; normalized whitespace is only used for search.
    original_text = f"{subject}\n{body}".strip()
    searchable_text = unicodedata.normalize("NFKC", original_text)
    searchable_text = re.sub(r"\s+", " ", searchable_text).strip()
    return NormalizedTicket(
        ticket_id=_text(raw.get("ticket_id")).strip() or f"MISSING-ID-{index + 1}",
        channel=channel,
        subject=subject,
        body=body,
        customer_id=_text(raw.get("customer_id")),
        customer_tier=_text(raw.get("customer_tier")).lower() or "unknown",
        customer_region=_text(raw.get("customer_region")).lower() or "unknown",
        language_fluency=_text(raw.get("language_fluency")).lower() or "unknown",
        received_at=_text(raw.get("received_at")),
        original_text=searchable_text,
        malformed=not bool(searchable_text),
    )
