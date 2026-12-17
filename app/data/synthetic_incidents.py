"""Realistic synthetic SRE/DevOps incident records for initial dashboard seeding."""

from typing import List
from app.models.incident import Incident, IncidentStatus, LifecycleStage, MetricsSnapshot, Severity


def get_synthetic_incidents() -> List[Incident]:
    """Return a list of realistic synthetic production and staging incidents."""
    return [
        Incident(
            id="INC-2026-0412",
            title="Checkout Pod OOMKill Cascade After v2.18.4 Release",
            service="checkout-service",
            environment="production",
            severity=Severity.SEV1,
            status=IncidentStatus.INVESTIGATING,
            lifecycle_stage=LifecycleStage.UNDER_INVESTIGATION,
            created_at="2026-12-16T14:18:00Z",
            updated_at="2026-12-16T14:42:00Z",
            duration_minutes=24,
            reporter="pagerduty-alert-bot",
            blast_radius="US-East checkout API returning HTTP 503 on 18.4% of cart submissions",
            symptoms=(
                "Kubernetes HPA scaled checkout-service to max 24 replicas, yet pods continuously restart "
                "with exit code 137 (OOMKilled) within 90 seconds of receiving traffic."
            ),
            logs=(
                "2026-12-16T14:17:41Z WARN  [checkout-7d9f8c-k2p9] jvm.gc Pause Full (Allocation Failure) 1842ms\n"
                "2026-12-16T14:17:49Z ERROR [checkout-7d9f8c-k2p9] PricingEngine - Unbounded promo cache map grew to 1.92GiB\n"
                "2026-12-16T14:17:52Z EVENT kubelet/ip-10-42-18-91 Memory cgroup out of memory: Killed process 18422 (java)\n"
                "2026-12-16T14:18:03Z ERROR [envoy-ingress] upstream reset before response headers, reset_reason=connection_termination\n"
                "2026-12-16T14:18:10Z ALERT Prometheus KubePodCrashLooping firing for namespace=prod-commerce pod=checkout-7d9f8c-k2p9"
            ),
            tags=["kubernetes", "oomkill", "release-regression", "memory-leak"],
            metrics=MetricsSnapshot(
                error_rate_pct=18.4,
                latency_p99_ms=4280,
                cpu_pct=84.2,
                memory_pct=98.7,
            ),
            root_cause_summary=None,
            resolution_notes=None,
            source="synthetic",
        ),
        Incident(
            id="INC-2026-0411",
            title="PostgreSQL Primary Connection Pool Saturation",
            service="payments-api",
            environment="production",
            severity=Severity.SEV1,
            status=IncidentStatus.MITIGATED,
            lifecycle_stage=LifecycleStage.UNDER_INVESTIGATION,
            created_at="2026-12-16T11:05:00Z",
            updated_at="2026-12-16T11:51:00Z",
            duration_minutes=46,
            reporter="sre-oncall-primary",
            blast_radius="Delayed card authorization webhooks and elevated checkout timeouts across EU & US",
            symptoms=(
                "PgBouncer active client wait queue surged above 340 connections while payments-api workers "
                "timed out waiting for SQLAlchemy pool checkout."
            ),
            logs=(
                "2026-12-16T11:04:12Z ERROR [payments-api-6f4b] sqlalchemy.exc.TimeoutError: QueuePool limit of size 20 overflow 10 reached\n"
                "2026-12-16T11:04:29Z ERROR [pgbouncer-prod-01] pooler: client_login_timeout, waiting_clients=342\n"
                "2026-12-16T11:04:44Z WARN  [postgres-primary] PID 29104 holding AccessShareLock on ledger_entries for 412s\n"
                "2026-12-16T11:32:10Z INFO  [sre-runbook] Terminated ad-hoc reporting backend PID 29104 via pg_terminate_backend()"
            ),
            tags=["postgresql", "pgbouncer", "connection-pool", "lock-contention"],
            metrics=MetricsSnapshot(
                error_rate_pct=9.2,
                latency_p99_ms=3150,
                cpu_pct=71.0,
                memory_pct=76.5,
            ),
            root_cause_summary="Ad-hoc BI export held long transaction lock on ledger_entries, starving PgBouncer transaction pool.",
            resolution_notes="Terminated runaway reporting session and moved analytics queries exclusively to read-replica pool.",
            source="synthetic",
        ),
        Incident(
            id="INC-2026-0409",
            title="Redis Cluster Cache Stampede on Session Validation",
            service="auth-gateway",
            environment="production",
            severity=Severity.SEV2,
            status=IncidentStatus.RESOLVED,
            lifecycle_stage=LifecycleStage.VERIFIED,
            created_at="2026-12-15T19:40:00Z",
            updated_at="2026-12-15T20:22:00Z",
            duration_minutes=42,
            reporter="datadog-synthetics",
            blast_radius="Token introspection p99 spiked from 18ms to 1,420ms; 4.1% login retries",
            symptoms=(
                "Synchronized 24h TTL expiration across tenant policy keys triggered simultaneous cache misses "
                "and thundering-herd reads against identity-db."
            ),
            logs=(
                "2026-12-15T19:39:51Z WARN  [auth-gateway] redis hit_ratio dropped from 99.1% to 38.4% in 60s\n"
                "2026-12-15T19:40:05Z ERROR [identity-db-ro] CPU utilization 96.4% - 14,200 QPS on policy_bindings\n"
                "2026-12-15T20:14:00Z INFO  [auth-gateway] Rolled out hotfix adding +/-15% TTL jitter and singleflight coalescing"
            ),
            tags=["redis", "cache-stampede", "latency", "auth"],
            metrics=MetricsSnapshot(
                error_rate_pct=4.1,
                latency_p99_ms=1420,
                cpu_pct=88.9,
                memory_pct=64.0,
            ),
            root_cause_summary="Uniform TTL without jitter caused bulk expiration of hot tenant policy cache entries.",
            resolution_notes="Added randomized TTL jitter (15%) and request coalescing around cache repopulation.",
            source="synthetic",
        ),
        Incident(
            id="INC-2026-0407",
            title="Kafka Consumer Group Rebalance Storm & Lag Spike",
            service="event-ingestor",
            environment="production",
            severity=Severity.SEV2,
            status=IncidentStatus.RESOLVED,
            lifecycle_stage=LifecycleStage.VERIFIED,
            created_at="2026-12-14T08:12:00Z",
            updated_at="2026-12-14T09:20:00Z",
            duration_minutes=68,
            reporter="kafka-lag-exporter",
            blast_radius="Telemetry pipeline delayed by ~1.4M events; billing usage dashboards lagged 35 minutes",
            symptoms=(
                "Downstream ClickHouse batch flush latency exceeded max.poll.interval.ms (300s), kicking consumers "
                "out of group and triggering continuous partition rebalances."
            ),
            logs=(
                "2026-12-14T08:11:30Z WARN  [ingestor-3] consumer poll interval exceeded 300000ms, leaving group ingestor-v4\n"
                "2026-12-14T08:11:44Z INFO  [kafka-broker-2] Preparing to rebalance group ingestor-v4 in state PreparingRebalance\n"
                "2026-12-14T08:15:10Z ALERT KafkaConsumerGroupLag lag=1,428,900 topic=telemetry.raw.v2"
            ),
            tags=["kafka", "consumer-lag", "rebalance", "clickhouse"],
            metrics=MetricsSnapshot(
                error_rate_pct=1.8,
                latency_p99_ms=980,
                cpu_pct=62.3,
                memory_pct=71.2,
            ),
            root_cause_summary="Oversized batch commits stalled poll loop past max.poll.interval.ms during ClickHouse merge spike.",
            resolution_notes="Reduced max.poll.records from 5000 to 1000 and enabled cooperative-sticky assignor.",
            source="synthetic",
        ),
        Incident(
            id="INC-2026-0404",
            title="Edge Ingress 502 Bad Gateway on TLS Handshake",
            service="edge-proxy",
            environment="staging",
            severity=Severity.SEV3,
            status=IncidentStatus.RESOLVED,
            lifecycle_stage=LifecycleStage.VERIFIED,
            created_at="2026-12-12T16:04:00Z",
            updated_at="2026-12-12T16:23:00Z",
            duration_minutes=19,
            reporter="ci-smoke-runner",
            blast_radius="Staging API smoke suite failing with TLS alert unknown_ca on *.staging.opsmind.internal",
            symptoms=(
                "Automated cert-manager renewal wrote leaf certificate without chained intermediate CA into ingress secret."
            ),
            logs=(
                "2026-12-12T16:03:55Z ERROR [nginx-ingress] SSL_do_handshake() failed (SSL: error:0A000086:certificate verify failed)\n"
                "2026-12-12T16:04:02Z WARN  [cert-manager] Secret edge-tls-staging missing intermediate bundle in tls.crt\n"
                "2026-12-12T16:19:40Z INFO  [sre-oncall] Re-issued ClusterIssuer bundle and reloaded ingress pods"
            ),
            tags=["tls", "ingress", "cert-manager", "staging"],
            metrics=MetricsSnapshot(
                error_rate_pct=100.0,
                latency_p99_ms=110,
                cpu_pct=18.5,
                memory_pct=34.0,
            ),
            root_cause_summary="Misconfigured Issuer template omitted intermediate CA chain during automated rotation.",
            resolution_notes="Updated ClusterIssuer CA bundle template and re-synced staging TLS secret.",
            source="synthetic",
        ),
        Incident(
            id="INC-2026-0401",
            title="CoreDNS Intermittent NXDOMAIN & UDP Conntrack Exhaustion",
            service="kube-dns",
            environment="production",
            severity=Severity.SEV2,
            status=IncidentStatus.RESOLVED,
            lifecycle_stage=LifecycleStage.VERIFIED,
            created_at="2026-12-10T03:28:00Z",
            updated_at="2026-12-10T04:22:00Z",
            duration_minutes=54,
            reporter="blackbox-exporter",
            blast_radius="Intermittent service discovery failures across 14 microservices in us-east-1b",
            symptoms=(
                "High-churn microservice pods using ndots:5 amplified DNS lookups 6x, exhausting nf_conntrack_max "
                "on three c6i.2xlarge nodes."
            ),
            logs=(
                "2026-12-10T03:27:19Z KERNEL nf_conntrack: table full, dropping packet src=10.42.9.14 dst=172.20.0.10\n"
                "2026-12-10T03:27:40Z ERROR [order-worker] Temporary failure in name resolution: payments-api.prod.svc.cluster.local\n"
                "2026-12-10T04:12:05Z INFO  [node-local-dns] Enabled NodeLocal DNSCache DaemonSet on us-east-1b nodegroup"
            ),
            tags=["dns", "coredns", "conntrack", "networking"],
            metrics=MetricsSnapshot(
                error_rate_pct=6.7,
                latency_p99_ms=2100,
                cpu_pct=55.4,
                memory_pct=49.8,
            ),
            root_cause_summary="ndots:5 DNS search expansion saturated worker node UDP conntrack tables during traffic surge.",
            resolution_notes="Deployed NodeLocal DNSCache via TCP upstream and raised nf_conntrack_max to 262144.",
            source="synthetic",
        ),
    ]
