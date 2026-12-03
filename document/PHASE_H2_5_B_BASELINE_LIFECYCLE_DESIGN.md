# Phase H2.5-B — Baseline Lifecycle Design Specification
## Autonomous Engineering Harness Governance — Domain G

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-B  
**Mode:** STRICT READ-ONLY DESIGN RECONCILIATION  
**Date:** 2026-11-18  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phase H2.5-A  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Authorized Deliverable:** `document/PHASE_H2_5_B_BASELINE_LIFECYCLE_DESIGN.md`

---

## 1. Executive Summary

Phase H2.5-B reconciles ADR-060 (Drift Baseline Lifecycle & Reconciliation Contract) with the implementation findings from the Phase H2.5-A Readiness Audit. 

During Phase H1 and Phase H2.1–H2.4-B.2, Engineering Cockpit established the underlying graph models (`WorkspaceResource`, `ResourceRelationship`), snapshot creation mechanisms (`create_harness_mapping_snapshot`), and a deterministic, cross-domain drift detection engine spanning HTTP, Database, and Environment contracts. However, as identified in H2.5-A, the system lacked a ratified contract for:
1. Promoting a candidate snapshot to a validated baseline.
2. Gating baseline promotion against automated multi-domain drift evidence.
3. Protecting SQLite transactions from concurrency anomalies (`SQLITE_BUSY`, deferred write lock bypasses).
4. Preserving the strict immutability of validated payloads while tracking supersession, deactivation, and invalidation.

This specification provides the formal, implementation-ready contract for **Phase H2.5-C (Baseline Lifecycle Implementation)**. It satisfies all 12 ADR-060 requirements, strictly honors the **Zero-New-Tables** constraint, enforces deterministic snapshot hashing, eliminates string-delimited graph ambiguity, and establishes an atomic, multi-process SQLite promotion protocol.

---

## 2. ADR-060 Compliance & Conflict Matrix

The following matrix formally reconciles the 12 core mandates of ADR-060 with the H2.5-A audit discoveries and ratifies the design resolution for H2.5-C.

| # | ADR-060 Mandate | H2.5-A Audit Finding | H2.5-B Design Resolution | Architectural Compliance |
| :-: | :--- | :--- | :--- | :---: |
| **1** | **Baseline Ground Truth Decoupling**<br>(Baseline vs Snapshot vs Drift) | Candidate snapshots capture graph facts; drift classifier evaluates contracts; but no formal comparator exists between active baseline and current state. | Define 4 distinct epistemic layers: Observed State, Declared Contracts, Unified Drift Evidence, and Operator-Approved Baseline. Baseline comparator operates purely against the active `ResourceConfig`. | **COMPLIANT** |
| **2** | **Lifecycle States**<br>(`CANDIDATE` $\rightarrow$ `VALIDATED` $\rightarrow$ `SUPERSEDED` / `INVALIDATED`) | Only `CANDIDATE` creation exists. `VALIDATED`, `SUPERSEDED`, and `INVALIDATED` are unimplemented. | Ratify a 4-state lifecycle machine. `CANDIDATE` and `VALIDATED` are embedded in immutable `config_payload`; `SUPERSEDED` and `INVALIDATED` are derived statuses backed by `is_active=False` and `HistoricalEvent`. | **COMPLIANT** |
| **3** | **Non-Automatic Validation**<br>(Initial status strictly `CANDIDATE`) | Initial status is strictly `"status": "CANDIDATE"`, but H1 set `is_active=True` upon candidate creation. | Decouple candidate creation from baseline activation: candidates are created with `is_active=False` when an active validated baseline exists, preserving the existing active baseline until explicit promotion. | **RECONCILED**<br>*(See Note 1)* |
| **4** | **Immutability of Payload**<br>(Validated payloads never mutated) | Deactivation sets `is_active=False` without touching payload, but immutability is maintained only by convention. | Enforce payload immutability via application-layer assertion and cryptographic SHA-256 seal verification. Payload mutations post-validation are strictly prohibited. | **COMPLIANT** |
| **5** | **Active Baseline Pointer**<br>(`ResourceConfig.is_active`) | Active baseline is selected via `is_active=True`. No DB constraint enforces single active baseline. | Enforce active baseline uniqueness at application layer inside a SQLite `BEGIN IMMEDIATE` transaction. Atomic swap: deactivates old baseline and activates new baseline simultaneously. | **COMPLIANT** |
| **6** | **Historical Event Audit**<br>(Append-only audit trail) | `HistoricalEvent` records snapshot creation, but promotion, supersession, and deactivation are missing. | Specify standardized events: `HARNESS_BASELINE_PROMOTED`, `HARNESS_BASELINE_SUPERSEDED`, `HARNESS_BASELINE_DEACTIVATED`, and `HARNESS_CANDIDATE_INVALIDATED`. | **COMPLIANT** |
| **7** | **Process Concurrency Mutex**<br>(`_BASELINE_PROMOTION_LOCK`) | Implemented as in-process `threading.Lock(blocking=False)`. Correctly raises `HTTP 409`. | Retained as Tier 1 local process optimization. Cross-process safety delegated to SQLite write reservation. | **COMPLIANT** |
| **8** | **Multi-Process Lock**<br>(SQLite `BEGIN IMMEDIATE`) | `db.in_transaction()` check in SQLAlchemy bypasses `BEGIN IMMEDIATE` if read queries started a transaction. | Design dedicated connection locking: rollback any implicit read transaction and execute `BEGIN IMMEDIATE` directly on the DBAPI connection before reading promotion state. | **RECONCILED**<br>*(See Note 2)* |
| **9** | **`SQLITE_BUSY` Handling**<br>(Clean 409 translation) | Catch block handles database locked/busy and translates to `BaselineBusyError` (409). | Standardize retry and timeout policies (busy timeout = 5000ms). Translate `OperationalError` ("locked", "busy") to `HTTP 409 Conflict`. | **COMPLIANT** |
| **10** | **Direct Graph Scope**<br>(Direct `DEPENDS_ON` only) | Graph traversal strictly 1-hop direct dependencies. Edge serialization omitted full graph in payload. | Retain strict 1-hop direct scope. Replace string concatenation with structured canonical edge tuples in payload. | **COMPLIANT** |
| **11** | **Zero New Tables**<br>(Canonical model reuse) | Reuses `ResourceConfig`, `HistoricalEvent`, `AuditLog`, `ResourceRelationship`. | Strictly maintain zero DDL migrations. Store discriminator `config_type="HARNESS_BASELINE"` inside `config_payload`. | **COMPLIANT** |
| **12** | **Safe Rollback Exclusion**<br>(Excluded from H1/H2) | Excluded by architectural roadmap. | Business-level rollback deferred to Phase H4/H5. Database transaction rollback strictly mandated for atomicity. | **COMPLIANT** |

> [!NOTE]
> **Note 1 (Candidate Active State Reconciliation):** In Phase H1, `create_harness_mapping_snapshot` initialized snapshots with `is_active=True` because no promotion workflow existed. In H2.5-C, a new candidate snapshot must NOT displace an existing `VALIDATED` baseline. A candidate is created with `is_active=False` if an active validated baseline already exists. If no baseline exists in the workspace, the candidate may be stored with `is_active=False` pending initial promotion.
>
> **Note 2 (SQLite Lock Acquisition):** SQLAlchemy's session automatically begins an implicit deferred transaction upon the first `SELECT`. To guarantee `BEGIN IMMEDIATE` executes at the SQLite engine level, the promotion service must reset or acquire the connection explicitly before issuing reads.

---

## 3. Baseline Purpose & Ground Truth Semantics

### 3.1 Separation of Epistemic Domains

A harness baseline is not merely an audit log or an operational health check. It represents the **authoritative, operator-sanctioned structural benchmark** of the engineering harness.

```mermaid
flowchart TD
    subgraph S1["1. Observed Workspace State"]
        OW1["Disk / Working Tree (Git HEAD, Dirty Files)"]
        OW2["Live Services (Gateway :8090, MySQL :3306)"]
        OW3["Environment Files (.env.sandbox)"]
    end

    subgraph S2["2. Declared Contracts"]
        DC1["Consumer Outbound Calls (Axios / Guzzle AST)"]
        DC2["Framework Routes (routes/api.php)"]
        DC3["Migration Scripts (database/migrations/*.php)"]
    end

    subgraph S3["3. Unified Drift Engine (H2.4)"]
        UDE["audit_workspace_unified_drift()"]
        UDE -->|Computes| UED["unified_evidence_digest"]
        UDE -->|Emits| NF["23 Native Findings + 4 Composite"]
    end

    subgraph S4["4. Operator-Approved Baseline (H2.5)"]
        OAB["ResourceConfig (status: VALIDATED, is_active: True)"]
        OAB ---|Cryptographically Binds| UED
        OAB ---|Explicitly Approves| DAR["Drift Acceptance Record"]
    end

    subgraph S5["5. Operational Health (Telemetry)"]
        OH1["Process Uptime & PID"]
        OH2["CPU / Memory Utilization"]
        OH3["Endpoint Ping (200 OK vs 500)"]
    end

    S1 --> UDE
    S2 --> UDE
    S3 -->|Evidence-Gated Approval| S4
```

1. **Observed Workspace State:** The instantaneous, unverified reality of files, processes, and network ports. It is transient, potentially inconsistent, and uncurated.
2. **Declared Architecture & Contracts:** The developer's formal intent expressed in code (migrations, declared routes, env templates).
3. **Unified Drift Evaluation:** The deterministic, automated epistemic measurement comparing observed reality against declared contracts. It yields native findings, composite correlations, confidence scores, and severity classifications.
4. **Operator-Approved Baseline State:** A curated, cryptographically sealed snapshot of the harness topology and contracts that an authorized human engineer has inspected, audited, and explicitly ratified as the benchmark.
5. **Operational Health Assessment:** Telemetry metrics (CPU, RAM, response time, process liveness). **Operational health is strictly decoupled from baseline validity.** A service may be structurally compliant with the baseline while down or overloaded; conversely, a rogue mock service may respond with `HTTP 200 OK` while completely violating API contracts.

### 3.2 Baseline vs Drift Acceptance

A baseline **must never silently convert drift into an aligned state**.

- **Zero-Drift Baseline:** The ideal baseline where all contracts across HTTP, Database, and Environment domains are 100% verified and aligned (`contract_status: "ALIGNED"`).
- **Baseline with Accepted Drift:** In enterprise engineering, legacy quirks, pending mock implementations, or deprecated environment variables often exist legitimately. An operator may accept these variances into a baseline **only through an explicit, structured `DriftAcceptanceRecord`**.
- **Evidence Integrity Guarantee:**
  1. The accepted findings remain classified as drift in the baseline payload; they are **not erased or hidden**.
  2. The acceptance is cryptographically bound to the exact `unified_evidence_digest` of the audit that detected them.
  3. If the underlying code or environment changes (altering the evidence digest), the acceptance record **does not transfer**. The new state is evaluated as unaccepted drift until re-audited and re-approved.

### 3.3 Snapshot Classification Taxonomy

- **Reproducible Snapshot:** An unvalidated observation of the harness graph and contracts whose input files and hashing rules are deterministic and can be independently recomputed without variance.
- **Technically Valid Snapshot:** A reproducible snapshot whose internal schema is valid, whose graph edges resolve to known registered resources, whose extractors executed successfully, and whose integrity score is computed.
- **Operator-Approved Snapshot:** A technically valid snapshot reviewed by an authorized engineer who has verified the drift report and signed off with explicit rationale.
- **Active Validated Baseline:** An operator-approved snapshot that has completed the atomic promotion transaction: `is_active` set to `True`, previous active baseline deactivated (`is_active = False`), and registered as the primary comparison target for Domain G.

---

## 4. Lifecycle State Machine

### 4.1 State Machine Specification

```mermaid
stateDiagram-v2
    [*] --> CANDIDATE: create_harness_mapping_snapshot()
    
    state CANDIDATE {
        [*] --> Unverified: Initial Capture
        Unverified --> Validated_Candidate: Evidence-Gated Audit Passes
        Unverified --> Rejected_Candidate: Blocked by Drift / Operator Reject
    }

    CANDIDATE --> VALIDATED: promote_harness_baseline() [Atomic Promotion]
    note right of VALIDATED
        Payload permanently IMMUTABLE
        is_active = True
        HistoricalEvent(HARNESS_BASELINE_PROMOTED)
    end note

    VALIDATED --> SUPERSEDED: Newer Baseline Promoted [Atomic Swap]
    note right of SUPERSEDED
        Derived status: is_active = False
        Payload remains UNMUTATED
        HistoricalEvent(HARNESS_BASELINE_SUPERSEDED)
    end note

    VALIDATED --> DEACTIVATED: deactivate_harness_baseline() [Explicit Operator Action]
    note right of DEACTIVATED
        Derived status: is_active = False
        HistoricalEvent(HARNESS_BASELINE_DEACTIVATED)
    end note

    CANDIDATE --> INVALIDATED: invalidate_harness_candidate() [Operator Rejection]
    note right of INVALIDATED
        Derived status: config_payload unchanged
        HistoricalEvent(HARNESS_CANDIDATE_INVALIDATED)
    end note

    SUPERSEDED --> [*]
    DEACTIVATED --> [*]
    INVALIDATED --> [*]
```

### 4.2 State Transition Matrix

| Transition | Source State | Target State | Initiator | Preconditions | Persistence Operations | Historical Event | Transaction Boundary | Failure Behavior |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **T1: Create Candidate** | `[NONE]` | `CANDIDATE` | Engineer / System | Workspace exists; Anchor resource resolved. | Insert `ResourceConfig`<br>- `status="CANDIDATE"`<br>- `is_active=False` *(or True if 1st baseline)* | `HARNESS_MAPPING_SNAPSHOT` | Single SQLite Write Transaction | Rollback insert; return 500 / 409. |
| **T2: Promote Baseline** | `CANDIDATE` | `VALIDATED` | Authorized Operator | 1. Candidate exists and unpromoted.<br>2. Drift evidence check passes (0 critical/high drift OR signed acceptance).<br>3. `expected_evidence_digest` matches live digest. | 1. Update Candidate:<br>- `status="VALIDATED"`<br>- `is_active=True`<br>- Seal `snapshot_hash`<br>2. Deactivate old baseline:<br>- `is_active=False` | `HARNESS_BASELINE_PROMOTED`<br>`HARNESS_BASELINE_SUPERSEDED` | Atomic `BEGIN IMMEDIATE` Transaction | Rollback all updates; active baseline unchanged; return 422 / 409. |
| **T3: Deactivate Baseline** | `VALIDATED` | `DEACTIVATED` | Authorized Operator | Baseline currently has `is_active=True`. | Update active `ResourceConfig`:<br>- `is_active=False`<br>*(Do NOT mutate payload)* | `HARNESS_BASELINE_DEACTIVATED` | Atomic `BEGIN IMMEDIATE` Transaction | Rollback update; baseline remains active; return 409 / 500. |
| **T4: Invalidate Candidate** | `CANDIDATE` | `INVALIDATED` | Authorized Operator | Candidate exists and has not been promoted. | None in `ResourceConfig` *(Payload immutable)*. | `HARNESS_CANDIDATE_INVALIDATED` | Single SQLite Write Transaction | Rollback event; return 404 / 409. |

### 4.3 Representation of Lifecycle Statuses

To strictly honor the ADR-060 invariant that **validated payloads are immutable**, post-promotion statuses must not mutate the payload:

1. **`CANDIDATE` vs `VALIDATED` (Payload Status):**
   - Stored directly in `ResourceConfig.config_payload["status"]`.
   - Initialized as `"CANDIDATE"`.
   - Updated exactly **once** at the moment of promotion to `"VALIDATED"`. After this point, the payload is cryptographically sealed and permanently frozen.
2. **`SUPERSEDED` (Derived Lifecycle Status):**
   - Represented by: `ResourceConfig.config_payload["status"] == "VALIDATED"` AND `ResourceConfig.is_active == False` AND existence of subsequent `HARNESS_BASELINE_SUPERSEDED` event.
   - The payload remains strictly `"status": "VALIDATED"`.
3. **`DEACTIVATED` (Derived Lifecycle Status):**
   - Represented by: `ResourceConfig.config_payload["status"] == "VALIDATED"` AND `ResourceConfig.is_active == False` AND existence of `HARNESS_BASELINE_DEACTIVATED` event without a superseding baseline.
4. **`INVALIDATED` (Derived Lifecycle Status):**
   - Represented by: `ResourceConfig.config_payload["status"] == "CANDIDATE"` AND existence of `HARNESS_CANDIDATE_INVALIDATED` event.

---

## 5. Canonical Payload & Graph Snapshot Contract

### 5.1 Canonical Baseline Payload Schema (`config_payload`)

To prevent conflation with runtime configs (e.g. PHP binary overrides from ADR-049) and satisfy the Zero-New-Tables constraint, all harness baseline snapshots must adhere to the following canonical schema:

```json
{
  "schema_version": "1.0.0",
  "config_type": "HARNESS_BASELINE",
  "status": "VALIDATED",
  "workspace_id": "3a4ecffb-f52a-496a-9f6e-01138c1f31f5",
  "workspace_slug": "anyar-retail-daily-app",
  "anchor_resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
  "revision_number": 2,
  "captured_at": "2026-11-18T02:00:00.000000Z",
  "promoted_at": "2026-11-18T02:15:00.000000Z",
  "promoted_by": "lead_architect",
  "snapshot_hash": "a1b2c3d4e5f6...",
  "integrity_score": 0.9231,
  
  "scoped_resources": [
    {
      "resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
      "canonical_name": "local-sandbox-gateway",
      "resource_type": "SERVICE",
      "association_type": "SHARED"
    },
    {
      "resource_id": "9c123456-789a-bcde-f012-3456789abcde",
      "canonical_name": "backend-pos-daily",
      "resource_type": "REPOSITORY",
      "association_type": "PRIMARY"
    }
  ],

  "scoped_edges": [
    {
      "consumer_resource_id": "9c123456-789a-bcde-f012-3456789abcde",
      "consumer_canonical_name": "backend-pos-daily",
      "consumer_association_type": "PRIMARY",
      "target_resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
      "target_canonical_name": "local-sandbox-gateway",
      "target_association_type": "SHARED",
      "relationship_type": "DEPENDS_ON"
    }
  ],

  "domain_evidence_hashes": {
    "HTTP": "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945",
    "DATABASE": "8a35e05221919df597f81b1d7d54020a103856d2cf99a1f22e2bb97f7435f3ec",
    "ENVIRONMENT": "e9b119154784de2a5b67a9cf838706c9a633857d422ca160ffcbeae68b0b14c3"
  },

  "unified_evidence_digest": "3c7b2a0572e9a3a96865d496a7d77a83d735fb56ef8c281df697ef900cb36a7b",
  
  "governance_summary": {
    "contract_status": "NEEDS_REVIEW",
    "audit_completeness": "PARTIAL",
    "total_findings_count": 3,
    "severity_breakdown": {
      "CRITICAL": 0,
      "HIGH": 1,
      "MEDIUM": 2,
      "LOW": 0
    }
  },

  "drift_acceptance_records": [
    {
      "finding_identity": "backend-pos-daily:local-sandbox-gateway:HTTP:GET#/api/v1/orders/pending",
      "classification_code": "ROUTE_CONTRACT_MISSING_IN_GATEWAY",
      "severity": "HIGH",
      "accepted_by": "lead_architect",
      "rationale": "Pending mock gateway implementation in Sprint 42; verified non-blocking for local dev",
      "accepted_at": "2026-11-18T02:14:30.000000Z",
      "expires_at": "2026-12-01T00:00:00.000000Z",
      "evidence_digest_bound": "3c7b2a0572e9a3a96865d496a7d77a83d735fb56ef8c281df697ef900cb36a7b"
    }
  ],

  "summary": {
    "total_registered_consumers": 13,
    "mapped_consumers": 12,
    "unassigned_consumers": 1,
    "harness_gateways": 1,
    "harness_databases": 8,
    "harness_environments": 1,
    "harness_test_runners": 11,
    "total_scoped_edges": 98
  }
}
```

### 5.2 Deterministic Canonical Edge Serialization

Ambiguous string concatenation (e.g. `source:type->target`) is formally rejected.
1. Edges are structured JSON objects with explicit fields: `consumer_resource_id`, `consumer_canonical_name`, `consumer_association_type`, `target_resource_id`, `target_canonical_name`, `target_association_type`, and `relationship_type`.
2. Sorting Rule: `scoped_edges` MUST be sorted lexicographically by the 3-tuple `(consumer_canonical_name, relationship_type, target_canonical_name)`.
3. Vocabulary: Restricted strictly to canonical ADR-059 types: `DEPENDS_ON`, `RUNS_AS`, `TESTS`.
4. Traversal Scope: Strictly 1-hop direct dependencies. Transitive edges are not stored in the baseline.

---

## 6. H2.4 Evidence-Gating Matrix

### 6.1 Three-Stage Promotion Evaluation Pipeline

Promotion of a candidate to an active baseline requires passing three sequential gates:

```mermaid
flowchart LR
    C[Candidate Baseline] --> G1{Stage 1: Integrity}
    G1 -->|Pass| G2{Stage 2: Eligibility}
    G1 -->|Fail| R1[422 Invalid Hash / Payload]
    G2 -->|Pass| G3{Stage 3: Operator Acceptance}
    G2 -->|Fail| R2[422 Unresolved Drift Blocker]
    G3 -->|Pass| P[Atomic Promotion]
    G3 -->|Fail| R3[409 Digest Mismatch / Missing Auth]
```

1. **Stage 1 (Snapshot Integrity):** Recompute payload SHA-256; verify all referenced resource UUIDs exist in `WorkspaceResource`; verify `config_type == "HARNESS_BASELINE"`.
2. **Stage 2 (Governance Eligibility):** Execute `audit_workspace_unified_drift()`. Verify extractor execution statuses and classify all findings against gating rules.
3. **Stage 3 (Operator Acceptance):** Verify `expected_evidence_digest == live_evidence_digest`. Verify that all blocking findings have valid, non-expired `DriftAcceptanceRecord` entries signed by an authorized actor.

### 6.2 Evidence-Gating Decision Matrix

| Finding Classification / Condition | Severity | Gate Decision | Required Authorization / Mitigation |
| :--- | :---: | :---: | :--- |
| **Extractor Execution Failed (`FAILED`)** | N/A | **UNCONDITIONAL BLOCKER** | None. Promotion impossible. Must repair extractor execution. |
| **`SOURCE_UNAVAILABLE` (Critical Resource)** | CRITICAL | **UNCONDITIONAL BLOCKER** | None. Promotion impossible. Source repository or database must be accessible. |
| **Snapshot Hash Verification Failure** | CRITICAL | **UNCONDITIONAL BLOCKER** | None. Payload tampering suspected. Reject immediately. |
| **Confirmed CRITICAL Native / Composite Drift** | CRITICAL | **UNCONDITIONAL BLOCKER** | None. Must resolve architectural collision or missing gateway before promotion. |
| **Confirmed HIGH Native Drift**<br>(e.g. `ROUTE_CONTRACT_MISSING_IN_GATEWAY`) | HIGH | **CONDITIONAL BLOCKER** | Blocked by default. May be accepted **ONLY** with structured `DriftAcceptanceRecord` specifying finding identity, rationale, and expiry. |
| **Unresolved DB Dependency Risk**<br>(`UNRESOLVED_DATABASE_DEPENDENCY_RISK`) | MEDIUM / HIGH | **CONDITIONAL BLOCKER** | Blocked if confidence is HIGH. Requires `DriftAcceptanceRecord` with AST verification review note. |
| **Confirmed MEDIUM / LOW Drift**<br>(e.g. `EXTRA_GATEWAY_MOCK_ROUTE`) | MEDIUM / LOW | **PERMITTED WITH NOTICE** | Does not block promotion. Recorded in baseline payload summary; operator acknowledgment required in promotion note. |
| **`NEEDS_REVIEW` Findings**<br>(Dynamic AST / dynamic calls) | NEEDS_REVIEW | **PERMITTED WITH NOTICE** | Permitted. Operator must acknowledge unverified AST expressions in promotion request. |
| **Audit Completeness = `PARTIAL`** | N/A | **PERMITTED WITH NOTICE** | Permitted **IF** all extractors executed successfully (`SUCCESS` or `PARTIAL_SUCCESS`) and partiality is purely due to AST parser limits. |
| **Audit Completeness = `DEGRADED`** | N/A | **UNCONDITIONAL BLOCKER** | Degraded audits reflect failed extractors or missing core data. Cannot be promoted. |
| **Evidence Digest Mismatch**<br>(`live_digest != expected_digest`) | N/A | **CONCURRENCY BLOCKER** | Rejects promotion with `HTTP 409 Conflict`. Protects against promoting state different from what operator reviewed. |

### 6.3 Structured Drift Acceptance Record Specification

A generic boolean (`force=True` or `force_unverified=True`) is **strictly forbidden**. Every accepted drift item must be passed in `drift_acceptance_records`:

```json
{
  "finding_identity": "backend-pos-daily:local-sandbox-gateway:HTTP:GET#/api/v1/orders/pending",
  "classification_code": "ROUTE_CONTRACT_MISSING_IN_GATEWAY",
  "severity": "HIGH",
  "accepted_by": "lead_architect",
  "rationale": "WireMock stub scheduled for Sprint 42; verified safe for local testing",
  "accepted_at": "2026-11-18T02:14:30.000000Z",
  "expires_at": "2026-12-01T00:00:00.000000Z",
  "evidence_digest_bound": "3c7b2a0572e9a3a96865d496a7d77a83d735fb56ef8c281df697ef900cb36a7b"
}
```

---

## 7. Atomic Promotion & Concurrency Contract

### 7.1 Multi-Process SQLite Locking & SQLAlchemy Transaction Reset

To resolve the H2.5-A finding where `db.in_transaction()` bypassed `BEGIN IMMEDIATE`, the promotion transaction must follow this explicit connection acquisition sequence:

```python
def acquire_immediate_write_connection(db: Session) -> Connection:
    """
    Ensure SQLite begins an IMMEDIATE write transaction before any read queries.
    Rolls back any implicit deferred read transaction currently open on the session.
    """
    if db.in_transaction():
        # Cleanly roll back prior read operations so connection is in autocommit state
        db.rollback()
    
    # Raw DBAPI / SQLAlchemy connection execution
    connection = db.connection()
    connection.execute(text("BEGIN IMMEDIATE"))
    return connection
```

### 7.2 Two-Tier Concurrency Architecture

1. **Tier 1 (In-Process Mutex):**
   - Module-level `_BASELINE_PROMOTION_LOCK = threading.Lock()`.
   - Acquired non-blocking (`_BASELINE_PROMOTION_LOCK.acquire(blocking=False)`).
   - If already held by another thread in the same process, instantly raises `BaselineBusyError("Another baseline operation is currently in progress")` $\rightarrow$ `HTTP 409 Conflict`.
2. **Tier 2 (Multi-Process SQLite Lock):**
   - SQLite `BEGIN IMMEDIATE` acquires a `RESERVED` write lock on the database file.
   - Other processes attempting `BEGIN IMMEDIATE` will wait up to SQLite's `busy_timeout` (configured to 5000ms).
   - If timeout expires, SQLite raises `sqlite3.OperationalError: database is locked`. Caught and translated to `BaselineBusyError("Database is locked by another concurrent process (SQLITE_BUSY)")` $\rightarrow$ `HTTP 409 Conflict`.

### 7.3 Atomic State Swap Execution Sequence

The entire promotion sequence executes inside a single SQLite transaction:

```mermaid
sequenceDiagram
    autonumber
    actor Operator
    participant API as FastAPI Router
    participant Service as HarnessMapper Service
    participant Mutex as _BASELINE_PROMOTION_LOCK
    participant DB as SQLite (cockpit.sqlite3)

    Operator->>API: POST /harness/baseline/promote (candidate_id, expected_digest, acceptances)
    API->>Service: promote_candidate_baseline(...)
    Service->>Mutex: acquire(blocking=False)
    alt Mutex Busy
        Service-->>API: BaselineBusyError
        API-->>Operator: HTTP 409 Conflict
    end
    
    Service->>DB: Reset session & execute BEGIN IMMEDIATE
    alt SQLite Locked (timeout > 5s)
        Service-->>API: OperationalError (locked)
        API-->>Operator: HTTP 409 Conflict
    end

    Service->>DB: Query Candidate ResourceConfig (under write lock)
    Service->>DB: Verify snapshot_hash matches canonical JSON
    Service->>Service: Run drift gate & verify expected_digest == live_digest
    alt Drift Gate Fails
        Service->>DB: ROLLBACK
        Service->>Mutex: release()
        API-->>Operator: HTTP 422 Unprocessable Entity
    end

    Service->>DB: Query current active baseline (is_active=True)
    opt Current Active Baseline Exists
        Service->>DB: UPDATE current baseline SET is_active=False
        Service->>DB: INSERT HistoricalEvent(HARNESS_BASELINE_SUPERSEDED)
    end

    Service->>DB: UPDATE candidate SET is_active=True, status="VALIDATED", promoted_at=now
    Service->>DB: INSERT HistoricalEvent(HARNESS_BASELINE_PROMOTED)
    Service->>DB: INSERT AuditLog(HARNESS_BASELINE_PROMOTED, status="SUCCEEDED")
    
    Service->>DB: COMMIT
    Service->>Mutex: release()
    Service-->>API: Promoted Baseline DTO
    API-->>Operator: HTTP 200 OK
```

---

## 8. Historical Traceability Contract

### 8.1 Standardized HistoricalEvent Types

All baseline transitions emit append-only `HistoricalEvent` records.

| Event Type | Severity | Summary Format | Critical Payload Fields |
| :--- | :---: | :--- | :--- |
| `HARNESS_MAPPING_SNAPSHOT` | `INFO` | `Phase H1: Harness graph mapped for workspace '{slug}' (score: {score}, hash: {hash}, rev: #{rev})` | `snapshot_hash`, `revision_number`, `integrity_score`, `status="CANDIDATE"`, `summary` |
| `HARNESS_BASELINE_PROMOTED` | `INFO` | `Baseline #{rev} promoted to ACTIVE VALIDATED for workspace '{slug}' by {actor}` | `revision_number`, `snapshot_hash`, `unified_evidence_digest`, `promoted_by`, `promoted_at`, `accepted_drifts_count` |
| `HARNESS_BASELINE_SUPERSEDED` | `INFO` | `Baseline #{old_rev} superseded by Baseline #{new_rev} in workspace '{slug}'` | `superseded_revision`, `superseding_revision`, `superseded_hash`, `new_hash`, `displaced_at` |
| `HARNESS_BASELINE_DEACTIVATED` | `WARNING` | `Active baseline #{rev} deactivated for workspace '{slug}' by {actor} (no active baseline)` | `deactivated_revision`, `snapshot_hash`, `actor`, `rationale`, `deactivated_at` |
| `HARNESS_CANDIDATE_INVALIDATED` | `INFO` | `Candidate baseline #{rev} invalidated for workspace '{slug}' by {actor}` | `candidate_revision`, `snapshot_hash`, `actor`, `rejection_reason`, `invalidated_at` |

### 8.2 Standardized AuditLog Action Names

Every mutating call emits an immutable `AuditLog` entry in accordance with ADR-021:
- `HARNESS_MAPPING_SNAPSHOT_CREATED` (risk: `READ_ONLY`)
- `HARNESS_BASELINE_PROMOTED` (risk: `CONTROLLED`)
- `HARNESS_BASELINE_DEACTIVATED` (risk: `CONTROLLED`)
- `HARNESS_CANDIDATE_INVALIDATED` (risk: `CONTROLLED`)

---

## 9. Snapshot Hash Contract

### 9.1 RFC 8785 Canonical JSON Serialization

To ensure that the `snapshot_hash` is 100% deterministic across operating systems, Python runtime versions, and database drivers, canonical serialization must adhere strictly to RFC 8785:

1. **Field Inclusion:** Hash covers all baseline-defining structure:
   - `schema_version`
   - `config_type`
   - `workspace_id`
   - `scoped_resources` (sorted by `resource_id`)
   - `scoped_edges` (sorted by `(consumer_canonical_name, relationship_type, target_canonical_name)`)
   - `domain_evidence_hashes` (lexicographically ordered keys: `DATABASE`, `ENVIRONMENT`, `HTTP`)
   - `unified_evidence_digest`
   - `drift_acceptance_records` (sorted by `finding_identity`)
2. **Excluded Fields:** Runtime volatiles are strictly excluded:
   - Execution duration (`duration_ms`)
   - Ephemeral database primary keys (`id` of the config row)
   - Host machine environmental strings
3. **Canonical Rules:**
   - UTF-8 encoding without Byte Order Mark (BOM).
   - Keys sorted lexicographically by Unicode code point (`sort_keys=True`).
   - Compact whitespace separators: `separators=(',', ':')`.
   - Floating point metrics rounded to 4 decimal places (e.g. `integrity_score: 0.9231`).
   - Strings normalized to Unicode Normalization Form C (NFC).
   - Null values serialized explicitly as `null`.
4. **Digest Formula:**
   $$\text{snapshot\_hash} = \text{SHA-256}(\text{canonical\_json\_bytes})$$

---

## 10. Proposed API Contracts

*(Note: Design only. Routes are not registered in router.py during H2.5-B).*

### 10.1 `POST /api/v1/workspaces/{workspace_id}/harness/snapshot`
- **Purpose:** Create candidate baseline snapshot.
- **Request Body:**
  ```json
  {
    "actor": "engineer_alice",
    "note": "Pre-sprint 42 baseline candidate"
  }
  ```
- **Response (200 OK):** Candidate baseline DTO with `status: "CANDIDATE"`, `is_active: false`.
- **Errors:** 404 (Workspace not found), 409 (Baseline busy / SQLite locked).

### 10.2 `POST /api/v1/workspaces/{workspace_id}/harness/baseline/validate`
- **Purpose:** Dry-run evidence validation of a candidate against live drift classifier without mutating state.
- **Request Body:**
  ```json
  {
    "candidate_id": "cfg_uuid_12345",
    "drift_acceptance_records": []
  }
  ```
- **Response (200 OK):**
  ```json
  {
    "candidate_id": "cfg_uuid_12345",
    "validation_verdict": "ELIGIBLE", 
    "live_evidence_digest": "3c7b2a0572e9a3a9...",
    "blocking_findings_count": 0,
    "accepted_findings_count": 0,
    "unverified_findings_count": 2,
    "issues": []
  }
  ```

### 10.3 `POST /api/v1/workspaces/{workspace_id}/harness/baseline/promote`
- **Purpose:** Atomically promote candidate baseline to active validated baseline.
- **Request Body:**
  ```json
  {
    "candidate_id": "cfg_uuid_12345",
    "expected_evidence_digest": "3c7b2a0572e9a3a9...",
    "actor": "lead_architect",
    "promotion_note": "Sprint 42 ratified baseline",
    "drift_acceptance_records": [
      {
        "finding_identity": "backend-pos-daily:local-sandbox-gateway:HTTP:GET#/api/v1/orders/pending",
        "classification_code": "ROUTE_CONTRACT_MISSING_IN_GATEWAY",
        "severity": "HIGH",
        "accepted_by": "lead_architect",
        "rationale": "WireMock stub scheduled for Sprint 42",
        "accepted_at": "2026-11-18T02:14:30.000000Z",
        "expires_at": "2026-12-01T00:00:00.000000Z",
        "evidence_digest_bound": "3c7b2a0572e9a3a9..."
      }
    ],
    "unverified_acknowledgments": [
      "Dynamic AST table references acknowledged for POS custom report generator"
    ]
  }
  ```
- **Response (200 OK):** Promoted baseline DTO with `status: "VALIDATED"`, `is_active: true`.
- **Errors:** 404 (Not found), 409 (Digest mismatch or Concurrency busy), 422 (Unresolved blocking drift).

### 10.4 `GET /api/v1/workspaces/{workspace_id}/harness/baseline/active`
- **Purpose:** Retrieve the currently active validated baseline.
- **Response (200 OK):** Baseline DTO or `{"active_baseline": null}`.

### 10.5 `POST /api/v1/workspaces/{workspace_id}/harness/baseline/deactivate`
- **Purpose:** Deactivate active baseline without replacement.
- **Request Body:**
  ```json
  {
    "actor": "lead_architect",
    "rationale": "Decommissioning sandbox gateway for major overhaul"
  }
  ```
- **Response (200 OK):** Deactivated baseline summary.

### 10.6 `GET /api/v1/workspaces/{workspace_id}/harness/baseline/history`
- **Purpose:** Retrieve paginated history of all snapshots, validations, and supersessions.
- **Query Params:** `limit=50, offset=0`.
- **Response (200 OK):** Array of historical lifecycle events with actor and revision details.

---

## 11. Failure & Recovery Matrix

| Failure Mode | Detection Point | System Behavior & Rollback Action | HTTP Status | Client Guidance |
| :--- | :--- | :--- | :---: | :--- |
| **Invalid Snapshot Hash** | Stage 1 validation | Payload hash recomputation mismatch. Immediate abort before DB write. | `422` | Candidate snapshot is corrupted or tampered. Re-capture candidate. |
| **Incomplete / Degraded Evidence** | Stage 2 validation | `audit_completeness == "DEGRADED"` or extractor execution failed. | `422` | Extractor failed. Inspect extractor logs and repair child repositories or services. |
| **Expired Drift Acceptance** | Stage 3 validation | Current timestamp > `expires_at` in acceptance record. | `422` | Drift acceptance has expired. Re-audit and provide renewed acceptance rationale. |
| **Evidence Digest Drift** | Stage 3 validation | `live_digest != expected_digest`. Detected under transaction write lock. | `409` | Code or environment changed since audit. Run fresh audit and re-approve. |
| **Candidate Already Promoted** | State check | `candidate.config_payload['status'] == "VALIDATED"`. | `409` | Candidate was already promoted. Inspect active baseline history. |
| **Candidate Invalidated** | State check | `HARNESS_CANDIDATE_INVALIDATED` event exists for candidate. | `409` | Candidate was rejected. Create a new candidate snapshot. |
| **No Prior Active Baseline** | Supersession step | Query for active baseline returns None. Proceed with clean activation. | `200` | Normal first-time baseline promotion. No supersession event logged. |
| **Multiple Active Baselines** | Pre-swap check | `is_active=True` query returns >1 record due to prior bug. | Handled | Deactivate all existing active records under write lock before activating candidate. |
| **`SQLITE_BUSY` Lock Timeout** | `BEGIN IMMEDIATE` | Database locked by concurrent worker >5000ms. | `409` | System busy. Retry request with exponential backoff. |
| **Mid-Transaction Failure** | Any step 3–10 | Exception raised. `db.rollback()` executed. Mutex released in `finally`. | `500` | Database rolled back cleanly. Active baseline remains intact. |
| **Post-Capture Graph Drift** | Stage 2 validation | Child repo added/removed since candidate capture. Hash mismatch detected. | `422` | Topology changed. Capture new candidate snapshot matching current topology. |

---

## 12. Data Model Reuse Assessment

The design strictly honors the **Zero-New-Tables** constraint by reusing Cockpit's canonical models:

```mermaid
erDiagram
    workspaces ||--o{ resource_configs : "has baselines"
    resources ||--o{ resource_configs : "anchors baseline"
    workspaces ||--o{ workspace_resources : "associates"
    resources ||--o{ workspace_resources : "belongs to"
    resources ||--o{ resource_relationships : "source / target"
    workspaces ||--o{ historical_events : "audit trail"
    workspaces ||--o{ audit_logs : "security trail"

    resource_configs {
        string id PK
        string resource_id FK
        string workspace_id FK
        int revision_number
        json config_payload "Contains status, edges, evidence"
        string change_reason "[VALIDATED:rev:hash] prefix"
        boolean is_active "True only for currently active baseline"
        datetime created_at
    }

    historical_events {
        string id PK
        string workspace_id FK
        string resource_id FK
        string event_type "HARNESS_BASELINE_PROMOTED, etc."
        string severity "INFO | WARNING"
        string summary
        json payload "Revision details & actor"
        datetime occurred_at
    }

    audit_logs {
        string id PK
        string workspace_id FK
        string actor
        string action_name "HARNESS_BASELINE_PROMOTED"
        string risk_level "CONTROLLED"
        string execution_status "SUCCEEDED | FAILED"
        json sanitized_params
        text outcome_summary
        datetime executed_at
    }
```

1. **`ResourceConfig`:** Stores both candidates and validated baselines. Anchor resource is resolved to the primary harness gateway (`local-sandbox-gateway`). Status is stored inside `config_payload`.
2. **`HistoricalEvent`:** Records lifecycle state changes (`HARNESS_BASELINE_PROMOTED`, `HARNESS_BASELINE_SUPERSEDED`, `HARNESS_BASELINE_DEACTIVATED`, `HARNESS_CANDIDATE_INVALIDATED`).
3. **`AuditLog`:** Records operator actions, execution outcomes, risk levels, and durations.
4. **`WorkspaceResource` & `ResourceRelationship`:** Model the scoped resources and direct `DEPENDS_ON` relationships evaluated during snapshot capture and drift gating.

---

## 13. Security & Authorization Boundaries

1. **Three-Tier Operational Boundaries (ADR-059):**
   - **Tier 1 (Managed Resources - `C:\laragon\www\*`):** Strictly Read-Only. Baseline promotion never touches or writes to child repositories, sandbox scripts, or `.env` files.
   - **Tier 2 (Cockpit Internal State - `cockpit.sqlite3`):** State mutations restricted strictly to `resource_configs`, `historical_events`, and `audit_logs` under write locks.
   - **Tier 3 (External Services - `:8090`, `:3306`):** Probes are strictly non-mutating.
2. **Operator Authorization:**
   - Promotion and deactivation endpoints require explicit `actor` identification.
   - Anonymous or system-automated baseline promotion is **strictly prohibited**.
3. **Secret Protection:**
   - Plaintext passwords, tokens, or private keys must never be serialized into `config_payload`.
   - Domain evidence hashes (SHA-256) are stored instead of raw credential strings.

---

## 14. Open Decisions and Technical Risks

### 14.1 The 10 Required Design Decisions

1. **Decision 1: Zero Drift vs Accepted Drift:** Baseline validation permits explicitly accepted existing drift via structured `DriftAcceptanceRecord`, but **never silently converts drift into an aligned state**. Unaccepted drift blocks promotion.
2. **Decision 2: HIGH vs CRITICAL Blockers:** Confirmed `CRITICAL` findings are **unconditional blockers**. Confirmed `HIGH` findings are **conditional blockers** that may be accepted only via signed `DriftAcceptanceRecord`.
3. **Decision 3: Promotion with `PARTIAL` Evidence:** Permitted **only** when all extractors executed successfully (`SUCCESS` or `PARTIAL_SUCCESS`) and partiality is purely due to AST grammar coverage limits, accompanied by an explicit operator review acknowledgment. `DEGRADED` evidence is an unconditional blocker.
4. **Decision 4: Acceptance of `UNVERIFIED` Findings:** Permitted with structured `unverified_acknowledgments` in the promotion request. Unverified findings represent dynamic syntax outside static AST grammar, not confirmed bugs.
5. **Decision 5: Active Selection Uniqueness without New Tables:** Enforced via application transaction serialization (`BEGIN IMMEDIATE`). Under write lock, existing active records for the anchor resource are updated to `is_active=False` prior to activating the new baseline.
6. **Decision 6: Graph Edge Preservation:** Stored as an explicit array of structured JSON objects (`scoped_edges`) with full resource IDs, canonical names, and roles, sorted deterministically by canonical 3-tuple.
7. **Decision 7: Guaranteeing `BEGIN IMMEDIATE`:** Session state is cleanly rolled back before promotion reads, and `BEGIN IMMEDIATE` is executed directly on the raw connection.
8. **Decision 8: Lifecycle Status Storage:** `config_payload` stores the immutable snapshot state (`"CANDIDATE"` or `"VALIDATED"`). Subsequent states (`SUPERSEDED`, `DEACTIVATED`, `INVALIDATED`) are derived from `is_active=False` and `HistoricalEvent` records.
9. **Decision 9: Atomicity of History and State Swap:** Deactivating the old baseline, activating the new baseline, emitting `HARNESS_BASELINE_PROMOTED`, and emitting `HARNESS_BASELINE_SUPERSEDED` are committed in the **exact same SQLite transaction**.
10. **Decision 10: Snapshot Hash Coverage:** SHA-256 over RFC 8785 canonical JSON covering `schema_version`, `workspace_id`, `config_type`, sorted `scoped_resources`, sorted `scoped_edges`, `domain_evidence_hashes`, `unified_evidence_digest`, and sorted `drift_acceptance_records`.

### 14.2 Technical Risks & Mitigations

- **TR-01 (SQLite Concurrency Starvation):** If long-running read queries hold shared locks, `BEGIN IMMEDIATE` could time out. *Mitigation:* Keep the promotion transaction strictly minimal (in-memory validation precedes write lock; write lock held only for state swap queries and event inserts).
- **TR-02 (Digest Desynchronization):** If an engineer commits code while an operator is approving drift, the evidence changes. *Mitigation:* The gate enforces `live_digest == expected_digest`. If code changes, promotion aborts with `HTTP 409 Conflict`.
- **TR-03 (Payload Hash Verification Overhead):** Recomputing SHA-256 over large JSON payloads could add latency. *Mitigation:* Payloads are compact (<100KB); canonical JSON serialization and SHA-256 compute in <5ms.

---

## 15. H2.5-C Implementation Readiness Criteria

Phase H2.5-C (Baseline Lifecycle Implementation) may begin when this specification is approved. H2.5-C will implement:

1. **`backend/app/domains/governance/baseline_service.py`:**
   - `validate_candidate_baseline(...)`
   - `promote_candidate_baseline(...)`
   - `deactivate_active_baseline(...)`
   - `invalidate_candidate_baseline(...)`
   - `get_active_baseline(...)`
   - `get_baseline_history(...)`
2. **`backend/app/api/v1/router.py`:**
   - Register endpoints: `/baseline/validate`, `/baseline/promote`, `/baseline/active`, `/baseline/deactivate`, `/baseline/history`.
3. **`backend/tests/test_phase_h2_baseline_lifecycle.py`:**
   - Test candidate creation and non-automatic validation.
   - Test drift evidence gating (critical blocker, high blocker with and without acceptance).
   - Test digest mismatch conflict (`409`).
   - Test atomic swap and payload immutability.
   - Test multi-process concurrency (`BEGIN IMMEDIATE` and `_BASELINE_PROMOTION_LOCK`).
   - Test historical event and audit log emission.

---

## 16. Read-Only Safety Verification

- **Git Branch:** `main`
- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Initial Working Tree Status:** Verified. Pre-existing tracked modifications and untracked files preserved intact.
- **Source Code Modifications:** Strictly **ZERO** changes to Python files (`.py`), TypeScript/React files (`.tsx`), or tests.
- **Database Status:** Strictly **ZERO** SQLite schema migrations, DDL, or DML mutations.
- **Child Repositories:** Strictly **ZERO** writes to `C:\laragon\www\*`.
- **Authorized Deliverable:** Authored exactly one report file:
  `document/PHASE_H2_5_B_BASELINE_LIFECYCLE_DESIGN.md`.
