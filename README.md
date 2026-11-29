# CloudServe Support Triage

An offline, deterministic prototype for handling CloudServe support tickets. It normalizes tickets
from four channels, classifies intent and urgency, retrieves passages from the supplied knowledge
base, and decides whether a ticket can be answered automatically. Automatic replies quote the
cited article's resolution steps verbatim. Everything else escalates to a human with a summary, the
relevant articles, what the system was unsure about, and a suggested reply. Guardrails run on every
outbound reply, and every decision is recorded in SQLite.

![Processing chain and cross-cutting concerns](docs/architecture.png)
The discovery evidence points to a documentation findability and escalation-context problem, not
simply a need for a chatbot. The five interview transcripts describe agents re-creating known
answers, weak internal search, and escalations without useful context. The development dataset
contains 500 tickets; 357 (71.4%) are labeled answerable from documentation, and 120 (24.0%) are
non-fluent. See [docs/discovery_evidence.md](docs/discovery_evidence.md) for source counts,
[docs/architecture.md](docs/architecture.md) for traceability,
[docs/evaluation_findings.md](docs/evaluation_findings.md) for measured results, and
[docs/governance.md](docs/governance.md) for controls and incident response.

## Requirements

- Python 3.10 or later
- No third-party packages, model API key, network connection, or paid service

## Quick start

There is no installation step. From the repository root, in any terminal:

```powershell
python --version                      # must report 3.10 or later
python -m unittest discover -s tests -v
python -m evaluation.harness --input data\validation_tickets.json --output evaluation\results\validation
python -m src.api                     # then open http://127.0.0.1:8000
```

On macOS or Linux use `/` instead of `\` in paths. `requirements.txt` is intentionally empty of
packages so a clean checkout runs without `pip install`.

The classifier is a small multinomial Naive Bayes model trained on the supplied development
tickets. Retrieval uses deterministic TF-IDF-style lexical matching over the supplied articles.
Replies quote only text from the cited article. This is intentionally conservative and is not
approved for unsupervised production use.

## Run an evaluation

From the project root:

```powershell
python -m evaluation.harness --input data\validation_tickets.json --output evaluation\results\validation
```

The harness takes any JSON-list input file using the documented ticket schema, with or without a
UTF-8 byte-order mark. A ticket that fails to process becomes a logged escalation; the run never
stops early. The output directory contains:

- `ticket_results.json` — one outcome per input ticket, including escalation context.
- `metrics.json` — business, technical and governance metrics.
- `decisions.sqlite3` — persistent decision records; decision count must equal input count.

Optional arguments:

| Argument | Default | Purpose |
|---|---|---|
| `--docs` | `data\documentation.json` | Knowledge-base corpus |
| `--training-data` | `data\development_tickets.json` | Tickets used to train the classifiers and routing policy |
| `--ground-truth` | `data\ground_truth_responses.json` | Expert answers used for the must-mention and must-not-claim check |
| `--threshold` | `0.80` | Minimum calibrated intent confidence for automation |
| `--max-intent-escalation-rate` | `0.40` | Intents whose historical escalation rate exceeds this are escalated |
| `--max-doc-age-days` | `180` | Block replies citing articles not reviewed within this many days |

The program does not use target-ticket labels to make decisions; labels are read only after
processing to calculate metrics. Report validation results as validation, not as the hidden set.

## Reproduce the routing-policy choice

```powershell
python -m evaluation.select_routing_policy --training-data data\development_tickets.json --output evaluation\results\routing_policy_selection.json
```

This runs 5-fold cross-validation on the development tickets, grouped so that identical ticket
texts never appear on both sides of a fold, and prints the automation and error trade-off for each
candidate limit. The default weights a wrong automatic answer three times as heavily as a missed
automation; change this with `--wrong-auto-cost` and `--missed-auto-cost`.

## Run the API

```powershell
python -m src.api
```

The service listens on `http://127.0.0.1:8000`. Open that address in a browser for the demo page:
pick a sample ticket (documented question, security incident, high-escalation intent, prompt
injection, vague request) or write your own, then see the decision, the reply or agent hand-off,
the guardrail checks and the live decision log.

- `POST /process` accepts one ticket JSON object and returns the decision.
- `GET /health` reports readiness, the decision count and whether the kill switch is active.
- `GET /decisions?limit=20` returns the most recent logged decisions.
- `GET /metrics` exposes Prometheus metrics.

The server binds to `127.0.0.1` only; set `HOST=0.0.0.0` to make it reachable from other machines.
Environment variables `PORT`, `DECISION_DB`, `CONFIDENCE_THRESHOLD`, `RETRIEVAL_MIN_SCORE`,
`MAX_INTENT_ESCALATION_RATE`, `MAX_DOC_AGE_DAYS`, `KILL_SWITCH_PATH`, `DOCUMENTATION_PATH` and
`TRAINING_DATA_PATH` override the defaults listed in [.env.example](.env.example). The application
does not load `.env` automatically; set the variables in the shell that launches it.

## Monitoring

With the API running, point Prometheus at it using [monitoring/prometheus.yml](monitoring/prometheus.yml)
and import [monitoring/grafana_dashboard.json](monitoring/grafana_dashboard.json) into Grafana. The
dashboard shows tickets per hour by outcome and channel, the share answered automatically,
processing latency at p50 and p95, guardrail blocks by type, the confidence distribution, processing
errors, repeat contacts and kill-switch state. Prometheus and Grafana are separate free downloads
and are not required to run or evaluate the system.

## Run tests

```powershell
python -m unittest discover -s tests -v
```

Tests use temporary databases and do not call a model provider.

## Safety and known limits

- Security incidents, compliance requests, feature requests, unclear tickets and data-residency
  questions always escalate, as do billing disputes, tickets containing a likely live credential,
  and a repeat contact from the same customer about the same issue within seven days.
- Intents whose historical escalation rate exceeds the routing limit (currently database issues,
  performance degradation and configuration help) escalate with a suggested reply for the agent.
- A reply is only sent when confidence clears the threshold and a relevant article is found. Every
  quoted step must appear verbatim in the cited article, or the reply is blocked.
- Outbound replies are also blocked for likely private data, unauthorized commitments (including
  the claims every expert reference answer forbids), low confidence, or a stale cited article.
- The runtime kill switch is the file `storage\AUTO_RESPONSE_DISABLED`. Creating it immediately
  disables subsequent automated replies without restarting the service; tickets escalate instead.
  Remove it only after an incident review. Set `KILL_SWITCH_PATH` to relocate the marker.
- Customer text is untrusted. Common prompt-injection phrases block the ticket and escalate it.
- Repeat-contact history is held in memory and resets when the process restarts.
- Urgency predictions are unreliable (40% on validation) and are shown to agents as a hint only.
- Response-time measurements are local processing latency, not customer first-reply time.
  Satisfaction and hallucination rate were measured by a two-person human review of 52 answers
  (see `docs/evaluation_findings.md`), not inferred from labels.

## Repository layout

| Path | Contents |
|---|---|
| `src/` | Ingest, classify, retrieve, route, generate, guardrails, decision log, monitoring, API and demo page |
| `evaluation/` | Batch harness, routing-policy selection script, and dated results |
| `tests/` | Unit and integration tests |
| `prompts/` | Versioned prompt and policy register |
| `docs/` | Discovery evidence, architecture and traceability, evaluation findings, governance |
| `data/` | The supplied ticket, documentation and reference-answer files (under 1 MB in total) |
| `monitoring/` | Prometheus scrape configuration and Grafana dashboard |
| `.github/workflows/` | Continuous integration running the test suite |

## Project data

`data/` holds the four JSON files supplied with the capstone pack: 500 development tickets, 80
validation tickets, 29 knowledge-base articles and 200 senior-agent reference answers. The ticket
data is fictional and contains no real customer information. Field definitions are in the capstone
pack's `Dataset_Guide.docx`. The development run's per-ticket output is not committed because it is
regenerated by the harness; its `metrics.json` is kept under `evaluation/results/`.

## Attribution

The support corpus, tickets, interview transcripts and reference responses are supplied capstone
materials. Application and evaluation code in this workspace was developed with AI assistance and
must be declared in the final submission as required by the project instructions.
