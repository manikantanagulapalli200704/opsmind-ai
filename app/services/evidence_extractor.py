"""Deterministic SRE evidence extraction across Kubernetes, DB, caching, networking, and app domains."""

from dataclasses import dataclass
import re
from typing import List, Tuple

from app.models.incident import Incident, ObservedEvidenceItem

_DOMAIN_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (
        "kubernetes",
        r"(kubernetes|kubelet|kube-dns|coredns|hpa|pod|cgroup|exit code 137|oomkill|crashloop|liveness|readiness|daemonset)",
    ),
    (
        "database",
        r"(postgres|postgresql|pgbouncer|sqlalchemy|queuepool|connection slots|accesssharelock|deadlock|clickhouse|sql|ledger_entries|-db\b|\bdb\b|\bqps\b|database)",
    ),
    (
        "caching",
        r"(redis|cache stampede|hit_ratio|ttl|singleflight|eviction|memcached)",
    ),
    (
        "networking",
        r"(tls|ssl|certificate|handshake|unknown_ca|ingress|envoy|nginx|502|503|504|upstream reset|nxdomain|conntrack|dns|name resolution)",
    ),
    (
        "application",
        r"(kafka|consumer|rebalance|max\.poll|jvm\.gc|allocation failure|unbounded|memory leak|outofmemory|timeout|exception)",
    ),
)

_SIGNAL_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("OOMKilled / Memory Pressure", r"(oomkill|out of memory|exit code 137|allocation failure|memory cgroup)"),
    ("Connection Pool Exhaustion", r"(pool limit|timeout|waiting_clients|remaining connection slots)"),
    ("Lock / Contention", r"(lock|deadlock|accesssharelock|rebalance)"),
    ("Cache Miss / Latency Spike", r"(stampede|hit_ratio|latency|p99|slow)"),
    ("TLS / Certificate Error", r"(tls|ssl|certificate|handshake|unknown_ca)"),
    ("DNS / Network Drop", r"(nxdomain|conntrack|name resolution|upstream reset|502|503)"),
    ("Messaging / Consumer Lag", r"(kafka|consumer.*lag|max\.poll\.interval|preparingrebalance)"),
)

_LOG_SEVERITY_PATTERN = re.compile(
    r"\b(ERROR|WARN|EVENT|ALERT|FATAL|KERNEL|CRITICAL|Exception|TimeoutError|OOMKilled)\b",
    re.IGNORECASE,
)

_MAX_LOG_EVIDENCE_LINES = 8


@dataclass(frozen=True)
class ExtractionResult:
    failure_domains: List[str]
    detected_signals: List[str]
    observed_evidence: List[ObservedEvidenceItem]
    missing_evidence: List[str]


class EvidenceExtractor:
    """Extracts deterministic observed facts and missing-telemetry gaps from incident records."""

    def extract(self, incident: Incident) -> ExtractionResult:
        """Analyze incident metadata, symptoms, metrics, and logs without fabricating facts."""
        combined_text = "\n".join(
            [
                incident.title,
                incident.service,
                incident.symptoms,
                incident.logs,
                " ".join(incident.tags),
            ]
        ).lower()

        failure_domains = [
            domain for domain, pattern in _DOMAIN_PATTERNS if re.search(pattern, combined_text)
        ]
        if not failure_domains:
            failure_domains = ["application"]

        detected_signals = [
            label for label, pattern in _SIGNAL_PATTERNS if re.search(pattern, combined_text)
        ]

        observed_evidence: List[ObservedEvidenceItem] = [
            ObservedEvidenceItem(
                source="metadata",
                fact=f"Service '{incident.service}' in '{incident.environment}' flagged at {incident.severity.value} ({incident.status.value}).",
            ),
            ObservedEvidenceItem(
                source="symptom",
                fact=incident.symptoms.strip(),
            ),
        ]

        if incident.metrics is not None:
            m = incident.metrics
            if m.error_rate_pct is not None:
                qualifier = "elevated" if m.error_rate_pct >= 1.0 else "observed"
                observed_evidence.append(
                    ObservedEvidenceItem(
                        source="metric",
                        fact=f"Observed {qualifier} error rate of {m.error_rate_pct}%.",
                    )
                )
            if m.latency_p99_ms is not None:
                qualifier = "degraded" if m.latency_p99_ms >= 500 else "measured"
                observed_evidence.append(
                    ObservedEvidenceItem(
                        source="metric",
                        fact=f"Observed {qualifier} p99 latency of {m.latency_p99_ms} ms.",
                    )
                )
            if m.cpu_pct is not None:
                qualifier = "high" if m.cpu_pct >= 75.0 else "measured"
                observed_evidence.append(
                    ObservedEvidenceItem(
                        source="metric",
                        fact=f"Observed {qualifier} CPU utilization at {m.cpu_pct}%.",
                    )
                )
            if m.memory_pct is not None:
                qualifier = "critical" if m.memory_pct >= 85.0 else "measured"
                observed_evidence.append(
                    ObservedEvidenceItem(
                        source="metric",
                        fact=f"Observed {qualifier} memory utilization at {m.memory_pct}%.",
                    )
                )

        salient_logs: List[str] = []
        fallback_logs: List[str] = []
        for raw_line in incident.logs.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if _LOG_SEVERITY_PATTERN.search(line):
                if line not in salient_logs:
                    salient_logs.append(line)
            elif line not in fallback_logs:
                fallback_logs.append(line)

        chosen_logs = (salient_logs or fallback_logs)[:_MAX_LOG_EVIDENCE_LINES]
        for log_line in chosen_logs:
            observed_evidence.append(ObservedEvidenceItem(source="log", fact=log_line))

        missing_evidence = self._identify_missing_evidence(incident, failure_domains, combined_text)

        return ExtractionResult(
            failure_domains=failure_domains,
            detected_signals=detected_signals,
            observed_evidence=observed_evidence,
            missing_evidence=missing_evidence,
        )

    @staticmethod
    def _identify_missing_evidence(
        incident: Incident,
        failure_domains: List[str],
        combined_text: str,
    ) -> List[str]:
        gaps: List[str] = []
        if not incident.logs.strip():
            gaps.append("No raw application, infrastructure, or ingress log lines attached.")
        if incident.metrics is None:
            gaps.append("No structured telemetry metrics snapshot (error rate, p99 latency, CPU, memory) provided.")
        if "deploy" not in combined_text and "release" not in combined_text and "v2." not in combined_text:
            gaps.append("Recent deployment SHA, config diff, or feature-flag change history is missing.")

        if "kubernetes" in failure_domains:
            gaps.append("Missing `kubectl describe pod` events, container resource limits/requests, and HPA scaling timeline.")
        if "database" in failure_domains:
            gaps.append("Missing active `pg_stat_activity` / lock-tree snapshot and slow query execution plans.")
        if "caching" in failure_domains:
            gaps.append("Missing Redis keyspace eviction counters, memory fragmentation ratio, and TTL distribution.")
        if "networking" in failure_domains:
            gaps.append("Missing upstream/downstream packet/conntrack utilization or full TLS certificate chain output.")
        if "application" in failure_domains:
            gaps.append("Missing heap/thread dump or consumer partition offset lag breakdown across instances.")

        return gaps
