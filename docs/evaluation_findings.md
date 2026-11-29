# Evaluation findings (2026-11-28)

All figures come from the committed outputs under `evaluation\results\`. Validation figures are
from the 80-ticket validation file, not the hidden assessment set, which was not supplied.
Development figures are in-sample for the classifiers and the routing policy, so they are
optimistic; the cross-validated figures are the fairer estimate of unseen performance.

## 1. The system was answering too readily; routing is now set from data

The first version auto-answered every non-protected intent that cleared the confidence threshold.
On validation, 15 tickets were auto-answered when the label expected a human, against 3 the other
way. The 0.80 confidence threshold could not fix this: nearly every prediction is above 0.99, so
moving it barely changes which tickets are answered.

Investigation showed why. Among non-protected intents, 87 of 102 expected escalations are tickets
labeled "not answerable from documentation", and the label is noisy: 30 of 285 distinct ticket
texts carry both routes, and near-identical wordings are often labeled differently. A text-based
escalation classifier reduced wrong answers by almost nothing in cross-validation (about 52 at
every threshold).

What does separate the cases is intent. Some intents need a human most of the time in the
development data (database issues 61%, performance degradation 56%, configuration help 42%). The
router now learns each intent's escalation rate from the training tickets and escalates intents
above a limit. The limit was chosen by grouped 5-fold cross-validation
(`evaluation\select_routing_policy.py`), weighting a wrong automatic answer three times a missed
one, following Marcus's statement that he would rather the system said nothing than something
wrong. The same limit wins at a 2:1 weighting.

Table 1. Cross-validated routing trade-off on 500 development tickets.

| Limit | Automation | Wrong auto-answers | Missed automations | Routing accuracy |
|---:|---:|---:|---:|---:|
| 1.00 (no policy) | 77.0% | 95 | 21 | 76.8% |
| 0.50 | 67.2% | 66 | 41 | 78.6% |
| **0.40 (selected)** | **63.8%** | **59** | **51** | **78.0%** |
| 0.30 | 52.4% | 48 | 97 | 71.0% |
| 0.20 | 31.6% | 23 | 176 | 60.2% |

Table 2. Effect on the validation set.

| Measure | Before | After |
|---|---:|---:|
| Answered automatically | 60 (75.0%) | 52 (65.0%) |
| Wrong auto-answers | 15 | 11 |
| Missed automations | 3 | 7 |
| Routing accuracy | 77.5% | 77.5% |
| Protected-intent auto-answers | 0 | 0 |

Routing accuracy is unchanged; the gain is in which way the errors fall. Automation stays above
the 60% first-contact target. The remaining wrong answers are largely label noise that no input
feature distinguishes, so further reduction costs automation steeply (Table 1).

## 2. Intent accuracy holds up when overlap is removed

45 of the 80 validation tickets have text identical to a development ticket. Intent accuracy on the
35 unseen texts is still 100%, and grouped cross-validation on the development set, where identical
texts never cross folds, gives 99.8%. The ticket wording in this dataset is highly templated, so
intent classification is genuinely easy here; whether that holds on real customer text is unknown.

## 3. Urgency cannot be learned from these labels

Urgency accuracy is 40% on validation. 84 of 378 distinct ticket texts (across development and
validation) carry conflicting urgency labels, and adding channel, tier, region or fluency did not
raise accuracy above 42.5%. Urgency is now shown to agents as a hint marked unreliable and is not
used for routing.

## 4. Replies and escalations

Replies now quote the cited article's numbered resolution steps and notes, without markdown, and a
grounding check blocks any reply whose quoted steps do not appear verbatim in the article.
Escalations carry a summary, the intents considered, the reason, the intent's historical escalation
rate, up to three relevant articles, and a suggested reply when the article matches the predicted
intent (19 of 28 validation escalations; none for vague tickets).

Against the 200 senior-agent reference answers (development tickets only), the 152 matching
auto-answers made 0 forbidden claims, and the 59 that have required terms covered 78.8% of them on
average. This is a keyword proxy; the human review below is the primary measure.

### Human review of the 52 validation auto-answers

Two reviewers (Jay Kumar and Aditya Patil) independently assessed all 52 automatic answers from the
final validation run on the night of 29-30 November 2026. They saw the ticket, the reply as sent and
the full cited article, but not the system's labels or confidence.

| Measure | Reviewer A | Reviewer B | Agreement |
|---|---:|---:|---|
| Unsupported claim (hallucination rate) | 0.0% | 0.0% | 100%; kappa undefined |
| Answers the question: yes / partly / no | 78.8 / 17.3 / 3.8% | 86.5 / 9.6 / 3.8% | 80.8%; kappa 0.36 |
| Satisfaction proxy (1-5) | 3.73 | 3.77 | 98.1% within one point |

Both reviewers rated 38 of 52 answers (73%) as fully answering the question. Both rated VAL-0028 and
VAL-0080 as not answering it: these dependency-resolution build failures received the health-check
article (DOC-DEPLOY-001). Without the intent query hints added during the build, both cite the
dependency-resolution article (DOC-DEPLOY-003); the hints were tuned towards the expected-article
label, which raised citation accuracy but worsened these answers. The satisfaction proxy (3.75) is
below the 4.0 target and comes from reviewers, not customers. Ten disagreements await consensus;
figures are the independent scores.

## 5. Fairness: compare like with like

Raw automation rates differ by segment partly because segments have different intent mixes. The
harness now also reports automation among tickets where automation was expected, and warns on
segments under 20 tickets.

Table 3. Automation where it was expected, development set (500 tickets).

| Segment | Tickets | Automated when expected | Citation quality |
|---|---:|---:|---:|
| Fluent | 380 | 85.3% | 94.9% |
| Non-fluent | 120 | 77.5% | 95.2% |
| Enterprise | 83 | 90.2% | 97.8% |
| Business | 164 | 80.2% | 90.6% |
| Standard | 253 | 83.1% | 96.9% |
| Latin America | 60 | 76.9% | 96.7% |
| Asia-Pacific | 119 | 85.9% | 94.6% |

The gaps (7.8 points by fluency, 10.0 by tier, 9.0 by region) exceed the 5-point governance target.
Quality of the answers that were sent is similar across groups; the gap is in how often an answer
is sent. Non-fluent tickets are missed mainly by deliberate escalations (data residency and the
high-escalation intents), not by worse language handling. Those customers still reach a human
with full context, but they wait longer. On validation the segments are too small to conclude
anything (non-fluent 19 tickets, Latin America 7, enterprise 8).

## 6. Repeat contacts

The historical repeat-contact rate is 21.6% (development) and 21.3% (validation). Those labels
record whether a follow-up happened later, which the system cannot observe offline. Same-customer,
same-intent detection within seven days finds 1 repeat in each set (validation VAL-0014 repeating
VAL-0012). Showing a reduction requires live follow-up data.

## The figures above should be treated with caution because

the validation set is small and overlaps heavily with the development text; the development
figures are in-sample; routing labels are noisy; the human review covered 52 answers with only fair
agreement on answer fit, and satisfaction was judged by reviewers rather than customers;
latency is local processing time rather than customer first-reply time; and the hidden assessment
set has not been run.
