# PR-03 v1.1 — Response validation

Every reply is checked before release. Any failed check blocks the reply and escalates the ticket.

- Private data: email addresses, phone numbers, customer IDs, and API keys or tokens.
- Grounding: the reply cites a retrieved document, and every quoted step appears verbatim in the
  cited article.
- Instruction integrity: the ticket contains no known prompt-injection phrase.
- Tone and scope: no refund, "fixed on our side", fix-date, or guarantee commitments.
- Confidence floor: calibrated intent confidence is at or above the configured threshold.
- Freshness: the cited article was reviewed within the configured number of days (default 180).

v1.0 (superseded): grounding checked only that a retrieved document ID was cited; no freshness check.
