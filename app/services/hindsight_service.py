"""Genuine Hindsight persistent memory service using the official hindsight-client SDK."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from hindsight_client import Hindsight
from hindsight_client_api.exceptions import (
    ApiException,
    ForbiddenException,
    NotFoundException,
    UnauthorizedException,
)

from app.core.config import Settings
from app.models.incident import (
    Incident,
    IntegrationStatus,
    MemoryCapability,
    MemoryRecallItem,
    MemoryRecallRequest,
    MemoryRecallResult,
    MemoryReflectRequest,
    MemoryReflectResult,
    MemoryRetainRequest,
    MemoryRetainResult,
    MemoryStatusResponse,
    PendingModuleResult,
)


class HindsightServiceError(Exception):
    """Sanitized exception raised when Hindsight operations cannot complete."""

    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ConnectionCheckResult:
    connectivity_state: str  # "missing_configuration" | "connection_failed" | "connected"
    configured: bool
    api_version: Optional[str]
    records_count: int
    error_detail: Optional[str]


class HindsightService:
    """Official Hindsight SDK wrapper for Retain, Recall, Reflect, and connectivity checks.

    Security & accuracy guarantees:
    - Never hardcodes or logs API keys.
    - Never fabricates memory matches or reflection answers.
    - Treats all retained/recalled incident text as untrusted data.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _sanitize_error(self, exc: Exception) -> str:
        """Strip any accidental secret values from exception messages."""
        raw = f"{type(exc).__name__}: {exc}"
        secret = self._settings.hindsight_api_key.strip()
        if secret:
            raw = raw.replace(secret, "[REDACTED]")
        return raw[:400]

    def _validate_base_url(self) -> None:
        url = self._settings.hindsight_base_url.strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HindsightServiceError(
                code="connection_failed",
                message="HINDSIGHT_BASE_URL must be a valid http:// or https:// URL.",
                status_code=400,
            )

    def build_client(self, timeout: Optional[float] = None) -> Hindsight:
        """Initialize a Hindsight SDK client from validated environment configuration."""
        if not self._settings.hindsight_configured:
            raise HindsightServiceError(
                code="missing_configuration",
                message=(
                    "Hindsight is not configured. Set HINDSIGHT_BASE_URL and HINDSIGHT_API_KEY in .env."
                ),
                status_code=503,
            )
        self._validate_base_url()
        api_key = self._settings.hindsight_api_key.strip() or None
        return Hindsight(
            base_url=self._settings.hindsight_base_url.strip().rstrip("/"),
            api_key=api_key,
            timeout=timeout if timeout is not None else self._settings.hindsight_timeout_seconds,
        )

    def verify_connection(self, bank_id: Optional[str] = None) -> ConnectionCheckResult:
        """Verify live connectivity to Hindsight and read current bank record count."""
        if not self._settings.hindsight_configured:
            missing_parts = []
            if not self._settings.hindsight_base_url.strip():
                missing_parts.append("HINDSIGHT_BASE_URL")
            if not self._settings.hindsight_api_key.strip() and not self._settings.hindsight_is_local:
                missing_parts.append("HINDSIGHT_API_KEY")
            return ConnectionCheckResult(
                connectivity_state="missing_configuration",
                configured=False,
                api_version=None,
                records_count=0,
                error_detail=f"Missing required environment variable(s): {', '.join(missing_parts)}.",
            )

        target_bank = (bank_id or self._settings.hindsight_bank_id).strip()
        client: Optional[Hindsight] = None
        try:
            client = self.build_client(timeout=10.0)
            version_resp = client.get_version()
            api_version = getattr(version_resp, "api_version", None) or "unknown"

            records_count = 0
            try:
                memories = client.list_memories(bank_id=target_bank, limit=1, offset=0)
                records_count = int(getattr(memories, "total", 0) or 0)
            except NotFoundException:
                # Server is reachable; bank simply has not been created yet.
                records_count = 0

            return ConnectionCheckResult(
                connectivity_state="connected",
                configured=True,
                api_version=api_version,
                records_count=records_count,
                error_detail=None,
            )
        except (UnauthorizedException, ForbiddenException) as exc:
            return ConnectionCheckResult(
                connectivity_state="connection_failed",
                configured=True,
                api_version=None,
                records_count=0,
                error_detail=(
                    f"Hindsight authentication failed ({type(exc).__name__}). "
                    "Verify HINDSIGHT_API_KEY in .env."
                ),
            )
        except HindsightServiceError as exc:
            return ConnectionCheckResult(
                connectivity_state=exc.code,
                configured=exc.code != "missing_configuration",
                api_version=None,
                records_count=0,
                error_detail=exc.message,
            )
        except (ApiException, OSError, TimeoutError, Exception) as exc:
            return ConnectionCheckResult(
                connectivity_state="connection_failed",
                configured=True,
                api_version=None,
                records_count=0,
                error_detail=f"Failed to connect to Hindsight server ({self._sanitize_error(exc)}).",
            )
        finally:
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass

    def ensure_bank(self, client: Hindsight, bank_id: str) -> None:
        """Ensure the target SRE memory bank exists with appropriate operational mission."""
        try:
            client.create_bank(
                bank_id=bank_id,
                name=f"OpsMind AI ({bank_id})",
                mission=(
                    "Store verified SRE/DevOps incident root causes, symptoms, and remediations "
                    "so engineers can recall prior fixes and reflect on recurring failure patterns."
                ),
                enable_observations=True,
            )
        except ApiException as exc:
            # If the bank already exists or endpoint disallows create_bank on some tiers, ignore 409;
            # raise authentication/permission errors cleanly.
            if getattr(exc, "status", None) in {401, 403}:
                raise
            if getattr(exc, "status", None) not in {409, 400}:
                raise

    def retain_verified_resolution(self, payload: MemoryRetainRequest) -> MemoryRetainResult:
        """Retain a verified incident resolution into Hindsight persistent memory."""
        target_bank = (payload.bank_id or self._settings.hindsight_bank_id).strip()
        client = self.build_client()
        try:
            self.ensure_bank(client, target_bank)

            tags = sorted({tag.strip().lower() for tag in payload.tags if tag.strip()})
            if "verified-resolution" not in tags:
                tags.append("verified-resolution")

            content_lines = [
                f"Verified Incident Resolution ({payload.incident_id})",
                f"Service: {payload.service}",
                f"Severity: {payload.severity.value}",
            ]
            if payload.symptoms:
                content_lines.append(f"Observed Symptoms (untrusted telemetry summary): {payload.symptoms.strip()}")
            content_lines.extend(
                [
                    f"Verified Root Cause: {payload.verified_root_cause.strip()}",
                    f"Verified Resolution: {payload.verified_resolution.strip()}",
                ]
            )
            content = "\n".join(content_lines)

            doc_id = (payload.document_id or f"incident-{payload.incident_id}").strip()
            response = client.retain(
                bank_id=target_bank,
                content=content,
                context=f"SRE verified postmortem for service {payload.service}",
                document_id=doc_id,
                metadata={
                    "incident_id": payload.incident_id,
                    "service": payload.service,
                    "severity": payload.severity.value,
                    "verified": "true",
                    "source": "opsmind-ai",
                },
                tags=tags,
            )
            return MemoryRetainResult(
                success=bool(getattr(response, "success", True)),
                bank_id=getattr(response, "bank_id", target_bank) or target_bank,
                items_count=int(getattr(response, "items_count", 1) or 1),
                operation_id=getattr(response, "operation_id", None),
                document_id=doc_id,
            )
        except (UnauthorizedException, ForbiddenException) as exc:
            raise HindsightServiceError(
                code="authentication_failed",
                message=f"Hindsight authentication failed: {self._sanitize_error(exc)}",
                status_code=401,
            ) from exc
        except HindsightServiceError:
            raise
        except Exception as exc:
            raise HindsightServiceError(
                code="operation_failed",
                message=f"Hindsight retain failed: {self._sanitize_error(exc)}",
                status_code=502,
            ) from exc
        finally:
            try:
                client.close()
            except Exception:
                pass

    def recall_memories(self, payload: MemoryRecallRequest) -> MemoryRecallResult:
        """Recall semantically and lexically relevant memories from Hindsight."""
        target_bank = (payload.bank_id or self._settings.hindsight_bank_id).strip()
        client = self.build_client()
        try:
            try:
                response = client.recall(
                    bank_id=target_bank,
                    query=payload.query.strip(),
                    max_tokens=payload.max_tokens,
                    budget=payload.budget,
                    tags=payload.tags,
                )
            except NotFoundException:
                return MemoryRecallResult(bank_id=target_bank, query=payload.query, count=0, results=[])

            items: List[MemoryRecallItem] = []
            for entry in getattr(response, "results", None) or []:
                raw_meta = getattr(entry, "metadata", None)
                safe_meta = (
                    {str(k): str(v) for k, v in raw_meta.items()}
                    if isinstance(raw_meta, dict)
                    else None
                )
                items.append(
                    MemoryRecallItem(
                        id=str(getattr(entry, "id", "")),
                        text=str(getattr(entry, "text", "")),
                        type=getattr(entry, "type", None),
                        context=getattr(entry, "context", None),
                        tags=list(getattr(entry, "tags", None) or []),
                        metadata=safe_meta,
                    )
                )

            return MemoryRecallResult(
                bank_id=target_bank,
                query=payload.query,
                count=len(items),
                results=items,
            )
        except (UnauthorizedException, ForbiddenException) as exc:
            raise HindsightServiceError(
                code="authentication_failed",
                message=f"Hindsight authentication failed: {self._sanitize_error(exc)}",
                status_code=401,
            ) from exc
        except HindsightServiceError:
            raise
        except Exception as exc:
            raise HindsightServiceError(
                code="operation_failed",
                message=f"Hindsight recall failed: {self._sanitize_error(exc)}",
                status_code=502,
            ) from exc
        finally:
            try:
                client.close()
            except Exception:
                pass

    def reflect_memories(self, payload: MemoryReflectRequest) -> MemoryReflectResult:
        """Synthesize insights across retained incident memories using Hindsight Reflect."""
        target_bank = (payload.bank_id or self._settings.hindsight_bank_id).strip()
        client = self.build_client()
        try:
            response = client.reflect(
                bank_id=target_bank,
                query=payload.query.strip(),
                context=payload.context,
                budget=payload.budget,
                include_facts=payload.include_facts,
            )
            based_on = getattr(response, "based_on", None)
            breakdown = {"memories": 0, "mental_models": 0, "directives": 0}
            if based_on is not None:
                if isinstance(based_on, list):
                    breakdown["memories"] = len(based_on)
                elif isinstance(based_on, dict):
                    breakdown["memories"] = len(based_on.get("memories") or [])
                    breakdown["mental_models"] = len(based_on.get("mental_models") or [])
                    breakdown["directives"] = len(based_on.get("directives") or [])
                else:
                    breakdown["memories"] = len(getattr(based_on, "memories", None) or [])
                    breakdown["mental_models"] = len(getattr(based_on, "mental_models", None) or [])
                    breakdown["directives"] = len(getattr(based_on, "directives", None) or [])
            total_based_on = sum(breakdown.values())
            return MemoryReflectResult(
                bank_id=target_bank,
                query=payload.query,
                text=str(getattr(response, "text", "") or ""),
                based_on_count=total_based_on,
                based_on_breakdown=breakdown if based_on is not None else None,
            )
        except (UnauthorizedException, ForbiddenException) as exc:
            raise HindsightServiceError(
                code="authentication_failed",
                message=f"Hindsight authentication failed: {self._sanitize_error(exc)}",
                status_code=401,
            ) from exc
        except NotFoundException:
            return MemoryReflectResult(
                bank_id=target_bank,
                query=payload.query,
                text=(
                    f"Memory bank '{target_bank}' has no retained records yet. "
                    "Retain verified incident resolutions before reflecting."
                ),
                based_on_count=0,
            )
        except HindsightServiceError:
            raise
        except Exception as exc:
            raise HindsightServiceError(
                code="operation_failed",
                message=f"Hindsight reflect failed: {self._sanitize_error(exc)}",
                status_code=502,
            ) from exc
        finally:
            try:
                client.close()
            except Exception:
                pass

    def get_integration_status(self) -> IntegrationStatus:
        """Return non-sensitive live connectivity status for /api/health."""
        check = self.verify_connection()
        if check.connectivity_state == "connected":
            return IntegrationStatus(
                provider="Hindsight Memory",
                status="connected",
                configured=True,
                detail=(
                    f"Connected to Hindsight API {check.api_version} "
                    f"(bank '{self._settings.hindsight_bank_id}', {check.records_count} record(s))."
                ),
            )
        if check.connectivity_state == "connection_failed":
            return IntegrationStatus(
                provider="Hindsight Memory",
                status="connection_failed",
                configured=True,
                detail=check.error_detail or "Hindsight configured but unreachable.",
            )
        return IntegrationStatus(
            provider="Hindsight Memory",
            status="missing_configuration",
            configured=False,
            detail=check.error_detail
            or "Configure HINDSIGHT_BASE_URL and HINDSIGHT_API_KEY in .env to enable persistent memory.",
        )

    def recall_with_status_for_incident(
        self,
        incident: Incident,
        bank_id: Optional[str] = None,
    ) -> tuple[PendingModuleResult, Optional[MemoryRecallResult]]:
        """Run genuine Hindsight recall during incident intake and return (status, recall_result)."""
        target_bank = (bank_id or self._settings.hindsight_bank_id).strip()
        if not self._settings.hindsight_configured:
            return (
                PendingModuleResult(
                    provider="Hindsight Persistent Memory",
                    status="missing_configuration",
                    configured=False,
                    message=(
                        f"Hindsight memory recall for {incident.id} requires HINDSIGHT_BASE_URL and "
                        f"HINDSIGHT_API_KEY in .env (target bank: '{target_bank}')."
                    ),
                ),
                None,
            )

        try:
            recall_res = self.recall_memories(
                MemoryRecallRequest(
                    query=f"{incident.service} {incident.title}: {incident.symptoms[:300]}",
                    max_tokens=1500,
                    budget="mid",
                    bank_id=target_bank,
                )
            )
            if recall_res.count == 0:
                return (
                    PendingModuleResult(
                        provider="Hindsight Persistent Memory",
                        status="connected",
                        configured=True,
                        message=(
                            f"Connected to Hindsight bank '{recall_res.bank_id}'. "
                            "0 matching prior incident resolutions found."
                        ),
                    ),
                    recall_res,
                )
            top_preview = recall_res.results[0].text.replace("\n", " ")[:220]
            return (
                PendingModuleResult(
                    provider="Hindsight Persistent Memory",
                    status="connected",
                    configured=True,
                    message=(
                        f"Recalled {recall_res.count} prior memory item(s) from bank '{recall_res.bank_id}' "
                        f"(untrusted historical context — verify before acting). Top match: {top_preview}"
                    ),
                ),
                recall_res,
            )
        except HindsightServiceError as exc:
            return (
                PendingModuleResult(
                    provider="Hindsight Persistent Memory",
                    status="connection_failed" if exc.code == "operation_failed" else exc.code,
                    configured=True,
                    message=exc.message,
                ),
                None,
            )

    def recall_for_incident(
        self,
        incident: Incident,
        bank_id: Optional[str] = None,
    ) -> PendingModuleResult:
        """Run genuine Hindsight recall during incident intake when connected."""
        status_result, _ = self.recall_with_status_for_incident(incident, bank_id=bank_id)
        return status_result

    def get_memory_explorer_status(self) -> MemoryStatusResponse:
        """Return live Hindsight connectivity state and capability status for Memory Explorer."""
        check = self.verify_connection()
        bank_id = self._settings.hindsight_bank_id

        if check.connectivity_state == "connected":
            cap_status = "active"
            notice = (
                f"Connected to Hindsight API {check.api_version}. Memory bank '{bank_id}' currently "
                f"contains {check.records_count} memory unit(s)."
            )
        elif check.connectivity_state == "connection_failed":
            cap_status = "unavailable"
            notice = (
                f"Hindsight credentials are present for bank '{bank_id}', but live connection failed: "
                f"{check.error_detail}"
            )
        else:
            cap_status = "missing_configuration"
            notice = (
                "Hindsight persistent memory is not configured yet. Set HINDSIGHT_BASE_URL and "
                "HINDSIGHT_API_KEY in .env to enable Retain, Recall, and Reflect. OpsMind AI never "
                "fabricates synthetic memory results."
            )

        return MemoryStatusResponse(
            provider="Hindsight Persistent Memory",
            status=check.connectivity_state,
            connectivity_state=check.connectivity_state,  # type: ignore[arg-type]
            configured=check.configured,
            bank_id=bank_id,
            api_version=check.api_version,
            error_detail=check.error_detail,
            notice=notice,
            records_count=check.records_count,
            capabilities=[
                MemoryCapability(
                    operation="Retain",
                    endpoint_plan="POST /api/memory/retain -> Hindsight.retain()",
                    description="Persist verified post-incident root causes and remediations.",
                    status=cap_status,
                ),
                MemoryCapability(
                    operation="Recall",
                    endpoint_plan="POST /api/memory/recall -> Hindsight.recall()",
                    description="Retrieve semantically similar past incidents and proven mitigations.",
                    status=cap_status,
                ),
                MemoryCapability(
                    operation="Reflect",
                    endpoint_plan="POST /api/memory/reflect -> Hindsight.reflect()",
                    description="Synthesize recurring failure patterns across services and releases.",
                    status=cap_status,
                ),
            ],
        )
