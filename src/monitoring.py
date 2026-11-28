from __future__ import annotations

import threading
from collections import Counter
from typing import Any


LATENCY_BUCKETS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5)
CONFIDENCE_BUCKETS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


class _Histogram:
    def __init__(self, buckets: tuple[float, ...]) -> None:
        self.buckets = buckets
        self.counts = [0] * len(buckets)
        self.total = 0.0
        self.count = 0

    def observe(self, value: float) -> None:
        for index, bound in enumerate(self.buckets):
            if value <= bound:
                self.counts[index] += 1
        self.total += value
        self.count += 1

    def render(self, name: str) -> list[str]:
        lines = [f'{name}_bucket{{le="{bound:g}"}} {count}' for bound, count in zip(self.buckets, self.counts)]
        lines.append(f'{name}_bucket{{le="+Inf"}} {self.count}')
        lines.append(f"{name}_sum {self.total:.6f}")
        lines.append(f"{name}_count {self.count}")
        return lines


class MetricsRegistry:
    """Thread-safe Prometheus text exposition without third-party dependencies."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.tickets: Counter[tuple[str, str]] = Counter()
        self.guardrail_blocks: Counter[str] = Counter()
        self.processing_errors = 0
        self.repeat_contacts = 0
        self.latency = _Histogram(LATENCY_BUCKETS)
        self.confidence = _Histogram(CONFIDENCE_BUCKETS)

    def observe(self, result: dict[str, Any], seconds: float) -> None:
        checks = result.get("guardrails", {}).get("checks", {})
        with self._lock:
            self.tickets[(str(result.get("channel", "unknown")), str(result.get("status", "unknown")))] += 1
            for name, status in checks.items():
                if status == "block":
                    self.guardrail_blocks[name] += 1
            self.processing_errors += bool(result.get("processing_error"))
            self.repeat_contacts += bool(result.get("repeat_contact"))
            self.latency.observe(seconds)
            self.confidence.observe(float(result.get("intent_confidence") or 0.0))

    def render(self, automatic_responses_disabled: bool) -> str:
        with self._lock:
            lines = [
                "# HELP support_tickets_processed_total Tickets processed by channel and outcome.",
                "# TYPE support_tickets_processed_total counter",
            ]
            lines += [
                f'support_tickets_processed_total{{channel="{_escape(channel)}",outcome="{_escape(outcome)}"}} {count}'
                for (channel, outcome), count in sorted(self.tickets.items())
            ]
            lines += [
                "# HELP support_guardrail_blocks_total Guardrail checks that blocked a response.",
                "# TYPE support_guardrail_blocks_total counter",
            ]
            lines += [
                f'support_guardrail_blocks_total{{guardrail="{_escape(name)}"}} {count}'
                for name, count in sorted(self.guardrail_blocks.items())
            ]
            lines += [
                "# HELP support_processing_errors_total Tickets escalated because processing failed.",
                "# TYPE support_processing_errors_total counter",
                f"support_processing_errors_total {self.processing_errors}",
                "# HELP support_repeat_contacts_total Repeat contacts detected within seven days.",
                "# TYPE support_repeat_contacts_total counter",
                f"support_repeat_contacts_total {self.repeat_contacts}",
                "# HELP support_processing_seconds End-to-end pipeline processing time.",
                "# TYPE support_processing_seconds histogram",
                *self.latency.render("support_processing_seconds"),
                "# HELP support_intent_confidence Calibrated intent confidence distribution.",
                "# TYPE support_intent_confidence histogram",
                *self.confidence.render("support_intent_confidence"),
                "# HELP support_auto_responses_disabled 1 when the kill switch is active.",
                "# TYPE support_auto_responses_disabled gauge",
                f"support_auto_responses_disabled {int(automatic_responses_disabled)}",
            ]
        return "\n".join(lines) + "\n"
