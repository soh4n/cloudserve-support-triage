# Architecture and requirement traceability

## Discovery-derived problem

The interviews describe a documentation findability and confidence problem: agents repeatedly
reconstruct answers from memory, Tier 2 receives tickets that could have been resolved with the
right page, and escalations arrive without context. The development sample has 500 tickets, of
which 357 (71.4%) are labeled answerable from the supplied knowledge base. It also has 120
non-fluent tickets (24.0%). These findings support a safe documentation-first triage and response
assistant rather than an unrestricted chatbot.

## System flow

![Processing chain and cross-cutting concerns](architecture.png)

`ingest -> classify -> retrieve -> route -> quoted reply -> guardrails -> SQLite decision log`

The implementation uses only the Python standard library and runs offline. A multinomial Naive
Bayes model trained on the development set classifies intent and urgency. A deterministic TF-IDF
retriever returns source passages from the supplied documentation, with query expansion from the
predicted intent so paraphrased problems still reach the right article.

Routing escalates, in order: malformed tickets, prompt-injection attempts (blocked), likely live
credentials, protected intents, data residency, billing disputes, repeat contacts within seven days,
and intents whose learned historical escalation rate exceeds the limit (0.40, chosen by grouped
cross-validation; see [evaluation_findings.md](evaluation_findings.md)). It then requires a calibrated
confidence of at least 0.80 and a relevant article. The kill switch overrides any automatic answer.

Automatic replies quote the cited article's numbered resolution steps and notes. The article's
resolution text is added to the ticket's sources so the citation resolves to a passage that was
used. Guardrails block the reply if a quoted step is not in the article, or if they detect private
data, an injection, an unauthorized commitment, low confidence or a stale article. Escalations carry
a summary, alternatives, the reason, relevant articles and a suggested reply for the agent.

Any exception while processing a ticket becomes a logged escalation, so a batch never stops early.
`src/monitoring.py` keeps Prometheus counters and histograms that the API exposes at `/metrics`.

## Requirement traceability

| ID | Requirement | Evidence | Implementation |
|---|---|---|---|
| FR-01 | Normalize all four channels and preserve source text | A2; interviews 2 and 3 | `src/ingest.py` |
| FR-02 | Classify intent and urgency with confidence and alternatives | A3; dataset labels | `src/classify.py` |
| FR-03 | Retrieve identifiable relevant documentation passages | A4; Ines interview | `src/retrieve.py` |
| FR-04 | Apply deterministic, data-derived routing and give escalation context | A5; Daniel and Marcus interviews; routing cross-validation | `src/route.py`, `src/pipeline.py`, `evaluation/select_routing_policy.py` |
| FR-05 | Respond with citations grounded in retrieved passages | A6; Ravi and Ines interviews | `src/generate.py` |
| FR-06 | Block privacy, grounding, prompt-injection, scope, and stale-article hazards | A7; Governance Framework | `src/guardrails.py` |
| FR-07 | Persist auditable decisions with sources and rationale | A8; Marcus interview | `src/logging_store.py` |
| FR-08 | Process a caller-supplied ticket file and write metrics without stopping on failures | A9-A11 | `evaluation/harness.py` |

Monitoring (`src/monitoring.py`, `monitoring/`) and repeat-contact detection support the
Evaluation Framework's operational and business measures rather than a separate requirement.

## Limitations

Confidence is mapped to empirical accuracy using a deterministic held-out portion of development
tickets. This calibration must still be verified on unseen data. Routing labels are noisy, so the
policy trades automation against wrong answers rather than eliminating them. Replies quote whole
resolution sections and may include steps that do not apply to a particular customer. This offline
prototype does not establish real-world CSAT, service availability, or customer first-reply time.
