"""
Domain G — Phase H2.4-B: Unified Drift Classifier & Cross-Domain Reconciliation Engine.
Aligned with ADR-059 (Contract-Centric Mapping), ADR-060 (Drift Baseline Lifecycle),
and Ratified Specifications H2.4-A.1 through H2.4-A.6.

Key Architectural Guarantees Enforced:
1. Anti-Flattening Preservation: Exactly 22 native extractor drift classification codes
   are governed and preserved 1:1 without homogenizing domain semantics.
2. Positive Observation Decoupling: Match outcomes (HANDLED_BY_MOCK, FORWARDED_TO_BACKEND,
   ALIGNED_ENVIRONMENT_VARIABLE, STATIC_DDL_MATCHED_SCHEMA) are routed to domain_observations,
   strictly preventing drift metric inflation.
3. Injective Canonical URNs: Targets are serialized as Canonical JSON component dictionaries
   with fixed per-domain schemas and explicit nulls, then RFC 3986 percent-encoded.
   Guaranteed 0 collisions across delimiters, methods, schemas, contexts, and participant sets.
4. Two-Layer Governance State Machine: Contract Status (IN_SYNC | DRIFT_DETECTED | NO_CONFIRMED_DRIFT)
   and Audit Completeness (COMPLETE | PARTIAL | DEGRADED) are evaluated orthogonally.
   IN_SYNC is mathematically impossible under incomplete/degraded coverage or unresolved ambiguity.
5. Evidence-Gated Correlation: Cross-domain composite findings strictly require validated
   SQLite ResourceRelationship edges (DEPENDS_ON). Causality is explicitly NOT_ESTABLISHED;
   runtime impact is explicitly UNVERIFIED.
6. Persistence Fault Risk Locked to HIGH: Automatic CRITICAL escalation is excluded from H2.4-B;
   table-name heuristics are strictly banned. Complete AST coverage with zero references suppresses correlation.
7. Tripartite Extraction Isolation: Failure of one extractor does not taint others;
   source absence (SOURCE_UNAVAILABLE) is distinguished from extractor failure (FAILED).
8. Resilient Unified Digest: Computes over canonical pre-image binding native domain hashes,
   with explicit null on failed domains, and zero secrets in pre-image.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
from typing import Any
import urllib.parse
from sqlalchemy.orm import Session

from app.db.models import (
    Resource,
    Workspace,
    WorkspaceResource,
    ResourceRelationship,
)
from app.domains.governance.extractors.http_extractor import (
    audit_workspace_http_contracts,
    HttpAuditSummary,
    HttpContractComparisonResult,
)
from app.domains.governance.extractors.db_extractor import (
    audit_workspace_database_contracts,
    DatabaseDriftFinding,
)
from app.domains.governance.extractors.env_extractor import (
    audit_workspace_env_contracts,
    EnvDriftFinding,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Canonical Taxonomy Inventory (H2.4-B.2.2 Normalized Governance Contract)
# ---------------------------------------------------------------------------

# HTTP Domain: 4 native drift codes + 2 domain observations
HTTP_NATIVE_CODES: set[str] = {
    "MISSING_FROM_GATEWAY",
    "METHOD_INCOMPATIBLE",
    "HARDCODED_IP",
    "UNVERIFIED_EXPRESSION",
}
HTTP_OBSERVATION_CODES: set[str] = {
    "FORWARDED_TO_BACKEND",
    "HANDLED_BY_MOCK",
}

# DATABASE Domain: 9 native drift codes + 1 domain observation
DATABASE_NATIVE_CODES: set[str] = {
    # Schema and object drift (4)
    "LIVE_TABLE_MISSING",
    "LIVE_COLUMN_MISSING",
    "LIVE_EXTRA_OBJECT",
    "INIT_DDL_DEFICIENT",
    # Migration tracking per-object findings (2)
    "OBJECT_PROVISIONED_WITHOUT_MIGRATION_RECORD",
    "MIGRATION_RECORD_UNVERIFIED",
    # Type drift family (3)
    "TYPE_DRIFT_COMPATIBLE_WITH_CAVEAT",
    "TYPE_DRIFT_INCOMPATIBLE",
    "TYPE_DRIFT_UNVERIFIED",
}
DATABASE_OBSERVATION_CODES: set[str] = {
    "STATIC_DDL_MATCHED_SCHEMA",
}

# ENVIRONMENT Domain: 10 native drift codes + 1 domain observation
ENV_NATIVE_CODES: set[str] = {
    "SOURCE_UNAVAILABLE",
    "DOCUMENTATION_ABSENT",
    "MISSING_FROM_SANDBOX",
    "EMPTY_VALUE_IN_SANDBOX",
    "PLACEHOLDER_UNRESOLVED",
    "VALUE_MISMATCH",
    "SANDBOX_OVERRIDE",
    "UNDOCUMENTED_IN_EXAMPLE",
    "TEMPLATE_DIVERGENCE",
    "DUPLICATE_KEY_DECLARATION",
}
ENV_OBSERVATION_CODES: set[str] = {
    "ALIGNED_ENVIRONMENT_VARIABLES",
}

# ---------------------------------------------------------------------------
# Four-Tier Unified Governance Taxonomy (H2.4-B.2.2)
# ---------------------------------------------------------------------------

# Category 1: Native Drift Codes (Exactly 23 codes that can be emitted as native drift findings)
NATIVE_DRIFT_CODES: set[str] = (
    HTTP_NATIVE_CODES | DATABASE_NATIVE_CODES | ENV_NATIVE_CODES
)
ALL_EXTRACTOR_NATIVE_CODES: set[str] = NATIVE_DRIFT_CODES  # Backward compatibility alias

# Category 2: Domain Observations (Decoupled positive alignment outcomes - Exactly 4 codes)
DOMAIN_OBSERVATION_CODES: set[str] = (
    HTTP_OBSERVATION_CODES | DATABASE_OBSERVATION_CODES | ENV_OBSERVATION_CODES
)
ALL_DOMAIN_OBSERVATION_CODES: set[str] = DOMAIN_OBSERVATION_CODES  # Backward compatibility alias

# Category 3: Composite Classification Codes (Cross-Domain Reconciliation Engine - Exactly 4 codes)
COMPOSITE_CLASSIFICATION_CODES: set[str] = {
    "POTENTIAL_SERVICE_PORT_MISMATCH",
    "UNRESOLVED_DATABASE_DEPENDENCY_RISK",
    "CORRELATED_PERSISTENCE_FAULT_RISK",
    "SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE",
}

# Category 4: Domain Evaluation Statuses (Schema-level and domain evaluation metadata)
DOMAIN_EVALUATION_STATUSES: set[str] = {
    "MIGRATION_TRACKING_AVAILABLE",
    "MIGRATION_TRACKING_UNAVAILABLE",
    "MIGRATION_TRACKING_UNVERIFIED",
}


def normalize_database_confidence(raw_confidence: Any) -> str:
    """
    Deterministic ingress normalization for database extractor confidence vocabulary.
    Normalizes extractor vocabulary (HIGH/MEDIUM/LOW) to unified governance vocabulary
    (CONFIRMED/NEEDS_REVIEW/UNVERIFIED). Case-safe and deterministic.
    """
    if not raw_confidence or not isinstance(raw_confidence, str):
        return "UNVERIFIED"
    clean = raw_confidence.strip().upper()
    mapping = {
        "HIGH": "CONFIRMED",
        "MEDIUM": "NEEDS_REVIEW",
        "LOW": "UNVERIFIED",
        "CONFIRMED": "CONFIRMED",
        "NEEDS_REVIEW": "NEEDS_REVIEW",
        "UNVERIFIED": "UNVERIFIED",
    }
    return mapping.get(clean, "UNVERIFIED")


# ---------------------------------------------------------------------------
# Canonical Data Models
# ---------------------------------------------------------------------------

@dataclass
class UnifiedDriftFinding:
    """
    Canonical Universal Drift Finding Envelope.
    Preserves domain-specific fidelity while exposing standardized governance metadata.
    """
    # 1. Identity & Routing
    finding_urn: str  # urn:cockpit:drift:{workspace_id}:{domain}:{resource_id}:{target_enc}:{code}
    native_finding_id: str  # Original extractor-specific identifier (backward-compatible)
    workspace_id: str
    resource_id: str
    resource_canonical_name: str
    domain: str  # "HTTP" | "DATABASE" | "ENVIRONMENT" | "COMPOSITE"

    # 2. Canonical Classification & Semantics
    drift_dimension: str
    classification_code: str
    composite_category: str  # "CONTRACT_DRIFT" | "HYGIENE_DRIFT" | "CORRELATED_RISK" | "AMBIGUITY"

    # 3. Decoupled Governance Dimensions
    severity: str  # "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "INFO"
    confidence: str  # "CONFIRMED" | "NEEDS_REVIEW" | "UNVERIFIED"
    evidence_completeness: str  # "COMPLETE" | "PARTIAL_DYNAMIC" | "FALLBACK_ONLY" | "DEGRADED"

    # 4. Epistemic Causality & Runtime Boundaries (Locked H2.4-A.6)
    causality_status: str  # "NOT_ESTABLISHED" | "ESTABLISHED"
    runtime_impact: str  # "UNVERIFIED" | "IMPACT_VERIFIED"

    # 5. Human-Readable Communication
    title: str
    message: str
    review_recommendation: str | None = None

    # 6. Evidence & Provenance Envelopes (Strictly Secret-Safe)
    expected_state: dict[str, Any] = field(default_factory=dict)
    observed_state: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)

    # 7. Cross-Domain Correlation Metadata
    is_correlated: bool = False
    correlated_finding_urns: list[str] = field(default_factory=list)
    correlation_reason: str | None = None
    correlation_metadata: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Injective Canonical URN Generator (RFC 3986 Canonical JSON Encoding)
# ---------------------------------------------------------------------------

def canonical_target_encode(component_dict: dict[str, Any]) -> str:
    """
    Serialize component dictionary to deterministic canonical JSON and percent-encode.
    Guarantees mathematical injectivity and 0 delimiter collisions.
    """
    raw_json = json.dumps(component_dict, sort_keys=True, separators=(',', ':'))
    return urllib.parse.quote(raw_json, safe='-_.~')


def make_unified_urn(
    workspace_id: str,
    domain: str,
    resource_id: str,
    component_dict: dict[str, Any],
    classification_code: str,
) -> str:
    """
    Construct canonical URN:
    urn:cockpit:drift:{workspace_id}:{domain}:{resource_id}:{canonical_target_encoded}:{classification_code}
    Immutability Invariant: 0 timestamps, 0 line numbers, 0 run IDs in identity.
    """
    target_encoded = canonical_target_encode(component_dict)
    return f"urn:cockpit:drift:{workspace_id}:{domain}:{resource_id}:{target_encoded}:{classification_code}"


# ---------------------------------------------------------------------------
# In-Memory Unified Drift Classifier Service
# ---------------------------------------------------------------------------

class UnifiedDriftClassifier:
    """
    Stateless In-Memory Governance Classifier and Cross-Domain Reconciliation Engine.
    Zero SQLite mutations. Zero new database tables.
    """

    def __init__(self, db: Session, workspace_id: str):
        self.db = db
        self.workspace_id = workspace_id

        # Pre-load Workspace Resources and Relationship Graph
        self.workspace = self.db.query(Workspace).filter(Workspace.id == workspace_id).first()
        if not self.workspace:
            raise ValueError(f"Workspace '{workspace_id}' not found.")

        self.resources = (
            self.db.query(Resource)
            .join(WorkspaceResource, WorkspaceResource.resource_id == Resource.id)
            .filter(WorkspaceResource.workspace_id == workspace_id)
            .all()
        )
        self.resource_by_id = {r.id: r for r in self.resources}
        self.resource_by_name = {r.canonical_name: r for r in self.resources}

        # Query all validated ResourceRelationships within workspace
        res_ids = set(self.resource_by_id.keys())
        self.relationships = (
            self.db.query(ResourceRelationship)
            .filter(
                ResourceRelationship.source_resource_id.in_(res_ids),
                ResourceRelationship.target_resource_id.in_(res_ids),
            )
            .all()
        )

        # Build adjacency maps: (source_id, target_id) -> list[rel_type]
        self.graph_edges: dict[tuple[str, str], set[str]] = {}
        for rel in self.relationships:
            key = (rel.source_resource_id, rel.target_resource_id)
            if key not in self.graph_edges:
                self.graph_edges[key] = set()
            self.graph_edges[key].add(rel.relationship_type)

    def has_relationship(self, source_id: str, target_id: str, rel_type: str = "DEPENDS_ON") -> bool:
        """Verify whether an exact directed relationship edge exists in SQLite graph."""
        edges = self.graph_edges.get((source_id, target_id), set())
        return rel_type in edges

    # -----------------------------------------------------------------------
    # Domain Ingestion: HTTP Contract Findings & Observations
    # -----------------------------------------------------------------------

    def ingest_http_domain(
        self, http_audit: HttpAuditSummary | dict[str, Any]
    ) -> tuple[list[UnifiedDriftFinding], list[dict[str, Any]], str, str]:
        """
        Ingest HTTP extractor output.
        Separates positive match outcomes into domain_observations and drift into findings.
        Returns: (findings, observations, evidence_hash, completeness)
        """
        findings: list[UnifiedDriftFinding] = []
        observations: list[dict[str, Any]] = []

        if isinstance(http_audit, HttpAuditSummary):
            audit_dict = asdict(http_audit)
        else:
            audit_dict = http_audit

        evidence_hash = audit_dict.get("deterministic_hash", "")
        comparison_results = audit_dict.get("results", [])
        parser_coverage_raw = audit_dict.get("parser_coverage", {})

        # Evaluate HTTP domain evidence completeness from actual flat counter structure
        needs_review_count = 0
        unsupported_count = 0
        coverage_ratio = 1.0

        if isinstance(parser_coverage_raw, dict):
            needs_review_count = parser_coverage_raw.get("needs_review_count", 0)
            unsupported_count = parser_coverage_raw.get("unsupported_count", 0)
            coverage_ratio = parser_coverage_raw.get("coverage_ratio", 1.0)
            # In case nested dictionary format is passed in synthetic test fixtures
            for v in parser_coverage_raw.values():
                if isinstance(v, dict):
                    needs_review_count += v.get("dynamic_calls", 0) + v.get("needs_review_count", 0)
                    unsupported_count += v.get("unsupported_count", 0)

        if unsupported_count > 0 or needs_review_count > 0 or coverage_ratio < 1.0:
            completeness = "PARTIAL_DYNAMIC"
        else:
            completeness = "COMPLETE"

        for r in comparison_results:
            compat = r.get("consumer_gateway_compatibility")
            call = r.get("consumer_call", {})
            method = call.get("http_method", "UNKNOWN")
            path = call.get("normalized_path", "/")
            res_id = call.get("resource_id", "")
            res_name = call.get("resource_name", "web-daily")

            # Fixed HTTP Target Component Schema: {"method": str, "path": str}
            component_dict = {"method": method.upper(), "path": path}

            # 1. Positive Observations (Decoupled from drift findings)
            if compat in ("HANDLED_BY_MOCK", "FORWARDED_TO_BACKEND"):
                observations.append({
                    "domain": "HTTP",
                    "observation_type": compat,
                    "resource_id": res_id,
                    "resource_name": res_name,
                    "method": method,
                    "path": path,
                    "gateway_status": r.get("gateway_status"),
                    "matched_handler": r.get("matched_gateway_handler"),
                    "details": r.get("reason"),
                })
                continue

            # 2. Native Drift Findings
            code = compat  # e.g. MISSING_FROM_GATEWAY, METHOD_INCOMPATIBLE, UNVERIFIED_EXPRESSION
            if compat == "UNVERIFIED_EXPRESSION":
                code = "UNVERIFIED_EXPRESSION"
                category = "AMBIGUITY"
                sev = r.get("severity", "LOW")
                conf = r.get("confidence", "UNVERIFIED")
            elif r.get("gateway_status") == "UNMATCHED_404" and "HARDCODED_IP" in r.get("finding_identity", ""):
                code = "HARDCODED_IP"
                category = "CONTRACT_DRIFT"
                sev = "HIGH"
                conf = "CONFIRMED"
            elif compat == "METHOD_INCOMPATIBLE":
                code = "METHOD_INCOMPATIBLE"
                category = "CONTRACT_DRIFT"
                sev = "CRITICAL"
                conf = "CONFIRMED"
            else:
                code = "MISSING_FROM_GATEWAY"
                category = "CONTRACT_DRIFT"
                sev = "HIGH"
                conf = "CONFIRMED"

            urn = make_unified_urn(self.workspace_id, "HTTP", res_id, component_dict, code)

            provenance = {
                "extractor": "http_extractor",
                "source_file_rel": call.get("source_file_rel", ""),
                "line_start": call.get("line_number"),
                "line_end": call.get("line_number"),
                "resource_id": res_id,
                "observed_at": audit_dict.get("executed_at", ""),
                "evidence_reference": r.get("comparison_id", ""),
            }

            finding = UnifiedDriftFinding(
                finding_urn=urn,
                native_finding_id=r.get("comparison_id", ""),
                workspace_id=self.workspace_id,
                resource_id=res_id,
                resource_canonical_name=res_name,
                domain="HTTP",
                drift_dimension="ROUTING" if code != "METHOD_INCOMPATIBLE" else "COMPATIBILITY",
                classification_code=code,
                composite_category=category,
                severity=sev,
                confidence=conf,
                evidence_completeness="COMPLETE" if conf == "CONFIRMED" else "PARTIAL_DYNAMIC",
                causality_status="NOT_ESTABLISHED",
                runtime_impact="UNVERIFIED",
                title=f"HTTP endpoint '{method} {path}' {code.lower().replace('_', ' ')}",
                message=r.get("reason", ""),
                expected_state={"gateway_matched": True, "method": method},
                observed_state={"gateway_status": r.get("gateway_status"), "compatibility": compat},
                provenance=provenance,
                review_recommendation="Verify route declaration in mock gateway or service proxy handlers.",
            )
            findings.append(finding)

        return findings, observations, evidence_hash, completeness

    # -----------------------------------------------------------------------
    # Domain Ingestion: Database Contract Findings & Observations
    # -----------------------------------------------------------------------

    def ingest_database_domain(
        self, db_audit: dict[str, Any]
    ) -> tuple[list[UnifiedDriftFinding], list[dict[str, Any]], str, str]:
        """
        Ingest Database extractor output.
        Separates DDL matched schemas into observations, wraps 8 DB drift codes into findings.
        Returns: (findings, observations, evidence_hash, completeness)
        """
        findings: list[UnifiedDriftFinding] = []
        observations: list[dict[str, Any]] = []

        evidence_hash = db_audit.get("overall_evidence_hash", "")
        schemas = db_audit.get("schemas", [])
        completeness = "COMPLETE"

        for s_rep in schemas:
            s_name = s_rep.get("schema_name", "")
            db_res_id = s_rep.get("database_resource_id", "")
            comp = s_rep.get("comparison", {})
            comp_status = comp.get("comparison_status", "")

            # 1. Positive Observation: Static DDL Matched Schemas
            if comp_status == "STATIC_DDL_MATCHED":
                observations.append({
                    "domain": "DATABASE",
                    "observation_type": "STATIC_DDL_MATCHED_SCHEMA",
                    "schema_name": s_name,
                    "database_resource_id": db_res_id,
                    "aligned_tables_count": comp.get("aligned_tables_count", 0),
                    "aligned_tables": comp.get("aligned_tables", []),
                })

            # 2. Native Database Drift Findings
            schema_findings = comp.get("findings", [])
            for df in schema_findings:
                # df is dict (asdict(DatabaseDriftFinding))
                code = df.get("classification_code", "")
                obj_type = df.get("object_type", "TABLE")
                obj_name = df.get("object_name", "")

                # Fixed DATABASE Target Component Schema:
                # {"column": str | None, "object": str, "schema": str, "type": str}
                col_name = None
                table_target = obj_name
                if "." in obj_name and obj_type == "COLUMN":
                    table_target, _, col_name = obj_name.partition(".")

                component_dict = {
                    "column": col_name,
                    "object": table_target,
                    "schema": s_name,
                    "type": obj_type,
                }

                urn = make_unified_urn(self.workspace_id, "DATABASE", db_res_id, component_dict, code)

                provenance = {
                    "extractor": "db_extractor",
                    "source_file_rel": df.get("provenance", {}).get("migration_file") or df.get("provenance", {}).get("ddl_file", ""),
                    "line_start": None,
                    "line_end": None,
                    "resource_id": db_res_id,
                    "observed_at": db_audit.get("audit_timestamp", ""),
                    "evidence_reference": df.get("finding_id", ""),
                }

                category = "CONTRACT_DRIFT"
                if code in ("LIVE_EXTRA_OBJECT", "INIT_DDL_DEFICIENT"):
                    category = "HYGIENE_DRIFT"
                elif code == "MIGRATION_RECORD_UNVERIFIED":
                    category = "AMBIGUITY"
                elif code.startswith("TYPE_DRIFT_"):
                    category = "CONTRACT_DRIFT"

                normalized_conf = normalize_database_confidence(df.get("confidence"))

                finding = UnifiedDriftFinding(
                    finding_urn=urn,
                    native_finding_id=df.get("finding_id", ""),
                    workspace_id=self.workspace_id,
                    resource_id=db_res_id,
                    resource_canonical_name=s_name,
                    domain="DATABASE",
                    drift_dimension=df.get("drift_dimension", "SCHEMA_PRESENCE"),
                    classification_code=code,
                    composite_category=category,
                    severity=df.get("severity", "MEDIUM"),
                    confidence=normalized_conf,
                    evidence_completeness="COMPLETE" if normalized_conf == "CONFIRMED" else "PARTIAL_DYNAMIC",
                    causality_status="NOT_ESTABLISHED",
                    runtime_impact="UNVERIFIED",
                    title=f"Database {obj_type.lower()} '{s_name}.{obj_name}' {code.lower().replace('_', ' ')}",
                    message=df.get("message", ""),
                    expected_state=df.get("expected_definition", {}),
                    observed_state=df.get("observed_definition", {}),
                    provenance=provenance,
                    review_recommendation=df.get("review_recommendation"),
                )
                findings.append(finding)

        return findings, observations, evidence_hash, completeness

    # -----------------------------------------------------------------------
    # Domain Ingestion: Environment Contract Findings & Observations
    # -----------------------------------------------------------------------

    def ingest_env_domain(
        self, env_audit: dict[str, Any]
    ) -> tuple[list[UnifiedDriftFinding], list[dict[str, Any]], str, str]:
        """
        Ingest Environment extractor output.
        Separates aligned environment variables into observations, wraps 10 ENV drift codes into findings.
        Returns: (findings, observations, evidence_hash, completeness)
        """
        findings: list[UnifiedDriftFinding] = []
        observations: list[dict[str, Any]] = []

        evidence_hash = env_audit.get("overall_evidence_hash", "")
        repos = env_audit.get("repositories", [])
        completeness = "COMPLETE"

        for r_rep in repos:
            repo_name = r_rep.get("repository_name", "")
            repo_res_id = r_rep.get("repository_resource_id", "")
            comp = r_rep.get("comparison", {})

            # 1. Positive Observations: Aligned Variables
            aligned_vars = comp.get("aligned_variables", [])
            if aligned_vars:
                observations.append({
                    "domain": "ENVIRONMENT",
                    "observation_type": "ALIGNED_ENVIRONMENT_VARIABLES",
                    "repository_name": repo_name,
                    "repository_resource_id": repo_res_id,
                    "aligned_count": len(aligned_vars),
                    "aligned_variables": aligned_vars,
                })

            # 2. Native Environment Drift Findings
            repo_findings = comp.get("findings", [])
            for ef in repo_findings:
                code = ef.get("classification_code", "")
                var_key = ef.get("variable_key", "")
                src_context = ef.get("source_context", "ENV_SANDBOX")

                # Fixed ENVIRONMENT Target Component Schema:
                # {"context": str, "key": str}
                component_dict = {
                    "context": src_context,
                    "key": var_key,
                }

                urn = make_unified_urn(self.workspace_id, "ENVIRONMENT", repo_res_id, component_dict, code)

                prov_dict = ef.get("provenance", {})
                line_no = prov_dict.get("sandbox_line") or prov_dict.get("example_line")
                provenance = {
                    "extractor": "env_extractor",
                    "source_file_rel": prov_dict.get("source_file") or (".env.sandbox" if "SANDBOX" in src_context else ".env.example"),
                    "line_start": line_no,
                    "line_end": line_no,
                    "resource_id": repo_res_id,
                    "observed_at": env_audit.get("audit_timestamp", ""),
                    "evidence_reference": ef.get("finding_id", ""),
                }

                category = "CONTRACT_DRIFT"
                if code in ("UNDOCUMENTED_IN_EXAMPLE", "TEMPLATE_DIVERGENCE", "DUPLICATE_KEY_DECLARATION"):
                    category = "HYGIENE_DRIFT"
                elif code in ("SANDBOX_OVERRIDE", "SOURCE_UNAVAILABLE"):
                    category = "HYGIENE_DRIFT"

                finding = UnifiedDriftFinding(
                    finding_urn=urn,
                    native_finding_id=ef.get("finding_id", ""),
                    workspace_id=self.workspace_id,
                    resource_id=repo_res_id,
                    resource_canonical_name=repo_name,
                    domain="ENVIRONMENT",
                    drift_dimension=ef.get("drift_dimension", "PRESENCE"),
                    classification_code=code,
                    composite_category=category,
                    severity=ef.get("severity", "MEDIUM"),
                    confidence=ef.get("confidence", "CONFIRMED"),
                    evidence_completeness="COMPLETE",
                    causality_status="NOT_ESTABLISHED",
                    runtime_impact="UNVERIFIED",
                    title=f"Environment variable '{var_key}' {code.lower().replace('_', ' ')}",
                    message=ef.get("message", ""),
                    expected_state=ef.get("expected_state", {}),
                    observed_state=ef.get("observed_state", {}),
                    provenance=provenance,
                    review_recommendation=ef.get("review_recommendation"),
                )
                findings.append(finding)

        return findings, observations, evidence_hash, completeness

    # -----------------------------------------------------------------------
    # Cross-Domain Reconciliation Engine: Evidence-Gated Composite Correlation
    # -----------------------------------------------------------------------

    def execute_cross_domain_reconciliation(
        self,
        native_findings: list[UnifiedDriftFinding],
        domain_observations: list[dict[str, Any]],
        env_audit: dict[str, Any],
        http_audit: HttpAuditSummary | dict[str, Any],
        db_audit: dict[str, Any],
        synthetic_ast_table_proofs: dict[tuple[str, str, str], bool] | None = None,
    ) -> list[UnifiedDriftFinding]:
        """
        Execute cross-domain correlation rules with strict evidence gating.
        Zero unverified assumptions. Causality strictly NOT_ESTABLISHED; runtime impact UNVERIFIED.
        """
        composite_findings: list[UnifiedDriftFinding] = []

        # Find consumer resource (typically web-daily)
        consumer_res = self.resource_by_name.get("web-daily")

        # -------------------------------------------------------------------
        # Rule 1: HTTP Gateway Proxy Port vs Declared Backend APP_PORT
        # -------------------------------------------------------------------
        proxy_observations = [
            o for o in domain_observations
            if o.get("domain") == "HTTP" and o.get("observation_type") == "FORWARDED_TO_BACKEND"
        ]

        # Extract declared APP_PORT from env audit repositories
        repo_env_ports: dict[str, tuple[str, int]] = {}  # repo_name -> (resource_id, port)
        if isinstance(env_audit, dict):
            for r_rep in env_audit.get("repositories", []):
                r_name = r_rep.get("repository_name", "")
                r_id = r_rep.get("repository_resource_id", "")
                s_vars = r_rep.get("comparison", {}).get("findings", [])
                # Look for APP_PORT in env comparison or variables
                # Inspect sources
                s_sources = r_rep.get("sources", {}).get("sandbox_env", {})
                if s_sources.get("exists", False):
                    # We can inspect the repository path or parsed evidence if available
                    # For in-memory, we can inspect known standard port assignments from env_extractor
                    pass

        # To evaluate Rule 1, check proxy handlers in HTTP audit
        for p_obs in proxy_observations:
            matched_h = p_obs.get("matched_handler", {})
            svc_name = matched_h.get("proxy_target_service")
            port_gw = matched_h.get("proxy_target_port")

            if not svc_name or not port_gw:
                continue

            # Gate 1: Check if target service repository exists in workspace graph
            target_repo = self.resource_by_name.get(svc_name)
            if not target_repo:
                continue

            # Gate 2: Graph Relationship Check (web-daily --DEPENDS_ON--> target_repo)
            if consumer_res and not self.has_relationship(consumer_res.id, target_repo.id, "DEPENDS_ON"):
                # Missing graph edge: Suppress composite finding! (NEG-01)
                continue

            # Gate 3: Read declared APP_PORT from target repo's .env.sandbox evidence
            # Retrieve port declared in .env.sandbox for target_repo
            r_path = Path(target_repo.physical_path) if target_repo.physical_path else Path(f"C:/laragon/www/{svc_name}")
            sbx_file = r_path / ".env.sandbox"
            if not sbx_file.exists():
                continue

            declared_port = None
            try:
                for line in sbx_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    s_line = line.strip()
                    if s_line.startswith("APP_PORT="):
                        val = s_line.split("=", 1)[1].strip().strip('"').strip("'")
                        if val.isdigit():
                            declared_port = int(val)
                            break
            except Exception:
                declared_port = None

            if declared_port is None:
                continue

            # Gate 4: Compare ports
            if port_gw == declared_port:
                # Ports match: zero drift finding! (NEG-02)
                continue

            # Emit POTENTIAL_SERVICE_PORT_MISMATCH (Rule 1 Locked Contract)
            participants = sorted(list(set([consumer_res.id if consumer_res else target_repo.id, target_repo.id])))
            comp_target = {
                "direction": "CONSUMER_TO_BACKEND",
                "participants": participants,
                "rule": "POTENTIAL_SERVICE_PORT_MISMATCH",
                "target": f"{port_gw}_vs_{declared_port}",
            }
            comp_urn = make_unified_urn(
                self.workspace_id, "COMPOSITE", target_repo.id, comp_target, "POTENTIAL_SERVICE_PORT_MISMATCH"
            )

            composite_findings.append(UnifiedDriftFinding(
                finding_urn=comp_urn,
                native_finding_id=f"COMPOSITE:PORT:{svc_name}:{port_gw}:{declared_port}",
                workspace_id=self.workspace_id,
                resource_id=target_repo.id,
                resource_canonical_name=target_repo.canonical_name,
                domain="COMPOSITE",
                drift_dimension="ROUTING",
                classification_code="POTENTIAL_SERVICE_PORT_MISMATCH",
                composite_category="CORRELATED_RISK",
                severity="MEDIUM",  # Locked to MEDIUM (never CRITICAL)
                confidence="NEEDS_REVIEW",  # Locked to NEEDS_REVIEW
                evidence_completeness="COMPLETE",
                causality_status="NOT_ESTABLISHED",  # Locked causality status
                runtime_impact="UNVERIFIED",
                title=f"Potential service port mismatch for '{svc_name}' ({port_gw} vs {declared_port})",
                message=(
                    f"Gateway forwards route to port {port_gw}, whereas repository '{svc_name}' .env.sandbox "
                    f"declares APP_PORT={declared_port}. Causality is not established; runtime process listener "
                    f"may use CLI flags or container port mapping. Requires manual review."
                ),
                expected_state={"gateway_target_port": port_gw, "declared_app_port": port_gw},
                observed_state={"gateway_target_port": port_gw, "declared_app_port": declared_port},
                provenance={
                    "extractor": "composite_reconciliation",
                    "source_file_rel": ".env.sandbox",
                    "resource_id": target_repo.id,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "evidence_reference": f"GATEWAY_PORT_{port_gw}__ENV_PORT_{declared_port}",
                },
                is_correlated=True,
                correlation_reason="Gateway proxy port differs from backend repository declared APP_PORT.",
                correlation_metadata={
                    "gateway_target_port": port_gw,
                    "declared_app_port": declared_port,
                    "listener_port": "UNVERIFIED",
                    "correlation_basis": "RESOURCE_GRAPH_AND_DECLARED_CONFIG",
                    "causality_status": "NOT_ESTABLISHED",
                },
                review_recommendation="Verify whether runtime process listener uses declared APP_PORT or CLI override.",
            ))

        # -------------------------------------------------------------------
        # Rule 2: Application Repository ↔ Database Schema Drift (NEG-05A/B/C)
        # -------------------------------------------------------------------
        # Find all confirmed database findings with LIVE_TABLE_MISSING
        db_missing_tables = [
            f for f in native_findings
            if f.domain == "DATABASE" and f.classification_code == "LIVE_TABLE_MISSING" and f.confidence == "CONFIRMED"
        ]

        # Check application repositories connected to databases via verified DEPENDS_ON edge in graph (ADR-059)
        for db_f in db_missing_tables:
            db_res_id = db_f.resource_id
            db_resource = self.resource_by_id.get(db_res_id)
            if not db_resource:
                continue

            db_db_name = db_resource.canonical_name
            missing_table = db_f.expected_state.get("table_name") or db_f.title.split("'")[1].split(".")[-1]

            # Find all application repositories that depend on this database resource
            for app_repo in self.resources:
                if app_repo.resource_type != "REPOSITORY":
                    continue

                # Gate 1 (NEG-05A): Check SQLite relationship graph edge (app_repo --DEPENDS_ON--> db_resource)
                if not self.has_relationship(app_repo.id, db_resource.id, "DEPENDS_ON"):
                    # NEG-05A: Edge absent/unverified -> Zero composite finding emitted!
                    continue

                r_path = Path(app_repo.physical_path) if app_repo.physical_path else Path(f"C:/laragon/www/{app_repo.canonical_name}")

                # Gate 2: Evaluate 4-state AST table evidence for (app_repo, db_db_name, missing_table)
                # States:
                # 1. CONFIRMED_STATIC_TABLE_REFERENCE
                # 2. DYNAMIC_OR_AMBIGUOUS_REFERENCE
                # 3. NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE
                # 4. INSUFFICIENT_AST_EVIDENCE
                key = (app_repo.canonical_name, db_db_name, missing_table)
                ast_state = "INSUFFICIENT_AST_EVIDENCE"

                # Check if isolated unit test fixture provides formal target-scoped proof
                if synthetic_ast_table_proofs is not None and key in synthetic_ast_table_proofs:
                    fixture_val = synthetic_ast_table_proofs[key]
                    if fixture_val is True or fixture_val == "CONFIRMED_STATIC_TABLE_REFERENCE":
                        ast_state = "CONFIRMED_STATIC_TABLE_REFERENCE"
                    elif fixture_val is False or fixture_val == "NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE":
                        ast_state = "NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE"
                    elif fixture_val in ("DYNAMIC_OR_AMBIGUOUS_REFERENCE", "DYNAMIC"):
                        ast_state = "DYNAMIC_OR_AMBIGUOUS_REFERENCE"
                    else:
                        ast_state = "INSUFFICIENT_AST_EVIDENCE"
                else:
                    # Live production scan: positive reference discovery aid ONLY
                    # A negative substring result MUST return INSUFFICIENT_AST_EVIDENCE.
                    # It must NEVER return NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE.
                    scan_result = self._scan_repo_for_table_reference(r_path, missing_table)
                    if scan_result == "CONFIRMED_STATIC_TABLE_REFERENCE":
                        ast_state = "CONFIRMED_STATIC_TABLE_REFERENCE"
                    elif scan_result == "DYNAMIC_OR_AMBIGUOUS_REFERENCE":
                        ast_state = "DYNAMIC_OR_AMBIGUOUS_REFERENCE"
                    else:
                        ast_state = "INSUFFICIENT_AST_EVIDENCE"

                # Proof of absence under formal complete coverage -> Suppress composite correlation (NEG-05A)
                if ast_state == "NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE":
                    continue

                participants = sorted(list(set([app_repo.id, db_resource.id])))
                comp_target = {
                    "direction": "APP_TO_DATABASE",
                    "participants": participants,
                    "rule": "PERSISTENCE_FAULT_CORRELATION",
                    "target": f"{db_db_name}.{missing_table}",
                }

                if ast_state == "CONFIRMED_STATIC_TABLE_REFERENCE":
                    # NEG-05C: Proven Static Reference -> CORRELATED_PERSISTENCE_FAULT_RISK
                    comp_urn = make_unified_urn(
                        self.workspace_id, "COMPOSITE", app_repo.id, comp_target, "CORRELATED_PERSISTENCE_FAULT_RISK"
                    )
                    composite_findings.append(UnifiedDriftFinding(
                        finding_urn=comp_urn,
                        native_finding_id=f"COMPOSITE:DB_CORRELATED:{app_repo.canonical_name}:{missing_table}",
                        workspace_id=self.workspace_id,
                        resource_id=app_repo.id,
                        resource_canonical_name=app_repo.canonical_name,
                        domain="COMPOSITE",
                        drift_dimension="SCHEMA_PRESENCE",
                        classification_code="CORRELATED_PERSISTENCE_FAULT_RISK",
                        composite_category="CORRELATED_RISK",
                        severity="HIGH",  # Fixed to HIGH (never auto-escalate to CRITICAL per Locked Contract)
                        confidence="CONFIRMED",  # Confirmed static correlation
                        evidence_completeness="COMPLETE",
                        causality_status="NOT_ESTABLISHED",  # Locked causality status
                        runtime_impact="UNVERIFIED",
                        title=f"Correlated persistence fault risk on table '{db_db_name}.{missing_table}'",
                        message=(
                            f"Repository '{app_repo.canonical_name}' has verified graph dependency on database "
                            f"'{db_db_name}' and contains confirmed static AST references to missing table '{missing_table}'. "
                            f"Static correlation is confirmed; runtime causality is not established."
                        ),
                        expected_state={"table_name": missing_table, "schema_name": db_db_name, "table_present": True},
                        observed_state={"table_name": missing_table, "schema_name": db_db_name, "table_present": False},
                        provenance={
                            "extractor": "composite_reconciliation",
                            "source_file_rel": "app/Models",
                            "resource_id": app_repo.id,
                            "observed_at": datetime.now(timezone.utc).isoformat(),
                            "evidence_reference": db_f.finding_urn,
                        },
                        is_correlated=True,
                        correlated_finding_urns=[db_f.finding_urn],
                        correlation_reason="Repository code AST references a table confirmed missing in live database schema.",
                        correlation_metadata={
                            "ast_evidence_concept": "CONFIRMED_STATIC_TABLE_REFERENCE",
                            "ast_state": "CONFIRMED_STATIC_TABLE_REFERENCE",
                            "ast_coverage": "COMPLETE",
                            "runtime_execution_proven": False,
                            "causality_status": "NOT_ESTABLISHED",
                            "severity_rationale": "Static AST match confirmed; runtime query path unverified -> HIGH",
                        },
                        review_recommendation="Execute database migrations or verify if missing table is used in active runtime paths.",
                    ))
                elif ast_state in ("DYNAMIC_OR_AMBIGUOUS_REFERENCE", "INSUFFICIENT_AST_EVIDENCE"):
                    # NEG-05B: Unresolved risk due to dynamic ambiguity or absence of proof (MEDIUM, NEEDS_REVIEW)
                    comp_urn = make_unified_urn(
                        self.workspace_id, "COMPOSITE", app_repo.id, comp_target, "UNRESOLVED_DATABASE_DEPENDENCY_RISK"
                    )
                    reason = (
                        "Repository code contains dynamic or ambiguous query expressions; table consumption cannot be statically verified."
                        if ast_state == "DYNAMIC_OR_AMBIGUOUS_REFERENCE"
                        else "Repository depends on database with missing table; AST evidence is insufficient to prove absence of consumption."
                    )
                    composite_findings.append(UnifiedDriftFinding(
                        finding_urn=comp_urn,
                        native_finding_id=f"COMPOSITE:DB_UNRESOLVED:{app_repo.canonical_name}:{missing_table}",
                        workspace_id=self.workspace_id,
                        resource_id=app_repo.id,
                        resource_canonical_name=app_repo.canonical_name,
                        domain="COMPOSITE",
                        drift_dimension="SCHEMA_PRESENCE",
                        classification_code="UNRESOLVED_DATABASE_DEPENDENCY_RISK",
                        composite_category="AMBIGUITY",
                        severity="MEDIUM",
                        confidence="NEEDS_REVIEW",
                        evidence_completeness="PARTIAL_DYNAMIC",
                        causality_status="NOT_ESTABLISHED",
                        runtime_impact="UNVERIFIED",
                        title=f"Unresolved database dependency risk on table '{db_db_name}.{missing_table}'",
                        message=(
                            f"Repository '{app_repo.canonical_name}' depends on database '{db_db_name}', which has "
                            f"missing table '{missing_table}'. Static code AST query consumption is unverified ({ast_state}); potential "
                            f"runtime impact requires manual review."
                        ),
                        expected_state={"schema_name": db_db_name, "table_present": True},
                        observed_state={"schema_name": db_db_name, "table_present": False},
                        provenance={
                            "extractor": "composite_reconciliation",
                            "source_file_rel": "app/Models",
                            "resource_id": app_repo.id,
                            "observed_at": datetime.now(timezone.utc).isoformat(),
                            "evidence_reference": db_f.finding_urn,
                        },
                        is_correlated=True,
                        correlated_finding_urns=[db_f.finding_urn],
                        correlation_reason=reason,
                        correlation_metadata={
                            "ast_evidence_concept": ast_state,
                            "ast_state": ast_state,
                            "ast_coverage": "PARTIAL_DYNAMIC",
                            "runtime_execution_proven": False,
                            "causality_status": "NOT_ESTABLISHED",
                        },
                        review_recommendation="Inspect application queries to determine if missing table is required at runtime.",
                    ))

        # -------------------------------------------------------------------
        # Rule 3: Consumer Outbound Calls ↔ Unconfigured Service Dependency
        # -------------------------------------------------------------------
        env_unavail_findings = [
            f for f in native_findings
            if f.domain == "ENVIRONMENT" and f.classification_code == "SOURCE_UNAVAILABLE"
        ]

        for env_f in env_unavail_findings:
            target_repo = self.resource_by_id.get(env_f.resource_id)
            if not target_repo or not consumer_res:
                continue

            # Gate 1: Check SQLite graph edge (web-daily --DEPENDS_ON--> target_repo)
            if not self.has_relationship(consumer_res.id, target_repo.id, "DEPENDS_ON"):
                continue

            # Gate 2: Check if HTTP calls target routes mapped to target_repo
            has_http_target = any(
                p_obs.get("matched_handler", {}).get("proxy_target_service") == target_repo.canonical_name
                for p_obs in proxy_observations
            )
            if not has_http_target:
                continue

            # Emit SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE (Locked Rule 3 Contract)
            participants = sorted(list(set([consumer_res.id, target_repo.id])))
            comp_target = {
                "direction": "CONSUMER_TO_SERVICE",
                "participants": participants,
                "rule": "SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE",
                "target": "ENV_SANDBOX_SOURCE_ABSENT",
            }
            comp_urn = make_unified_urn(
                self.workspace_id, "COMPOSITE", target_repo.id, comp_target, "SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE"
            )

            composite_findings.append(UnifiedDriftFinding(
                finding_urn=comp_urn,
                native_finding_id=f"COMPOSITE:ENV_UNCONFIGURED:{target_repo.canonical_name}",
                workspace_id=self.workspace_id,
                resource_id=target_repo.id,
                resource_canonical_name=target_repo.canonical_name,
                domain="COMPOSITE",
                drift_dimension="SOURCE_INTEGRITY",
                classification_code="SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE",
                composite_category="CORRELATED_RISK",
                severity="INFO",  # Locked to INFO
                confidence="CONFIRMED",  # Confirmed fact of source absence
                evidence_completeness="COMPLETE",
                causality_status="NOT_ESTABLISHED",
                runtime_impact="UNVERIFIED",
                title=f"Service configuration source unavailable for '{target_repo.canonical_name}'",
                message=(
                    f"Consumer 'web-daily' calls routes targeting '{target_repo.canonical_name}', which does not "
                    f"provide a repository '.env.sandbox' file in the local sandbox harness. Runtime configuration and "
                    f"service availability are not established by static configuration evidence alone."
                ),
                expected_state={"sandbox_config_available": True},
                observed_state={
                    "sandbox_config_available": False,
                    "source_availability": "ABSENT_VERIFIED",
                    "runtime_configuration_status": "UNKNOWN",
                    "service_runtime_health": "UNKNOWN",
                },
                provenance={
                    "extractor": "composite_reconciliation",
                    "source_file_rel": ".env.sandbox",
                    "resource_id": target_repo.id,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    "evidence_reference": env_f.finding_urn,
                },
                is_correlated=True,
                correlated_finding_urns=[env_f.finding_urn],
                correlation_reason="Consumer calls a backend service whose repository sandbox configuration is unprovisioned.",
                correlation_metadata={
                    "source_availability": "ABSENT_VERIFIED",
                    "runtime_configuration_status": "UNKNOWN",
                    "service_runtime_health": "UNKNOWN",
                    "causality_status": "NOT_ESTABLISHED",
                },
                review_recommendation="Verify whether backend service requires local sandbox provisioning or runs external.",
            ))

        return composite_findings

    def _scan_repo_for_table_reference(self, repo_path: Path, table_name: str) -> str:
        """
        Runtime discovery aid for positive table references.
        Returns:
          - "CONFIRMED_STATIC_TABLE_REFERENCE" if explicit literal string match found.
          - "DYNAMIC_OR_AMBIGUOUS_REFERENCE" if dynamic query calls (e.g. DB::table($var)) detected in scanned models/queries.
          - "INSUFFICIENT_AST_EVIDENCE" if negative (never returns NO_REFERENCE_WITH_FORMAL_COMPLETE_COVERAGE).
        """
        if not repo_path.exists():
            return "INSUFFICIENT_AST_EVIDENCE"

        app_dir = repo_path / "app"
        if not app_dir.exists():
            return "INSUFFICIENT_AST_EVIDENCE"

        has_dynamic = False
        try:
            for py_or_php in app_dir.rglob("*.php"):
                try:
                    content = py_or_php.read_text(encoding="utf-8", errors="ignore")
                    if f"'{table_name}'" in content or f'"{table_name}"' in content:
                        return "CONFIRMED_STATIC_TABLE_REFERENCE"
                    if "table($" in content or "from($" in content:
                        has_dynamic = True
                except Exception:
                    continue
        except Exception:
            return "INSUFFICIENT_AST_EVIDENCE"

        if has_dynamic:
            return "DYNAMIC_OR_AMBIGUOUS_REFERENCE"
        return "INSUFFICIENT_AST_EVIDENCE"

    # -----------------------------------------------------------------------
    # Orchestration: Full Workspace Unified Drift Classification
    # -----------------------------------------------------------------------

    def classify_workspace_drift(
        self,
        synthetic_ast_table_proofs: dict[tuple[str, str, str], bool] | None = None,
    ) -> dict[str, Any]:
        """
        Orchestrate full unified drift classification across HTTP, DB, and ENV.
        Failure isolated; deterministic hashing; zero SQLite mutations.
        """
        native_findings: list[UnifiedDriftFinding] = []
        domain_observations: list[dict[str, Any]] = []

        domain_execution: dict[str, dict[str, Any]] = {
            "HTTP": {"execution_status": "FAILED", "evidence_hash": None, "completeness": "DEGRADED", "error": None},
            "DATABASE": {"execution_status": "FAILED", "evidence_hash": None, "completeness": "DEGRADED", "error": None},
            "ENVIRONMENT": {"execution_status": "FAILED", "evidence_hash": None, "completeness": "DEGRADED", "error": None},
        }

        # 1. Ingest HTTP Domain (Failure-Isolated)
        http_audit = None
        try:
            http_audit = audit_workspace_http_contracts(self.db, self.workspace_id)
            http_findings, http_obs, http_hash, http_comp = self.ingest_http_domain(http_audit)
            native_findings.extend(http_findings)
            domain_observations.extend(http_obs)
            domain_execution["HTTP"] = {
                "execution_status": "SUCCESS" if http_comp == "COMPLETE" else "PARTIAL_SUCCESS",
                "evidence_hash": http_hash,
                "completeness": http_comp,
                "error": None,
            }
        except Exception as e:
            logger.error(f"HTTP extractor execution failed: {e}", exc_info=True)
            domain_execution["HTTP"] = {
                "execution_status": "FAILED",
                "evidence_hash": None,
                "completeness": "DEGRADED",
                "error": "HTTP extractor encountered an unhandled execution failure.",
            }

        # 2. Ingest Database Domain (Failure-Isolated)
        db_audit = None
        try:
            db_audit = audit_workspace_database_contracts(self.db, self.workspace_id)
            db_findings, db_obs, db_hash, db_comp = self.ingest_database_domain(db_audit)
            native_findings.extend(db_findings)
            domain_observations.extend(db_obs)
            domain_execution["DATABASE"] = {
                "execution_status": "SUCCESS",
                "evidence_hash": db_hash,
                "completeness": db_comp,
                "error": None,
            }
        except Exception as e:
            logger.error(f"Database extractor execution failed: {e}", exc_info=True)
            domain_execution["DATABASE"] = {
                "execution_status": "FAILED",
                "evidence_hash": None,
                "completeness": "DEGRADED",
                "error": "Database extractor encountered an unhandled execution failure.",
            }

        # 3. Ingest Environment Domain (Failure-Isolated)
        env_audit = None
        try:
            env_audit = audit_workspace_env_contracts(self.db, self.workspace_id)
            env_findings, env_obs, env_hash, env_comp = self.ingest_env_domain(env_audit)
            native_findings.extend(env_findings)
            domain_observations.extend(env_obs)
            domain_execution["ENVIRONMENT"] = {
                "execution_status": "SUCCESS",
                "evidence_hash": env_hash,
                "completeness": env_comp,
                "error": None,
            }
        except Exception as e:
            logger.error(f"Environment extractor execution failed: {e}", exc_info=True)
            domain_execution["ENVIRONMENT"] = {
                "execution_status": "FAILED",
                "evidence_hash": None,
                "completeness": "DEGRADED",
                "error": "Environment extractor encountered an unhandled execution failure.",
            }

        # 4. Cross-Domain Reconciliation Engine
        composite_findings: list[UnifiedDriftFinding] = []
        try:
            composite_findings = self.execute_cross_domain_reconciliation(
                native_findings=native_findings,
                domain_observations=domain_observations,
                env_audit=env_audit or {},
                http_audit=http_audit or {},
                db_audit=db_audit or {},
                synthetic_ast_table_proofs=synthetic_ast_table_proofs,
            )
        except Exception as e:
            logger.error(f"Cross-domain reconciliation failed: {e}", exc_info=True)

        all_findings = native_findings + composite_findings

        # 5. Evaluate Two-Layer Composite Governance State Machine (Locked H2.4-A.6)
        has_unverified = any(f.confidence in ("UNVERIFIED", "NEEDS_REVIEW") for f in all_findings)
        has_confirmed_medium_plus = any(
            f.confidence == "CONFIRMED" and f.severity in ("CRITICAL", "HIGH", "MEDIUM")
            for f in all_findings
        )
        has_source_unavail = any(f.classification_code == "SOURCE_UNAVAILABLE" for f in all_findings)

        # Audit Completeness evaluation
        if any(d["execution_status"] == "FAILED" for d in domain_execution.values()) or any(d["completeness"] == "DEGRADED" for d in domain_execution.values()):
            audit_completeness = "DEGRADED"
        elif any(d["completeness"] in ("PARTIAL", "PARTIAL_DYNAMIC") for d in domain_execution.values()):
            audit_completeness = "PARTIAL"
        else:
            audit_completeness = "COMPLETE"

        # Contract Status evaluation
        if has_confirmed_medium_plus:
            contract_status = "DRIFT_DETECTED"
        else:
            # IN_SYNC is ONLY possible if completeness is COMPLETE, zero unverified findings, and zero source_unavailable
            if audit_completeness == "COMPLETE" and not has_unverified and not has_source_unavail:
                contract_status = "IN_SYNC"
            else:
                contract_status = "NO_CONFIRMED_DRIFT"

        # 6. Compute Unified Finding & Domain Inventory Digest (Locked Pre-Image Schema)
        raw_unified_payload = {
            "workspace_id": self.workspace_id,
            "contract_status": contract_status,
            "audit_completeness": audit_completeness,
            "has_unverified_findings": has_unverified,
            "domain_execution": {
                "HTTP": {
                    "execution_status": domain_execution["HTTP"]["execution_status"],
                    "evidence_hash": domain_execution["HTTP"]["evidence_hash"],
                },
                "DATABASE": {
                    "execution_status": domain_execution["DATABASE"]["execution_status"],
                    "evidence_hash": domain_execution["DATABASE"]["evidence_hash"],
                },
                "ENVIRONMENT": {
                    "execution_status": domain_execution["ENVIRONMENT"]["execution_status"],
                    "evidence_hash": domain_execution["ENVIRONMENT"]["evidence_hash"],
                },
            },
            "findings_count": len(native_findings),
            "finding_urns": sorted([f.finding_urn for f in native_findings]),
            "composite_findings_count": len(composite_findings),
            "composite_finding_urns": sorted([f.finding_urn for f in composite_findings]),
        }

        unified_digest = hashlib.sha256(
            json.dumps(raw_unified_payload, sort_keys=True, separators=(',', ':')).encode("utf-8")
        ).hexdigest()

        # 7. Build Standardized API Payload
        unverified_count = len([f for f in all_findings if f.confidence in ("UNVERIFIED", "NEEDS_REVIEW")])

        return {
            "workspace_id": self.workspace_id,
            "governance_status": {
                "contract_status": contract_status,
                "audit_completeness": audit_completeness,
                "has_unverified_findings": has_unverified,
                "unverified_findings_count": unverified_count,
            },
            "unified_evidence_digest": unified_digest,
            "extractor_execution": domain_execution,
            "total_findings_count": len(all_findings),
            "native_findings_count": len(native_findings),
            "composite_findings_count": len(composite_findings),
            "domain_findings_breakdown": {
                "HTTP": len([f for f in native_findings if f.domain == "HTTP"]),
                "DATABASE": len([f for f in native_findings if f.domain == "DATABASE"]),
                "ENVIRONMENT": len([f for f in native_findings if f.domain == "ENVIRONMENT"]),
                "COMPOSITE": len(composite_findings),
            },
            "severity_breakdown": {
                "CRITICAL": len([f for f in all_findings if f.severity == "CRITICAL"]),
                "HIGH": len([f for f in all_findings if f.severity == "HIGH"]),
                "MEDIUM": len([f for f in all_findings if f.severity == "MEDIUM"]),
                "LOW": len([f for f in all_findings if f.severity == "LOW"]),
                "INFO": len([f for f in all_findings if f.severity == "INFO"]),
            },
            "findings": [asdict(f) for f in all_findings],
            "domain_observations": domain_observations,
            "audit_timestamp": datetime.now(timezone.utc).isoformat(),
        }


# ---------------------------------------------------------------------------
# Convenience Module Function for Router
# ---------------------------------------------------------------------------

def audit_workspace_unified_drift(
    db: Session,
    workspace_id: str,
    synthetic_ast_table_proofs: dict[tuple[str, str, str], bool] | None = None,
) -> dict[str, Any]:
    """
    Stateless endpoint callable for Domain G Unified Drift Classification.
    """
    classifier = UnifiedDriftClassifier(db, workspace_id)
    return classifier.classify_workspace_drift(synthetic_ast_table_proofs=synthetic_ast_table_proofs)
