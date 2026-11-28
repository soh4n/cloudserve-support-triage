# Discovery evidence from the supplied data

This is a factual summary of counts computed from `data\development_tickets.json` (500
records) alongside the stakeholder transcripts in
the supplied `Stakeholder_Interviews.docx` (capstone pack, not part of this repository). It records the evidence, not a final problem statement.
Percentages below are calculated on the development sample; they are not population estimates.

## Ticket mix and historical outcomes

| Measure | Development sample |
|---|---:|
| Email | 212 (42.4%) |
| Chat | 155 (31.0%) |
| Documentation comments | 78 (15.6%) |
| Community forum | 55 (11.0%) |
| Answerable from supplied documentation | 357 (71.4%) |
| Expected automatic route | 311 (62.2%) |
| Marked must not auto-respond | 87 (17.4%) |
| Historical first-contact resolution | 219 (43.8%) |
| Historical escalation | 281 (56.2%) |
| Repeat contacts | 108 (21.6%) |
| Mean historical satisfaction rating | 2.972 / 5 |

Most frequent intent labels were data export (29), data residency (29), rollback request (28),
deployment failure (27), and compliance request, SSO configuration, security incident, and
database issue (26 each). When a subject is blank, the ticket body's first 60 characters were used
as its text key. The most frequent resulting keys included "Please add per-project spend caps"
(12), "Connecting our CI pipeline" (11), and "Pagination returns duplicates" and "Build fails in
the pipeline" (9 each).

## Segment facts relevant to the interviews

| Segment | Tickets | Historical first-contact resolution | Historical CSAT | Historical escalation | Answerable from docs |
|---|---:|---:|---:|---:|---:|
| Fluent English | 380 | 43.2% | 2.950 | 56.8% | 71.1% |
| Non-fluent English | 120 | 45.8% | 3.042 | 54.2% | 72.5% |
| Enterprise | 83 | 37.3% | 3.048 | 62.7% | 71.1% |
| Business | 164 | 48.2% | 2.915 | 51.8% | 75.0% |
| Standard | 253 | 43.1% | 2.984 | 56.9% | 69.2% |

The sample does not support Sofia's claim that non-fluent tickets have worse historical outcomes:
the measured outcomes are slightly better in this sample. That does not establish that the group
has equal service quality; sample composition and the available labels limit what can be inferred.
The validation run separately measures the prototype's outcomes by fluency and region.

Documentation-comment tickets have a 34.6% historical first-contact resolution rate, a 65.4%
escalation rate, and a 33.3% repeat-contact rate. In the same channel, 61.5% are labeled answerable
from supplied documentation.

## Interview evidence to verify against those counts

- Marcus prioritizes first-contact resolution and says wrong automated answers and additional agent
  work would constitute failure.
- Sofia estimates that roughly seven in ten questions are familiar, but says finding and writing
  the answer consumes time; she distinguishes weak search from weak documentation.
- Daniel says escalations often lack a summary and notes what Tier 1 already tried.
- Ines reports 29 reviewed knowledge-base articles and says internal search relies on exact terms.
- Ravi says customers search the documentation while waiting and wants automated drafts identified
  as automated, with a cited source.

## Data caveats

- The measured historical CSAT mean in this 500-ticket sample is 2.972, whereas the project brief
  gives a company baseline of 3.2. These are different sources and should not be silently treated
  as equivalent.
- The `history` fields describe previous human handling, not outcomes caused by this prototype.
- `resolution_time_minutes` is not a recorded first-response time and is not used as one.
- The dataset guide says the documentation covers eight categories, but `documentation.json`
  contains ten category values. Counts and retrieval use the actual JSON file.
- Support effort per ticket is not directly present in the ticket schema; resolution duration must
  not be represented as agent labor time.
