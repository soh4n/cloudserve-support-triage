# Governance controls and incident procedure

## What this prototype must never do

It must not auto-answer a security incident, compliance request, feature request, unclear request,
or data-residency question. It must not send a draft without a retrieved corpus citation, after a
failed guardrail, or when the operator kill switch is active.

## Implemented controls

| Risk | Control in the prototype | Remaining limitation |
|---|---|---|
| Incorrect confident answer | Intents with a high learned escalation rate escalate; confidence threshold; evidence-required retrieval; replies quote the article verbatim | Routing labels are noisy; 11 of 52 validation auto-answers were labeled as needing a human |
| Private data disclosure | Outbound email, phone, customer-ID, and secret-pattern scan; block on detection; tickets containing a likely live credential escalate | Pattern checks cannot identify every form of personal or confidential data |
| Customer prompt injection | Customer text is never executed as instructions; known injection patterns block and escalate | Novel or obfuscated injection phrases may not match the patterns |
| Unsupported claim | Every quoted step must appear verbatim in the cited article or the reply is blocked | A quoted step can be accurate yet not apply to the customer's situation |
| Stale documentation | Replies citing an article not reviewed within 180 days (configurable) are blocked | Depends on `last_reviewed_days_ago` being maintained; all 29 articles are currently at 0 days |
| Provider outage or throttling | The application does not call an external model provider | Local runtime, filesystem, or process failures still require operational handling |
| Processing failure on one ticket | Any exception becomes a logged escalation; batch runs continue | A decision-log failure is reported as unlogged rather than prevented |
| Unequal response quality | Metrics report automation where it was expected, citation quality, and small-sample warnings by tier, region, and fluency | Development-set gaps of 7.8-10.0 points exceed the 5-point target; see below |
| Billing dispute or unapproved commitment | Billing disputes escalate; checks for refund, "fixed on our side", fix-date, and guarantee language | The prototype is not a complete contractual-language classifier |
| Unresolved issue returns | A repeat contact on the same issue within seven days escalates with links to the earlier ticket | History is in memory only and resets on restart |

## Decision records

Every processed ticket receives a SQLite record with a decision ID, UTC timestamp, ticket ID,
privacy-reduced input summary, classifier name/version, prediction, confidence, alternatives,
source passages, applied threshold, action, human-readable reason, guardrail results, prompt version,
and requirement IDs. `decisions_logged` is emitted in the run metrics and is expected to equal
`tickets_processed`.

## Kill switch

Creating `storage\AUTO_RESPONSE_DISABLED` immediately causes new auto-eligible tickets to be
escalated, without restarting the process or deploying code. `GET /health` reports whether the
marker is active. Set `KILL_SWITCH_PATH` to use a protected, operator-managed path. The authorized
operator should be the named support/on-call lead; that person must be identified before any live
deployment. Tickets already returned to a caller cannot be recalled by this prototype.

To re-enable responses, the authorized operator removes the marker only after incident review and
approval. Test the switch by creating the file, submitting a known answerable ticket, verifying the
escalation and its log entry, then removing the file.

## Two-a.m. incident procedure

| Step | Action | Responsible role | Target time |
|---|---|---|---:|
| Detect | Review an alert, customer report, anomalous decision log, or guardrail activation. Record the time and affected ticket IDs. | On-call support lead | 5 minutes |
| Contain | Create the kill-switch file and confirm `/health` reports `automatic_responses_disabled: true`. Route new tickets to humans. | On-call support lead | 5 minutes |
| Assess | Inspect the relevant decision rows, cited article IDs, guardrail results, and output; preserve the records. Do not copy secrets into incident notes. | Support lead with engineering | 15 minutes |
| Notify | Notify the head of support and affected customer contacts using the existing incident process; state what is known and unknown. | Head of support | 30 minutes |
| Remediate | Correct the source article, routing rule, or guardrail; add a regression test. Keep automatic answers disabled until reviewed. | Engineering owner | Before re-enable |
| Review | Re-run tests and validation, check decision coverage, document impact and approval, then remove the kill-switch file. | Head of support and engineering owner | Before re-enable |

The named individuals, notification channel, and escalation contact details are operational
placeholders: CloudServe must assign them before any production use.

## Fairness snapshot

Raw automation rates mislead because segments have different intent mixes, so the harness also
reports automation among tickets where automation was expected. On the 500 development tickets
(in-sample), that rate was 85.3% for fluent and 77.5% for non-fluent customers, a 7.8-point gap;
by tier it ranged from 80.2% (business) to 90.2% (enterprise); by region from 76.9% (Latin America)
to 85.9% (Asia-Pacific). All three gaps exceed the 5-point governance target. Citation quality of
the replies that were sent was similar across groups (94.9% fluent, 95.2% non-fluent). The gap is
driven by deliberate escalations (data residency and high-escalation intents), so affected
customers reach a human with context rather than receiving worse answers, but they wait longer.

On validation the segments are too small to conclude anything (19 non-fluent, 7 Latin America,
8 enterprise tickets). Before launch, CloudServe should measure these gaps on live traffic and
decide whether the escalation policy should be relaxed for well-documented residency questions.
Full figures: `evaluation\results\development_2026-11-28\metrics.json` and
[evaluation_findings.md](evaluation_findings.md).

## Monitoring

`GET /metrics` exposes tickets by channel and outcome, guardrail blocks by type, processing errors,
repeat contacts, latency and confidence histograms, and kill-switch state. A Prometheus scrape
configuration and Grafana dashboard are in `monitoring\`. A rise in guardrail blocks, processing
errors or low-confidence predictions is the detection signal for step one of the incident procedure.

## Evaluation limitations

Two human reviewers independently assessed all 52 validation auto-answers (29-30 November 2026):
0% contained an unsupported claim, both rated 73% as fully answering the question, and the
satisfaction proxy was 3.75 out of 5, below the 4.0 target. Two dependency-resolution tickets
received the wrong article (see `evaluation_findings.md`). An automated check against the 200
senior-agent reference answers found 0 forbidden claims in 152 matching auto-answers and 78.8%
coverage of required terms. The batch harness
measures local processing latency, not customer first-response time. The validation set is available
for development; it is not the hidden assessment set. The hidden set was not present in the
supplied pack and has not been run here.
