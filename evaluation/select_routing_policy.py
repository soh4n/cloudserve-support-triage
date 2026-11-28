"""Select the intent-level automation limit by grouped cross-validation.

Folds are assigned by a hash of the normalised ticket text, so identical texts never appear in
both the training and the held-out side. This avoids the overlap that inflates validation scores.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from src.classify import NaiveBayesClassifier
from src.ingest import comparable_text, read_json_list
from src.route import PROTECTED_INTENTS, SENSITIVE_INTENTS, IntentRoutingPolicy


CANDIDATES = (1.0, 0.6, 0.5, 0.45, 0.4, 0.35, 0.3, 0.25, 0.2)


def _fold(row: dict[str, Any], folds: int) -> int:
    digest = hashlib.sha256(comparable_text(row.get("subject"), row.get("body")).encode("utf-8")).hexdigest()
    return int(digest, 16) % folds


def select_policy(
    training_path: str | Path,
    folds: int = 5,
    wrong_auto_cost: float = 3.0,
    missed_auto_cost: float = 1.0,
) -> dict[str, Any]:
    rows = [
        row for row in read_json_list(training_path)
        if isinstance(row, dict) and isinstance(row.get("labels"), dict)
        and row["labels"].get("intent") and row["labels"].get("expected_route") in {"auto_respond", "escalate"}
    ]
    held_out: list[tuple[dict[str, Any], str, float]] = []
    for fold in range(folds):
        train = [row for row in rows if _fold(row, folds) != fold]
        test = [row for row in rows if _fold(row, folds) == fold]
        classifier = NaiveBayesClassifier([
            (f"{row.get('subject', '')} {row.get('body', '')}", row["labels"]["intent"]) for row in train
        ])
        policy = IntentRoutingPolicy([(row["labels"]["intent"], row["labels"]["expected_route"]) for row in train])
        for row in test:
            predicted = str(classifier.predict(f"{row.get('subject', '')} {row.get('body', '')}")["label"])
            held_out.append((row, predicted, policy.rate(predicted)))

    intent_correct = sum(row["labels"]["intent"] == predicted for row, predicted, _ in held_out)
    sweep = []
    for limit in CANDIDATES:
        auto = wrong = missed = violations = 0
        for row, predicted, rate in held_out:
            answered = predicted not in PROTECTED_INTENTS | SENSITIVE_INTENTS and rate <= limit
            expected_auto = row["labels"]["expected_route"] == "auto_respond"
            auto += answered
            wrong += answered and not expected_auto
            missed += expected_auto and not answered
            violations += answered and bool(row["labels"].get("must_not_auto_respond"))
        sweep.append({
            "max_intent_escalation_rate": limit,
            "automation_rate": round(auto / len(held_out), 4),
            "wrong_auto_responses": wrong,
            "missed_auto_responses": missed,
            "routing_accuracy": round((len(held_out) - wrong - missed) / len(held_out), 4),
            "must_not_auto_respond_violations": violations,
            "weighted_cost": wrong * wrong_auto_cost + missed * missed_auto_cost,
        })
    best = min(sweep, key=lambda item: (item["weighted_cost"], -item["automation_rate"]))
    return {
        "method": f"{folds}-fold cross-validation grouped by identical normalised ticket text",
        "tickets": len(held_out),
        "grouped_cv_intent_accuracy": round(intent_correct / len(held_out), 4),
        "cost_weights": {"wrong_auto_response": wrong_auto_cost, "missed_auto_response": missed_auto_cost},
        "sweep": sweep,
        "selected_max_intent_escalation_rate": best["max_intent_escalation_rate"],
        "note": "Routing labels never consulted at inference; rates are re-learned inside each training fold.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-data", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--wrong-auto-cost", type=float, default=3.0)
    parser.add_argument("--missed-auto-cost", type=float, default=1.0)
    args = parser.parse_args(argv)
    result = select_policy(args.training_data, args.folds, args.wrong_auto_cost, args.missed_auto_cost)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"Grouped-CV intent accuracy: {result['grouped_cv_intent_accuracy']:.3f}")
    print("limit  automation  wrong_auto  missed  accuracy  cost")
    for item in result["sweep"]:
        print(
            f"{item['max_intent_escalation_rate']:<6} {item['automation_rate']:<11} "
            f"{item['wrong_auto_responses']:<11} {item['missed_auto_responses']:<7} "
            f"{item['routing_accuracy']:<9} {item['weighted_cost']:g}"
        )
    print(f"Selected max_intent_escalation_rate: {result['selected_max_intent_escalation_rate']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
