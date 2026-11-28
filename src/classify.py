from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable

from src.ingest import read_json_list


TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
STOPWORDS = {
    "a", "about", "after", "all", "an", "and", "any", "are", "as", "at",
    "be", "been", "before", "but", "by", "can", "could", "do", "does",
    "for", "from", "had", "has", "have", "help", "how", "i", "if", "in",
    "is", "it", "me", "my", "of", "on", "or", "our", "please", "so", "that",
    "the", "their", "there", "they", "this", "to", "us", "was", "we", "what",
    "when", "where", "which", "who", "why", "will", "with", "would", "you",
    "your",
}


def tokenize(text: str) -> list[str]:
    words = [w.lower() for w in TOKEN_RE.findall(text)]
    words = [w for w in words if w not in STOPWORDS and len(w) > 1]
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


class NaiveBayesClassifier:
    """Multinomial NB with a held-out, empirical confidence calibration."""

    def __init__(self, examples: Iterable[tuple[str, str]]) -> None:
        rows = list(examples)
        held_out: list[tuple[str, str]] = []
        training: list[tuple[str, str]] = []
        per_class: Counter[str] = Counter()
        for text, label in rows:
            per_class[label] += 1
            if per_class[label] % 5 == 0:
                held_out.append((text, label))
            else:
                training.append((text, label))
        calibration_counts: Counter[int] = Counter()
        calibration_correct: Counter[int] = Counter()
        if training and held_out:
            calibration_model = self._fit(training)
            for text, expected in held_out:
                raw_scores = calibration_model.scores(text)
                if raw_scores:
                    confidence = raw_scores[0][1]
                    bucket = min(9, int(confidence * 10))
                    calibration_counts[bucket] += 1
                    calibration_correct[bucket] += raw_scores[0][0] == expected
        self.calibrated_accuracy = {
            bucket: (calibration_correct[bucket] + 5 * ((bucket + 0.5) / 10)) /
            (calibration_counts[bucket] + 5)
            for bucket in range(10)
        }
        fitted = self._fit(rows)
        self.class_counts = fitted.class_counts
        self.word_counts = fitted.word_counts
        self.vocabulary = fitted.vocabulary
        self.total_by_class = fitted.total_by_class
        self.classes = fitted.classes

    @classmethod
    def _fit(cls, examples: Iterable[tuple[str, str]]) -> "NaiveBayesClassifier":
        model = object.__new__(cls)
        model.class_counts = Counter()
        model.word_counts = defaultdict(Counter)
        model.vocabulary = set()
        model.total_by_class = Counter()
        for text, label in examples:
            if not label:
                continue
            words = tokenize(text)
            model.class_counts[label] += 1
            model.word_counts[label].update(words)
            model.total_by_class[label] += len(words)
            model.vocabulary.update(words)
        model.classes = sorted(model.class_counts)
        return model

    def scores(self, text: str) -> list[tuple[str, float]]:
        if not self.classes:
            return []
        words = tokenize(text)
        if not words:
            return []
        vocab_size = max(1, len(self.vocabulary))
        total_examples = sum(self.class_counts.values())
        logs: list[tuple[str, float]] = []
        for label in self.classes:
            score = math.log((self.class_counts[label] + 1) / (total_examples + len(self.classes)))
            denominator = self.total_by_class[label] + vocab_size
            counts = self.word_counts[label]
            for word in words:
                score += math.log((counts[word] + 1) / denominator)
            logs.append((label, score))
        max_score = max(score for _, score in logs)
        exp_scores = [(label, math.exp(score - max_score)) for label, score in logs]
        total = sum(value for _, value in exp_scores)
        return sorted(
            ((label, value / total) for label, value in exp_scores),
            key=lambda item: (-item[1], item[0]),
        )

    def predict(self, text: str) -> dict[str, object]:
        scores = self.scores(text)
        if not scores:
            return {"label": "unknown", "confidence": 0.0, "alternatives": []}
        raw_confidence = scores[0][1]
        bucket = min(9, int(raw_confidence * 10))
        return {
            "label": scores[0][0],
            "confidence": round(self.calibrated_accuracy[bucket], 6),
            "raw_confidence": round(raw_confidence, 6),
            "alternatives": [
                {"value": label, "confidence": round(probability, 6)}
                for label, probability in scores[:3]
            ],
        }


def load_training_examples(path: str | Path, label_path: tuple[str, ...]) -> list[tuple[str, str]]:
    data = read_json_list(path)
    examples = []
    for row in data:
        if not isinstance(row, dict):
            continue
        label: object = row
        for key in label_path:
            label = label.get(key, {}) if isinstance(label, dict) else {}
        text = f"{row.get('subject', '')} {row.get('body', '')}".strip()
        if text and isinstance(label, str):
            examples.append((text, label))
    return examples
