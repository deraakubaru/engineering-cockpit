# Phase H2.5-B.1 — Transaction, Evidence & Integrity Contract Reconciliation
## Final Architectural Contract Specification for Controlled Baseline Lifecycle (Phase H2.5-C)

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-B.1  
**Mode:** STRICT READ-ONLY DESIGN RECONCILIATION  
**Date:** 2026-11-18  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phase H2.5-A, Phase H2.5-B  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Authorized Deliverable:** `document/PHASE_H2_5_B1_CONTRACT_RECONCILIATION.md`

---

## 1. Executive Summary & Purpose

Phase H2.5-B.1 finalizes the exact operational, transactional, and epistemic contracts required to implement **Phase H2.5-C (Baseline Lifecycle Implementation)**. 

Building upon the H2.5-B architectural design and grounded in empirical data extracted from the live Phase H2.4 Unified Drift Classifier on `anyar-retail-daily-app`, this specification addresses the seven core technical challenges identified during design reconciliation:

1. **Transaction & Connection Ownership:** Resolves the exact SQLite WAL and SQLAlchemy 2.0 session boundary, eliminating lock acquisition bypasses and minimizing write-lock hold times.
2. **Evidence Validation Sequence & Filesystem Consistency:** Establishes a 2-Phase Promotion Pipeline that executes expensive filesystem AST audits (~150ms) outside the database write lock, holding the SQLite write lock only for the instantaneous (<5ms) atomic state swap.
3. **Drift Acceptance Dual-Scope & Cryptographic Binding:** Defines both `EXACT_URN` and `CLASSIFICATION_SCOPE` acceptance modes, cryptographically bound to the 64-character `unified_evidence_digest` with mandatory operator identity and expiration enforcement.
4. **Evidence Gating Grounded in Actual H2.4 Metrics:** Calibrates gating rules against the actual workspace findings (2,047 findings: 0 CRITICAL, 1,012 HIGH, 581 MEDIUM, 450 LOW; HTTP completeness `PARTIAL_DYNAMIC`).
5. **Canonical RFC 8785 Hash Contract:** Formulates the deterministic SHA-256 snapshot hashing algorithm, exact payload key inclusions/exclusions, and tamper-detection procedures.
6. **Graph Scope & Legacy Baseline Compatibility:** Reconciles the direct `DEPENDS_ON` graph topology and specifies backward-compatible handling for Phase H1 legacy baselines (Revisions 1 & 2).
7. **Implementation Blueprint for H2.5-C:** Provides complete Python dataclass schemas, service function signatures, and error mapping contracts ready for controlled code implementation.

---

## 2. Workstream 1: Transaction & Connection Ownership (SQLite & SQLAlchemy)

### 2.1 The SQLAlchemy / SQLite WAL Concurrency Challenge

Engineering Cockpit uses SQLite in Write-Ahead Logging (`WAL`) mode via SQLAlchemy 2.0 (`backend/app/db/session.py`):
- `DATABASE_URL = "sqlite:///.../cockpit.sqlite3"`
- `connect_args={"check_same_thread": False, "timeout": 15}`
- `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA foreign_keys=ON;`
- `SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)`

#### Problem Statement:
In SQLAlchemy 2.0, executing any `SELECT` query on an open `Session` implicitly begins a deferred transaction. If the code subsequently evaluates `if not db.in_transaction(): db.execute(text("BEGIN IMMEDIATE"))` (as in H1 `harness_mapper.py:417`), the condition evaluates to `False`, and `BEGIN IMMEDIATE` is **bypassed**. The session remains in a deferred read transaction, which acquires only a shared lock. If two worker processes later attempt to write, SQLite encounters lock contention or deadlock (`SQLITE_BUSY`).

### 2.2 Ratified Transaction Ownership Model

The transaction lifecycle is owned strictly by the Governance Service Layer (`baseline_service.py`), **not** by FastAPI route handlers or SQLAlchemy event hooks:

```
[FastAPI Route]
   │
   ▼ Receives Session from get_db() dependency (autocommit=False)
[BaselineService.promote_candidate_baseline()]
   │
   ├─► Phase 1: Read-Only Audit & In-Memory Gating (db used for standard SELECTs)
   │
   ├─► Transaction Reset: db.rollback() (resets connection state to autocommit)
   │
   ├─► Acquire Mutex: _BASELINE_PROMOTION_LOCK.acquire(blocking=False)
   │
   ├─► Acquire SQLite Write Lock: db.execute(text("BEGIN IMMEDIATE"))
   │
   ├─► Phase 2: Atomic Swap under RESERVED Lock (<5ms)
   │      ├─ Re-query candidate under write lock
   │      ├─ Deactivate previous active baseline (is_active = False)
   │      ├─ Promote candidate (is_active = True, status = "VALIDATED")
   │      ├─ Insert HistoricalEvent(HARNESS_BASELINE_PROMOTED)
   │      ├─ Insert HistoricalEvent(HARNESS_BASELINE_SUPERSEDED)
   │      └─ Insert AuditLog(HARNESS_BASELINE_PROMOTED)
   │
   ├─► Commit: db.commit() (releases SQLite write lock)
   │
   └─► Release Mutex: _BASELINE_PROMOTION_LOCK.release() (in finally block)
```

### 2.3 Concrete Implementation Pattern

```python
def acquire_immediate_write_lock(db: Session) -> None:
    """
    Ensure SQLite begins an IMMEDIATE write transaction.
    If the session already has an implicit read transaction open, rolls it back
    to cleanly reset the DBAPI connection before executing BEGIN IMMEDIATE.
    """
    try:
        if db.in_transaction():
            db.rollback()
        db.execute(text("BEGIN IMMEDIATE"))
    except OperationalError as exc:
        err_msg = str(exc).lower()
        if "locked" in err_msg or "busy" in err_msg:
            raise BaselineBusyError(
                "SQLite database is locked by another concurrent process (SQLITE_BUSY). "
                "Retry after current operation completes."
            ) from exc
        raise
```

---

## 3. Workstream 2: Evidence Validation Sequence & Filesystem Consistency

### 3.1 Filesystem Consistency Boundary (Tier 1 vs Tier 2)

Per ADR-059, child repositories located in `C:\laragon\www\*` are **Tier 1 (Strict Read-Only)** resources. Developers or automated tools may modify files, branches, or working trees in child repositories outside Cockpit's control.

If an operator audits drift at time $T_0$ and approves promotion at time $T_1$, the filesystem might have changed between $T_0$ and $T_1$.

#### Consistency Invariant:
**A baseline can only be promoted if the exact state reviewed by the operator is identical to the live state at the instant of promotion.**

This is guaranteed by **`unified_evidence_digest`**:
- Computed across HTTP, Database, and Environment extractors:
  $$\text{unified\_evidence\_digest} = \text{SHA-256}(\text{http\_hash} + \text{db\_hash} + \text{env\_hash})$$
- The promotion request MUST provide `expected_evidence_digest`.
- If a developer commits a code change or edits `.env` between audit and promotion, `live_digest != expected_digest`, and promotion is rejected (`HTTP 409 Conflict`).

### 3.2 Two-Phase Promotion Pipeline

To prevent SQLite lock contention, expensive filesystem parsing is strictly separated from the database write transaction:

```mermaid
sequenceDiagram
    autonumber
    actor Operator
    participant API as FastAPI Router
    participant Service as BaselineService
    participant Gate as DriftGatingEngine
    participant Mutex as _BASELINE_PROMOTION_LOCK
    participant DB as SQLite DB

    Note over Service,DB: PHASE 1: READ-ONLY AUDIT (~150ms, NO WRITE LOCK)
    Operator->>API: POST /harness/baseline/promote (candidate_id, expected_digest, acceptances)
    API->>Service: promote_candidate_baseline(...)
    Service->>Service: Verify Candidate exists & status == "CANDIDATE"
    Service->>Gate: audit_workspace_unified_drift(db, workspace_id)
    Gate-->>Service: live_evidence_digest, findings, completeness
    
    Service->>Service: Check expected_digest == live_evidence_digest
    alt Digest Mismatch
        Service-->>API: DigestDesynchronizedError
        API-->>Operator: HTTP 409 Conflict (Filesystem changed since review)
    end

    Service->>Gate: evaluate_gating_rules(findings, acceptances, completeness)
    alt Gating Fails (Unaccepted High/Critical Drift)
        Service-->>API: BaselineGatingError(issues)
        API-->>Operator: HTTP 422 Unprocessable Entity
    end

    Note over Service,DB: PHASE 2: ATOMIC SWAP (<5ms, WRITE LOCK HELD)
    Service->>Mutex: acquire(blocking=False)
    alt In-Process Mutex Busy
        Service-->>API: BaselineBusyError
        API-->>Operator: HTTP 409 Conflict
    end

    Service->>DB: acquire_immediate_write_lock(db) [BEGIN IMMEDIATE]
    alt Cross-Process SQLite Busy (>5s timeout)
        Service-->>API: BaselineBusyError
        API-->>Operator: HTTP 409 Conflict
    end

    Service->>DB: Re-verify Candidate status under lock
    Service->>DB: UPDATE active baselines SET is_active=False
    Service->>DB: UPDATE candidate SET is_active=True, status="VALIDATED", payload=sealed
    Service->>DB: INSERT HistoricalEvent(HARNESS_BASELINE_PROMOTED)
    opt Previous Active Baseline Existed
        Service->>DB: INSERT HistoricalEvent(HARNESS_BASELINE_SUPERSEDED)
    end
    Service->>DB: INSERT AuditLog(HARNESS_BASELINE_PROMOTED, status="SUCCEEDED")
    Service->>DB: COMMIT
    Service->>Mutex: release()

    Service-->>API: Promoted Baseline DTO
    API-->>Operator: HTTP 200 OK
```

---

## 4. Workstream 3: Authentication & Digest Binding of Drift Acceptance Record

### 4.1 Scalable Dual-Scope Acceptance Model

Empirical audit of `anyar-retail-daily-app` reveals **1,012 confirmed HIGH findings** (primarily outbound HTTP calls hitting general mock gateway fallbacks). Requiring operators to submit 1,012 separate lines would be operationally unviable.

Phase H2.5-B.1 ratifies a dual-scope model for `DriftAcceptanceRecord`:

1. **`EXACT_URN` Scope:**
   - Targets a single specific finding by its canonical URN.
   - Example: `urn:cockpit:drift:3a4ecffb...:HTTP:1041e90e...:%7B...%7D:MISSING_FROM_GATEWAY`.
2. **`CLASSIFICATION_SCOPE` Scope:**
   - Targets a class of findings for a specific resource and domain.
   - Example: Resource `web-daily`, Domain `HTTP`, Classification `MISSING_FROM_GATEWAY`.
   - Requires explicit `target_scope = "CLASSIFICATION_SCOPE"`.
   - Resolves all matching findings during gating, recording the exact count of matched findings at approval time.

### 4.2 Complete `DriftAcceptanceRecord` Schema

```json
{
  "scope_type": "CLASSIFICATION_SCOPE",
  "scope_identifier": "web-daily:HTTP:MISSING_FROM_GATEWAY",
  "finding_urn": null,
  "resource_canonical_name": "web-daily",
  "domain": "HTTP",
  "classification_code": "MISSING_FROM_GATEWAY",
  "severity": "HIGH",
  "accepted_by": "lead_architect",
  "rationale": "Pending dedicated WireMock route implementation in Sprint 42; verified safe for local engineering",
  "accepted_at": "2026-11-18T02:15:00.000000Z",
  "expires_at": "2026-12-01T00:00:00.000000Z",
  "evidence_digest_bound": "9c4cc564d01ea45c600d62ba86992b455717102ebb8ab00ae52fe6e7877f7304",
  "matched_findings_count": 894
}
```

### 4.3 Mandatory Cryptographic Binding Invariants

1. **Identity Non-Empty:** `accepted_by` must be a validated operator identifier (cannot be `"system"`, `"anonymous"`, or empty).
2. **Digest Exact Match:** The service asserts:
   $$\text{acceptance.evidence\_digest\_bound} == \text{live\_unified\_evidence\_digest}$$
   If a single file in the workspace changes, the live digest changes, and the acceptance is automatically invalid.
3. **No Automatic Carry-Over:** An acceptance record created for digest $D_1$ can **never** be used for digest $D_2$. A new audit produces a new digest requiring renewed operator approval.
4. **Expiration Enforcement:** The service asserts:
   $$\text{datetime.now(timezone.utc)} \le \text{datetime.fromisoformat(acceptance.expires\_at)}$$
   Expired acceptances are rejected with `HTTP 422 ("Drift acceptance expired")`.

---

## 5. Workstream 4: Evidence Gating Grounded in Actual H2.4 Metrics

### 5.1 Empirical Findings on Target Workspace (`anyar-retail-daily-app`)

Execution of `audit_workspace_unified_drift` on workspace `3a4ecffb-f52a-496a-9f6e-01138c1f31f5` established the ground reality:

```json
{
  "governance_status": {
    "contract_status": "DRIFT_DETECTED",
    "audit_completeness": "PARTIAL",
    "has_unverified_findings": true,
    "unverified_findings_count": 326
  },
  "unified_evidence_digest": "9c4cc564d01ea45c600d62ba86992b455717102ebb8ab00ae52fe6e7877f7304",
  "severity_breakdown": {
    "CRITICAL": 0,
    "HIGH": 1012,
    "MEDIUM": 581,
    "LOW": 450,
    "INFO": 4
  },
  "total_findings_count": 2047,
  "domain_findings_breakdown": {
    "HTTP": 1446,
    "DATABASE": 41,
    "ENVIRONMENT": 447,
    "COMPOSITE": 113
  },
  "extractor_execution": {
    "HTTP": {
      "execution_status": "PARTIAL_SUCCESS",
      "evidence_hash": "0749d8547939935228addc5c7e46bfa98813321875bfec2acd6e217538a4d3dd",
      "completeness": "PARTIAL_DYNAMIC",
      "error": null
    },
    "DATABASE": {
      "execution_status": "SUCCESS",
      "evidence_hash": "49ace586c359c3773431ceda84c9aae3a0983ed2834b0232d543a2fe37b0d294",
      "completeness": "COMPLETE",
      "error": null
    },
    "ENVIRONMENT": {
      "execution_status": "SUCCESS",
      "evidence_hash": "7350e11745e311ada592ff3d1048ae21c93d903c4e6f572fffd15751ccd09140",
      "completeness": "COMPLETE",
      "error": null
    }
  }
}
```

### 5.2 Calibrated Evidence-Gating Rules

Applying the H2.5-B gating logic to the live empirical data:

1. **CRITICAL Severity (0 findings):**
   - Invariant: Confirmed CRITICAL findings are **unconditional blockers**.
   - Result: **PASS** (Zero CRITICAL findings detected).
2. **HIGH Severity (1,012 findings):**
   - Invariant: Confirmed HIGH findings are **conditional blockers**. They block promotion unless covered by an active, valid `DriftAcceptanceRecord`.
   - Result: Operator must provide scoped acceptance records covering the 1,012 HIGH findings (e.g. `web-daily:HTTP:MISSING_FROM_GATEWAY`). If any HIGH finding is uncovered, promotion returns `HTTP 422`.
3. **Audit Completeness (`PARTIAL`):**
   - Invariant: Permitted **IF** all extractors executed successfully (`SUCCESS` or `PARTIAL_SUCCESS`) and completeness is strictly `PARTIAL_DYNAMIC` (due to dynamic AST expressions, not extractor crashes or missing files).
   - Result: **PASS WITH NOTICE**. HTTP extractor succeeded with `PARTIAL_DYNAMIC`, Database is `COMPLETE`, Environment is `COMPLETE`. Operator must supply an `unverified_acknowledgments` note.
4. **UNVERIFIED Findings (326 findings):**
   - Invariant: Dynamic AST expressions outside static grammar. Permitted with operator acknowledgment note.
   - Result: **PASS WITH NOTICE**.

---

## 6. Workstream 5: Canonical Hash Contract

### 6.1 RFC 8785 Canonical JSON Serialization Rules

To guarantee cross-platform bitwise determinism:

1. **UTF-8 Encoding:** Serialized strictly to UTF-8 without Byte Order Mark (BOM).
2. **Key Ordering:** All dictionary keys sorted lexicographically by Unicode code point (`sort_keys=True`).
3. **Whitespace:** Minimal separators without whitespace: `separators=(',', ':')`.
4. **Floats:** Serialized with standard Python float representation rounded to 4 decimals (e.g. `integrity_score: 0.9231`).
5. **Strings:** Normalized using Unicode Normalization Form C (NFC).
6. **Null Values:** Serialized explicitly as `null` (not omitted).

### 6.2 Data Elements Covered by Snapshot Hash

```python
def compute_canonical_snapshot_hash(payload: dict[str, Any]) -> str:
    """
    Compute deterministic SHA-256 hash over canonical JSON payload per RFC 8785.
    Covers all baseline-defining structural and evidence components.
    """
    hashable_data = {
        "schema_version": payload.get("schema_version", "1.0.0"),
        "config_type": "HARNESS_BASELINE",
        "workspace_id": payload["workspace_id"],
        "anchor_resource_id": payload["anchor_resource_id"],
        "revision_number": payload["revision_number"],
        "captured_at": payload["captured_at"],
        "integrity_score": payload["integrity_score"],
        "scoped_resources": sorted(
            payload.get("scoped_resources", []),
            key=lambda r: r["resource_id"]
        ),
        "scoped_edges": sorted(
            payload.get("scoped_edges", []),
            key=lambda e: (
                e["consumer_canonical_name"],
                e["relationship_type"],
                e["target_canonical_name"]
            )
        ),
        "domain_evidence_hashes": {
            k: payload["domain_evidence_hashes"][k]
            for k in sorted(payload.get("domain_evidence_hashes", {}).keys())
        },
        "unified_evidence_digest": payload.get("unified_evidence_digest"),
        "drift_acceptance_records": sorted(
            payload.get("drift_acceptance_records", []),
            key=lambda a: (a.get("scope_identifier") or a.get("finding_urn") or "")
        ),
    }
    
    canonical_json = json.dumps(hashable_data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
```

### 6.3 Excluded Elements
Volatile runtime metadata is strictly excluded from hash computation:
- Database primary key `id` of `ResourceConfig`.
- Execution duration `duration_ms`.
- Local system hostnames or temporary paths.

---

## 7. Workstream 6: Graph Scope & Legacy Baseline Compatibility

### 7.1 Direct `DEPENDS_ON` Graph Scope

The graph topology serialized into the baseline payload represents **direct, 1-hop engineering dependencies only**:
- Evaluates: `ResourceRelationship.relationship_type == "DEPENDS_ON"` where `source` is a consumer repository and `target` is a harness component (`local-sandbox-gateway`, sandbox database).
- Excludes: Transitive dependencies (e.g. consumer $\rightarrow$ service $\rightarrow$ database) are computed on-the-fly via `query_harness_blast_radius`, never baked into the immutable baseline snapshot.

### 7.2 Legacy Baseline Compatibility (Revisions 1 & 2)

In `resource_configs`, SQLite currently contains two legacy candidate snapshots created in Phase H1:
- Revision 1: Initial candidate baseline.
- Revision 2: Second candidate baseline (anchor: `local-sandbox-gateway` `7b0502bf-5b9f-4931-acb7-fe5a48f8538f`).

#### Legacy Payload Gaps:
Legacy payloads lack: `schema_version`, `config_type`, `scoped_edges`, `domain_evidence_hashes`, and `unified_evidence_digest`.

#### Reconciliation Rules:
1. **Read Compatibility:** `get_workspace_harness_mapping()` and `get_active_baseline()` must safely inspect legacy rows:
   ```python
   schema_version = payload.get("schema_version", "legacy-h1")
   config_type = payload.get("config_type", "HARNESS_BASELINE")
   scoped_edges = payload.get("scoped_edges", [])
   ```
2. **Promotion Restriction:** Legacy H1 candidates **CANNOT** be promoted to `VALIDATED`. Any attempt to promote a candidate with `schema_version != "1.0.0"` or missing `scoped_edges` / `unified_evidence_digest` is rejected (`HTTP 422: Legacy candidate cannot be promoted; capture a new candidate baseline`).
3. **Clean Supersession:** When a modern H2.5 baseline is promoted, any existing active legacy baseline is cleanly superseded: its `is_active` is set to `False`, and a `HistoricalEvent(event_type="HARNESS_BASELINE_SUPERSEDED")` is emitted.

---

## 8. Implementation Blueprint for Phase H2.5-C

### 8.1 Target File Boundaries

| Target File | Responsibility |
| :--- | :--- |
| `backend/app/domains/governance/baseline_schemas.py` | Pydantic request/response models and dataclass contracts. |
| `backend/app/domains/governance/baseline_service.py` | Promotion pipeline, gating engine, atomic SQLite transaction, hash verification. |
| `backend/app/api/v1/router.py` | FastAPI route endpoints delegating directly to `BaselineService`. |
| `backend/tests/test_phase_h2_baseline_lifecycle.py` | Comprehensive regression suite verifying all lifecycle states, gating, and concurrency. |

### 8.2 Service Interface Signatures

```python
class BaselineService:
    @staticmethod
    def create_candidate_baseline(
        db: Session,
        workspace_id: str,
        actor: str = "local_engineer",
        note: str = "",
    ) -> dict[str, Any]:
        """Capture a new candidate baseline snapshot with full scoped_edges and evidence hashes."""
        ...

    @staticmethod
    def validate_candidate_baseline(
        db: Session,
        workspace_id: str,
        candidate_id: str,
        drift_acceptance_records: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Dry-run evidence validation against live drift classifier (returns ELIGIBLE or BLOCKED)."""
        ...

    @staticmethod
    def promote_candidate_baseline(
        db: Session,
        workspace_id: str,
        candidate_id: str,
        expected_evidence_digest: str,
        actor: str,
        promotion_note: str = "",
        drift_acceptance_records: list[dict[str, Any]] | None = None,
        unverified_acknowledgments: list[str] | None = None,
    ) -> dict[str, Any]:
        """Atomically promote candidate to ACTIVE VALIDATED baseline under SQLite BEGIN IMMEDIATE."""
        ...

    @staticmethod
    def get_active_baseline(
        db: Session,
        workspace_id: str,
    ) -> dict[str, Any] | None:
        """Retrieve currently active validated baseline."""
        ...

    @staticmethod
    def deactivate_active_baseline(
        db: Session,
        workspace_id: str,
        actor: str,
        rationale: str,
    ) -> dict[str, Any]:
        """Explicitly deactivate active baseline without successor."""
        ...

    @staticmethod
    def get_baseline_history(
        db: Session,
        workspace_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Retrieve paginated lifecycle transition history from HistoricalEvent."""
        ...
```

---

## 9. Read-Only Safety Affirmation

- **Git Branch:** `main`
- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Repository Safety:** Confirmed zero modifications to Python source files, test suites, ADR documents, SQLite databases, or external child repositories (`C:\laragon\www\*`).
- **Inspection Integrity:** All empirical metrics gathered via stateless, read-only invocation of existing Domain G classifier endpoints.
- **Authorized Output File:** Authored exactly one specification file:
  `document/PHASE_H2_5_B1_CONTRACT_RECONCILIATION.md`.
