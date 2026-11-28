# PR-02 v1.1 — Grounded reply and agent suggestion

Choose the article that matches the predicted intent among the retrieved passages, otherwise the
top passage. Quote that article's numbered resolution steps and notes verbatim, without markdown,
under a short greeting. State that the reply was drafted automatically, invite the customer to reply
if the steps do not help, and end with the source ID and title. Never add text that is not in the
article, never promise a refund, fix date, or account change. If the article has no resolution
steps, escalate instead.

For escalations, produce the same steps as a suggested reply for the agent, marked as not sent,
only when the article matches the predicted intent.

v1.0 (superseded): quoted the top raw passage, which often began with markdown headings.
