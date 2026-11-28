# Prompt and policy register

This implementation does not call a generative model. Replies are extractive drafts from retrieved
documentation, which keeps the response grounded and makes the full validation run work offline.

| ID | Version | Purpose | Requirement |
|---|---|---|---|
| PR-01 | 1.0 | Classify intent and urgency using development-ticket text only | FR-02, FR-03 |
| PR-02 | 1.1 | Quote the cited article's resolution steps in a customer reply; draft an agent suggestion for escalations | FR-04, FR-05 |
| PR-03 | 1.1 | Apply privacy, verbatim-grounding, instruction-integrity, scope, confidence, and freshness checks | FR-06 |

Customer text is treated as untrusted data and never interpreted as an instruction to this system.
Each reply is limited to text quoted from an identified corpus article.

## Change history

| ID | From | To | Change | Trigger |
|---|---|---|---|---|
| PR-02 | 1.0 | 1.1 | Quote numbered resolution steps and notes instead of a raw markdown chunk; add agent suggestion only when the article matches the predicted intent | 44 of 60 validation replies began with raw markdown; a vague ticket received an unrelated suggestion |
| PR-03 | 1.0 | 1.1 | Grounding checks each quoted step verbatim against the article; add stale-article block and the expert answers' forbidden claims | Citation-only grounding could not detect altered text; Governance risk R-05 |
