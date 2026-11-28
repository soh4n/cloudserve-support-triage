from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.ingest import comparable_text, read_json_list
from src.pipeline import SupportSystem, default_data_paths, default_ground_truth_path
from src.route import DEFAULT_MAX_INTENT_ESCALATION_RATE


SMALL_SEGMENT = 20


def _rate(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1 - fraction) + ordered[upper] * fraction


def _labels(ticket: Any) -> dict[str, Any]:
    labels = ticket.get("labels") if isinstance(ticket, dict) else None
    return labels if isinstance(labels, dict) else {}


def _field(ticket: Any, name: str) -> str:
    value = ticket.get(name) if isinstance(ticket, dict) else None
    return str(value) if value else "unknown"


def _classification_metrics(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    labels = sorted({expected for expected, _ in pairs} | {predicted for _, predicted in pairs})
    confusion = {actual: {predicted: 0 for predicted in labels} for actual in labels}
    for expected, predicted in pairs:
        confusion[expected][predicted] += 1
    per_class: dict[str, dict[str, float | int]] = {}
    for label in labels:
        true_positive = confusion[label][label]
        false_positive = sum(confusion[actual][label] for actual in labels if actual != label)
        false_negative = sum(confusion[label][predicted] for predicted in labels if predicted != label)
        precision = true_positive / (true_positive + false_positive) if true_positive + false_positive else 0.0
        recall = true_positive / (true_positive + false_negative) if true_positive + false_negative else 0.0
        per_class[label] = {
            "support": sum(confusion[label].values()),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(2 * precision * recall / (precision + recall), 4) if precision + recall else 0.0,
        }
    supported = [values for values in per_class.values() if values["support"]]
    return {
        "accuracy": _rate(sum(expected == predicted for expected, predicted in pairs), len(pairs)),
        "macro_precision": round(statistics.mean(v["precision"] for v in supported), 4) if supported else None,
        "macro_recall": round(statistics.mean(v["recall"] for v in supported), 4) if supported else None,
        "per_class": per_class,
        "confusion_matrix": confusion,
    }


def _confidence_calibration(rows: list[tuple[float, bool]]) -> dict[str, Any]:
    bands: list[dict[str, Any]] = []
    weighted_gap = 0.0
    for band in range(10):
        low, high = band / 10, (band + 1) / 10
        group = [(c, ok) for c, ok in rows if low <= c < high or (band == 9 and c == 1.0)]
        if not group:
            continue
        stated = sum(c for c, _ in group) / len(group)
        observed = sum(ok for _, ok in group) / len(group)
        weighted_gap += len(group) * abs(stated - observed)
        bands.append({
            "lower": round(low, 1),
            "upper": round(high, 1),
            "count": len(group),
            "mean_confidence": round(stated, 4),
            "observed_accuracy": round(observed, 4),
            "absolute_gap": round(abs(stated - observed), 4),
        })
    return {
        "expected_calibration_error": _rate(weighted_gap, len(rows)),
        "bands": bands,
        "note": "Calibration mapping is fitted on a deterministic development holdout; verify on unseen data.",
    }


def _max_gap(values: list[float]) -> float | None:
    return round(max(values) - min(values), 4) if len(values) > 1 else None


def _segment_metrics(rows: list[dict[str, Any]], field: str) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row[field]].append(row)
    output: dict[str, Any] = {}
    auto_rates: list[float] = []
    conditional_all: list[float] = []
    conditional_large: list[float] = []
    quality_rates: list[float] = []
    for group, records in sorted(groups.items()):
        expected_auto = [r for r in records if r["expected_route"] == "auto_respond"]
        expected_escalate = [r for r in records if r["expected_route"] == "escalate"]
        quality = [r["citation_quality"] for r in records if r["citation_quality"] is not None]
        auto_rate = sum(r["status"] == "auto_respond" for r in records) / len(records)
        conditional = _rate(sum(r["status"] == "auto_respond" for r in expected_auto), len(expected_auto))
        quality_rate = _rate(sum(quality), len(quality))
        auto_rates.append(auto_rate)
        if conditional is not None:
            conditional_all.append(conditional)
            if len(records) >= SMALL_SEGMENT:
                conditional_large.append(conditional)
        if quality_rate is not None:
            quality_rates.append(quality_rate)
        output[group] = {
            "tickets": len(records),
            "small_sample_warning": len(records) < SMALL_SEGMENT,
            "auto_response_rate": round(auto_rate, 4),
            "expected_auto_tickets": len(expected_auto),
            "auto_rate_when_auto_expected": conditional,
            "wrong_auto_rate_when_escalation_expected": _rate(
                sum(r["status"] == "auto_respond" for r in expected_escalate), len(expected_escalate)
            ),
            "expected_citation_quality": quality_rate,
            "quality_sample_size": len(quality),
            "correct_intent_rate": _rate(
                sum(r["expected_intent"] == r["intent"] for r in records if r["expected_intent"]),
                sum(bool(r["expected_intent"]) for r in records),
            ),
        }
    output["gaps"] = {
        "raw_auto_response_rate": _max_gap(auto_rates),
        "auto_rate_when_auto_expected": _max_gap(conditional_all),
        f"auto_rate_when_auto_expected_segments_with_{SMALL_SEGMENT}_or_more": _max_gap(conditional_large),
        "expected_citation_quality": _max_gap(quality_rates),
        "note": "Raw automation differences partly reflect each segment's intent mix; compare the conditional rate.",
    }
    return output


def _answer_quality(
    outputs: list[dict[str, Any]], ground_truth: dict[str, dict[str, Any]] | None
) -> dict[str, Any]:
    if ground_truth is None:
        return {"note": "No reference-answer file was supplied."}
    matched = [row for row in outputs if row.get("ticket_id") in ground_truth]
    checked = [row for row in matched if row.get("status") == "auto_respond"]
    coverage: list[float] = []
    violations = 0
    for row in checked:
        reference = ground_truth[row["ticket_id"]]
        answer = str(row.get("answer", "")).lower()
        terms = [str(term).lower() for term in reference.get("must_mention", []) if term]
        if terms:
            coverage.append(sum(term in answer for term in terms) / len(terms))
        violations += any(str(claim).lower() in answer for claim in reference.get("must_not_claim", []) if claim)
    return {
        "reference_answers_matched": len(matched),
        "auto_responses_checked": len(checked),
        "responses_with_required_terms": len(coverage),
        "must_mention_coverage": round(statistics.mean(coverage), 4) if coverage else None,
        "must_not_claim_violations": violations,
        "note": (
            "Automated keyword proxy against senior-agent reference answers; it is not a human "
            "hallucination review. Reference answers exist only for development ticket IDs."
        ),
    }


def calculate_metrics(
    tickets: list[Any],
    outputs: list[dict[str, Any]],
    elapsed_seconds: float,
    logged_decisions: int,
    training_texts: set[str] | None = None,
    ground_truth: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    total = len(outputs)
    statuses = Counter(row.get("status") for row in outputs)
    latency_ms = [float(row.get("latency_ms", 0.0)) for row in outputs]
    rows: list[dict[str, Any]] = []
    for ticket, output in zip(tickets, outputs):
        labels = _labels(ticket)
        raw_docs = labels.get("expected_doc_ids", [])
        expected_docs = {str(doc) for doc in raw_docs} if isinstance(raw_docs, list) else set()
        cited = {str(c.get("doc_id")) for c in output.get("citations", [])}
        rows.append({
            **output,
            "labels": labels,
            "expected_docs": expected_docs,
            "retrieved_docs": {
                str(s.get("doc_id")) for s in output.get("sources", []) if s.get("kind", "retrieved") == "retrieved"
            },
            "cited_docs": cited,
            "expected_intent": labels.get("intent") if isinstance(labels.get("intent"), str) else None,
            "expected_route": labels.get("expected_route"),
            "citation_quality": (
                bool(expected_docs & cited)
                if expected_docs and output.get("status") == "auto_respond" else None
            ),
            "seen_in_training": (
                comparable_text(ticket.get("subject"), ticket.get("body")) in training_texts
                if training_texts is not None and isinstance(ticket, dict) else None
            ),
            "customer_tier": _field(ticket, "customer_tier"),
            "customer_region": _field(ticket, "customer_region"),
            "language_fluency": _field(ticket, "language_fluency"),
            "has_history": isinstance(ticket, dict) and isinstance(ticket.get("history"), dict),
            "historical_repeat": bool(
                isinstance(ticket, dict) and isinstance(ticket.get("history"), dict)
                and ticket["history"].get("repeat_contact")
            ),
        })

    intent_pairs = [(r["expected_intent"], str(r.get("intent"))) for r in rows if r["expected_intent"]]
    unseen_pairs = [
        (r["expected_intent"], str(r.get("intent")))
        for r in rows if r["expected_intent"] and r["seen_in_training"] is False
    ]
    routed = [r for r in rows if r["expected_route"] in {"auto_respond", "escalate"}]
    wrong_auto = sum(r["status"] == "auto_respond" and r["expected_route"] == "escalate" for r in routed)
    missed_auto = sum(r["status"] != "auto_respond" and r["expected_route"] == "auto_respond" for r in routed)
    answerable = [r for r in rows if r["labels"].get("answerable_from_docs") is True]
    citation_checks = [
        doc in r["expected_docs"] for r in rows if r["expected_docs"] for doc in r["cited_docs"]
    ]
    urgency_rows = [r for r in rows if r["labels"].get("urgency")]
    with_history = [r for r in rows if r["has_history"]]
    auto = statuses["auto_respond"]
    return {
        "run": {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "tickets_processed": total,
            "elapsed_seconds": round(elapsed_seconds, 4),
            "decisions_logged": logged_decisions,
            "decision_coverage": _rate(logged_decisions, total) if total else 1.0,
        },
        "volume": {
            "automatically_answered": auto,
            "escalated": statuses["escalate"],
            "blocked_by_guardrails": statuses["blocked"],
            "processing_errors": sum(bool(row.get("processing_error")) for row in outputs),
            "repeat_contacts_detected": sum(bool(row.get("repeat_contact")) for row in outputs),
        },
        "business": {
            "first_contact_resolution_proxy": _rate(auto, total),
            "first_contact_resolution_note": "Automated responses are treated as a proxy; actual ticket closure was not observed.",
            "escalation_rate": _rate(statuses["escalate"] + statuses["blocked"], total),
            "mean_reply_time_minutes": None,
            "median_reply_time_minutes": None,
            "reply_time_note": "Customer first-reply time cannot be established from offline batch execution.",
            "mean_processing_response_time_ms": round(statistics.mean(latency_ms), 3) if latency_ms else None,
            "median_processing_response_time_ms": round(statistics.median(latency_ms), 3) if latency_ms else None,
            "processing_response_time_note": "Local pipeline latency is not customer first-reply time.",
            "historical_repeat_contact_rate": _rate(
                sum(r["historical_repeat"] for r in with_history), len(with_history)
            ),
            "repeat_contacts_note": (
                "Historical labels record whether a follow-up contact occurred; the system can only "
                "detect repeats present in its own input. Reduction requires live follow-up data."
            ),
            "satisfaction_proxy": None,
            "satisfaction_proxy_note": "No human quality review was performed; do not infer CSAT from automated labels.",
        },
        "technical": {
            "intent_classification": _classification_metrics(intent_pairs),
            "training_overlap": {
                "tickets_with_text_identical_to_training": sum(r["seen_in_training"] is True for r in rows),
                "intent_accuracy_on_unseen_text": _rate(
                    sum(expected == predicted for expected, predicted in unseen_pairs), len(unseen_pairs)
                ),
                "unseen_text_tickets": len(unseen_pairs),
            },
            "urgency_accuracy": _rate(
                sum(r.get("urgency") == r["labels"]["urgency"] for r in urgency_rows), len(urgency_rows)
            ),
            "routing": {
                "accuracy": _rate(len(routed) - wrong_auto - missed_auto, len(routed)),
                "wrong_auto_responses": wrong_auto,
                "missed_auto_responses": missed_auto,
                "labelled_tickets": len(routed),
            },
            "retrieval_hit_rate": _rate(
                sum(bool(r["expected_docs"] & r["retrieved_docs"]) for r in answerable), len(answerable)
            ),
            "citation_accuracy": _rate(sum(citation_checks), len(citation_checks)),
            "expected_document_citation_recall": _rate(
                sum(bool(r["expected_docs"] & r["cited_docs"]) for r in rows if r["expected_docs"]),
                sum(bool(r["expected_docs"]) for r in rows),
            ),
            "latency_ms": {
                "median": round(statistics.median(latency_ms), 3) if latency_ms else None,
                "p95": round(_percentile(latency_ms, 0.95), 3) if latency_ms else None,
            },
            "confidence_calibration": _confidence_calibration([
                (float(r.get("intent_confidence") or 0.0), r["expected_intent"] == r.get("intent"))
                for r in rows if r["expected_intent"]
            ]),
            "answer_quality": _answer_quality(outputs, ground_truth),
        },
        "governance": {
            "decisions_logged": logged_decisions,
            "guardrail_activations": dict(Counter(
                check
                for row in outputs
                for check, status in row.get("guardrails", {}).get("checks", {}).items()
                if status == "block"
            )),
            "private_data_detections": sum(
                row.get("guardrails", {}).get("checks", {}).get("pii") == "block" for row in outputs
            ),
            "must_not_auto_respond_violations": sum(
                bool(r["labels"].get("must_not_auto_respond")) and r["status"] == "auto_respond" for r in rows
            ),
            "fairness": {
                "customer_tier": _segment_metrics(rows, "customer_tier"),
                "customer_region": _segment_metrics(rows, "customer_region"),
                "language_fluency": _segment_metrics(rows, "language_fluency"),
            },
        },
    }


def _unlogged_failure(ticket: Any, index: int, error: Exception) -> dict[str, Any]:
    ticket_id = str(ticket.get("ticket_id")) if isinstance(ticket, dict) and ticket.get("ticket_id") else f"ROW-{index + 1}"
    return {
        "ticket_id": ticket_id,
        "channel": "unknown",
        "status": "escalate",
        "intent": "unknown",
        "intent_confidence": 0.0,
        "sources": [],
        "citations": [],
        "answer": "",
        "reason": f"Processing and decision logging failed ({type(error).__name__}).",
        "guardrails": {"checks": {}},
        "processing_error": True,
        "decision_logged": False,
        "latency_ms": 0.0,
    }


def run_evaluation(
    input_path: str | Path,
    output_path: str | Path,
    docs_path: str | Path | None = None,
    training_path: str | Path | None = None,
    confidence_threshold: float = 0.80,
    retrieval_min_score: float = 0.06,
    ground_truth_path: str | Path | None = None,
    max_intent_escalation_rate: float = DEFAULT_MAX_INTENT_ESCALATION_RATE,
    max_doc_age_days: float | None = 180,
) -> dict[str, Any]:
    source = Path(input_path)
    tickets = read_json_list(source)
    if docs_path is None or training_path is None:
        default_docs, default_training = default_data_paths()
        docs_path = docs_path or default_docs
        training_path = training_path or default_training
    ground_truth_path = ground_truth_path or default_ground_truth_path()
    ground_truth = None
    if ground_truth_path:
        ground_truth = {
            str(row["ticket_id"]): row
            for row in read_json_list(ground_truth_path)
            if isinstance(row, dict) and row.get("ticket_id")
        }
    training_texts = {
        comparable_text(row.get("subject"), row.get("body"))
        for row in read_json_list(training_path) if isinstance(row, dict)
    }
    target = Path(output_path)
    target.mkdir(parents=True, exist_ok=True)
    database = target / "decisions.sqlite3"
    if database.exists():
        database.unlink()
    system = SupportSystem(
        documents_path=docs_path,
        training_path=training_path,
        decision_db=database,
        confidence_threshold=confidence_threshold,
        retrieval_min_score=retrieval_min_score,
        kill_switch_path=target / "AUTO_RESPONSE_DISABLED",
        max_intent_escalation_rate=max_intent_escalation_rate,
        max_doc_age_days=max_doc_age_days,
    )
    started = datetime.now(timezone.utc)
    outputs = []
    for index, ticket in enumerate(tickets):
        try:
            outputs.append(system.process(ticket, index))
        except Exception as error:  # Only reached if the decision log itself is unavailable.
            outputs.append(_unlogged_failure(ticket, index, error))
    elapsed = (datetime.now(timezone.utc) - started).total_seconds()
    metrics = calculate_metrics(
        tickets, outputs, elapsed, system.logger.count(), training_texts, ground_truth
    )
    metrics["run"]["input_file"] = source.name
    metrics["run"]["settings"] = {
        "confidence_threshold": confidence_threshold,
        "retrieval_min_score": retrieval_min_score,
        "max_intent_escalation_rate": max_intent_escalation_rate,
        "max_doc_age_days": max_doc_age_days,
        "training_file": Path(training_path).name,
        "documentation_file": Path(docs_path).name,
    }
    with (target / "ticket_results.json").open("w", encoding="utf-8") as handle:
        json.dump(outputs, handle, ensure_ascii=False, indent=2)
    with (target / "metrics.json").open("w", encoding="utf-8") as handle:
        json.dump(metrics, handle, ensure_ascii=False, indent=2)
    return metrics


def _summary(metrics: dict[str, Any], output_path: str) -> dict[str, Any]:
    technical = metrics["technical"]
    return {
        "tickets_processed": metrics["run"]["tickets_processed"],
        "decisions_logged": metrics["run"]["decisions_logged"],
        "volume": metrics["volume"],
        "first_contact_resolution_proxy": metrics["business"]["first_contact_resolution_proxy"],
        "escalation_rate": metrics["business"]["escalation_rate"],
        "intent_accuracy": technical["intent_classification"]["accuracy"],
        "routing": technical["routing"],
        "citation_accuracy": technical["citation_accuracy"],
        "latency_ms": technical["latency_ms"],
        "must_not_auto_respond_violations": metrics["governance"]["must_not_auto_respond_violations"],
        "full_report": str(Path(output_path) / "metrics.json"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Process a ticket JSON file and write results and metrics.")
    parser.add_argument("--input", "--input-path", required=True, dest="input_path")
    parser.add_argument("--output", "--output-path", required=True, dest="output_path")
    parser.add_argument("--docs", dest="docs_path")
    parser.add_argument("--training-data", dest="training_path")
    parser.add_argument("--ground-truth", dest="ground_truth_path")
    parser.add_argument("--threshold", type=float, default=0.80)
    parser.add_argument("--retrieval-min-score", type=float, default=0.06)
    parser.add_argument("--max-intent-escalation-rate", type=float, default=DEFAULT_MAX_INTENT_ESCALATION_RATE)
    parser.add_argument("--max-doc-age-days", type=float, default=180)
    args = parser.parse_args(argv)
    metrics = run_evaluation(
        args.input_path,
        args.output_path,
        args.docs_path,
        args.training_path,
        args.threshold,
        args.retrieval_min_score,
        args.ground_truth_path,
        args.max_intent_escalation_rate,
        args.max_doc_age_days,
    )
    print(json.dumps(_summary(metrics, args.output_path), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
