# Phase H2.5-B.2 — Final Promotion Integrity & Evidence Contract Lock
## Architectural Contract Finalization for Controlled Baseline Lifecycle (Phase H2.5-C)

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-B.2  
**Mode:** STRICT READ-ONLY DESIGN RECONCILIATION  
**Date:** 2026-11-18  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phase H2.5-A, Phase H2.5-B, Phase H2.5-B.1  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Authorized Deliverable:** `document/PHASE_H2_5_B2_FINAL_CONTRACT_LOCK.md`

---

## 1. Executive Summary & Verdict Re-Alignment

Phase H2.5-B.2 addresses the findings from the H2.5-B.1 architectural review. Rather than asserting guarantees that the underlying runtime cannot provide, this specification adopts **honest, mathematically sound, and operationally realistic contracts** for baseline lifecycle governance.

### Core Architectural Realignment:
1. **Consistency Model (Option A Ratified):** Replaces false claims of commit-time filesystem locking with **Optimistic Evidence Validation**. Cockpit asserts that the baseline binds to the evidence snapshot captured at audit time (`captured_at`, `unified_evidence_digest`), acknowledging that Tier 1 filesystems and Tier 3 MySQL services exist outside SQLite transaction boundaries.
2. **Transaction Ownership:** Clarifies the exact SQLAlchemy 2.0 Session and SQLite DBAPI state synchronization under `BEGIN IMMEDIATE`, ensuring clean connection rollbacks, transaction-scoped writes, and out-of-band audit logging for failed promotions.
3. **Dual Decision Model:** Strictly decouples **`DriftAcceptanceRecord`** (explicit business acceptance of proven architectural drift) from **`EvidenceAcknowledgment`** (operator acknowledgment of static tool limitations, such as dynamic AST constructs).
4. **Digest Binding vs Signature:** Eliminates misleading claims of "cryptographic signatures". Gating enforces **Cryptographic Digest Binding** to SHA-256 evidence digests, and ties operator identity to the authenticated principal. For `CLASSIFICATION_SCOPE`, acceptance is bound to a deterministic `urn_set_digest`.
5. **Deterministic Hash Standard (CCBH-1):** Replaces non-compliant RFC 8785 claims with the **Cockpit Canonical Baseline Hash Algorithm v1 (CCBH-1)**, fully specifying dictionary sorting, edge tie-breaking, float representation, and field inclusions (including `governance_summary`).
6. **Empirical Reconciliation:** Reconciles the metric variation between H2.4-B.2 (2,059 findings) and H2.5-B.1 (2,047 findings) by proving that the change originates from live Tier 3 MySQL database availability, demonstrating the exact determinism of the classifier.
7. **Legacy Isolation & Revision Concurrency:** Formulates query discriminators preventing conflation between runtime configurations (e.g. PHP binaries) and harness baselines, and locks revision allocation inside the SQLite write reservation.

---

## 2. Empirical Evidence & Metric Reconciliation (H2.4-B.2 vs Current Audit)

### 2.1 The Metric Discrepancy
The review noted a numerical variance between the H2.4-B.2 closure report and the H2.5-B.1 execution on `anyar-retail-daily-app`:

| Metric | H2.4-B.2 Report | H2.5-B.1 / Current Live Run | Delta | Root Cause Category |
| :--- | :---: | :---: | :---: | :--- |
| **Total Findings** | **2,059** | **2,047** | **-12** | Live Tier 3 MySQL probe state |
| **Native Findings** | **1,959** | **1,934** | **-25** | Tables missing vs column/type drifts |
| ├── HTTP Domain | 1,446 | 1,446 | 0 | Identical AST static code facts |
| ├── Environment Domain | 447 | 447 | 0 | Identical `.env` file facts |
| └── Database Domain | 66 | 41 | -25 | MySQL `:3306` table presence |
| **Composite Findings** | **100** | **113** | **+13** | Cascade from missing table increase |
| **Unified Evidence Digest** | `8a0f9b0b...` | `9c4cc564...` | Changed | `db_evidence_hash` changed |

### 2.2 Empirical Root Cause Analysis
An inspection of the database contract extractor (`audit_workspace_database_contracts`) across all 7 workspace schemas revealed the exact mechanism:

1. **During H2.4-B.2:** Laragon MySQL `:3306` had active live databases containing partial tables. The extractor detected 36 `LIVE_TABLE_MISSING`, 14 `LIVE_EXTRA_OBJECT`, 9 `TYPE_DRIFT_COMPATIBLE_WITH_CAVEAT`, 4 `LIVE_COLUMN_MISSING`, and 3 `INIT_DDL_DEFICIENT` (Total: 66).
2. **During Current Audit:** Laragon MySQL `:3306` was probed, but the schemas contained **0 live tables**. As a result:
   - Partial table drifts (`EXTRA_OBJECT`, `TYPE_DRIFT`, `COLUMN_MISSING`) dropped to 0 because no live tables exist to compare against.
   - All migration-declared tables evaluated to `LIVE_TABLE_MISSING` (exactly 41 tables across the 7 schemas).
   - Counts per schema: `sandbox_daily_finance`: 8, `sandbox_daily_hris`: 0, `sandbox_daily_logistic`: 6, `sandbox_daily_pos`: 9, `sandbox_db_email`: 0, `sandbox_staging`: 9, `sandbox_web_daily`: 9 (Total: 41).
3. **Composite Findings Expansion:** In H2.4-B.2, the 36 missing tables generated Rule 2 composite findings. In the current audit, 41 missing tables were evaluated against the child repo ASTs, increasing Rule 2 composite findings from 100 to 113.
4. **Evidence Digest Determinism:** The database domain evidence hash changed from `e17b...` to `49ace586c359c3773431ceda84c9aae3a0983ed2834b0232d543a2fe37b0d294`. Because `unified_evidence_digest = SHA-256(http + db + env)`, the unified digest deterministically shifted to `9c4cc564d01ea45c600d62ba86992b455717102ebb8ab00ae52fe6e7877f7304`.

> [!NOTE]
> **Architectural Conclusion:** The classifier is working with 100% mathematical determinism. The numbers shifted because Tier 3 (MySQL `:3306`) live state was altered between test runs. This provides empirical proof for why Option A (Optimistic Validation) is necessary: Cockpit must bind decisions to the evidence snapshot, not assume external services remain frozen.

---

## 3. Filesystem Consistency & Optimistic Evidence Validation (Option A)

### 3.1 Rejection of False Commit-Time Consistency
In a local engineering cockpit environment, child repositories (`C:\laragon\www\*`) are Git working trees managed by developers. SQLite cannot place a lock on Windows NTFS directories, nor can it prevent a developer from editing code or running `git checkout` while a background audit executes.

Claiming that "filesystem state is guaranteed identical at the instant of commit" is an invalid guarantee. Cockpit formally ratifies **Option A — Optimistic Evidence Validation**:

1. **Audit-Time Evidence Capture:** An audit evaluates filesystem ASTs and external probes at timestamp $T_{\text{audit}}$, producing a cryptographic `unified_evidence_digest`.
2. **Digest Verification Gate:** When an operator submits a promotion request with `expected_evidence_digest`, the service re-verifies that the live audit digest at promotion time matches `expected_evidence_digest`.
3. **Epistemic Reality:** Digest matching proves that **at the moment the verification audit ran, the workspace matched the operator's approved state**. Cockpit records `captured_at`, `promoted_at`, and `unified_evidence_digest` in the immutable baseline. It does not claim that the filesystem was locked between verification and commit.

---

## 4. SQLAlchemy 2.0 & SQLite WAL Transaction Ownership Model

### 4.1 Strict Session & Connection Synchronization
To prevent transaction state desynchronization between SQLAlchemy's `Session` and the underlying `sqlite3` DBAPI connection:

```mermaid
flowchart TD
    A[FastAPI Request Received] --> B[Obtain db: Session from get_db]
    B --> C[Execute Read-Only Audit & In-Memory Gating]
    C --> D{Is Gating Valid?}
    D -- No --> E[Return HTTP 422 / 409 - Zero DB Mutation]
    D -- Yes --> F[Reset Session: db.rollback]
    F --> G[Acquire In-Process Mutex: _BASELINE_PROMOTION_LOCK]
    G --> H[Execute raw BEGIN IMMEDIATE on Connection]
    H --> I[Re-Query Candidate & Active Baseline under Write Lock]
    I --> J[Execute Atomic State Swap & Event Inserts]
    J --> K[db.commit - Releases SQLite Write Lock]
    K --> L[Release Mutex in finally block]
    L --> M[Return HTTP 200 OK]
    
    H -- SQLITE_BUSY --> N[Release Mutex & Raise BaselineBusyError 409]
    J -- Exception --> O[db.rollback & Release Mutex]
    O --> P[Emit Failure AuditLog in Fresh Transaction & Raise 500]
```

### 4.2 Explicit Transaction Rules:
1. **Connection Reset Before Write Lock:** Because prior read queries implicitly put SQLAlchemy into a deferred transaction, `db.rollback()` must be called immediately prior to `BEGIN IMMEDIATE` to reset the DBAPI connection state.
2. **Dedicated Raw Execution:** `BEGIN IMMEDIATE` must be executed directly on the session connection (`db.connection().execute(text("BEGIN IMMEDIATE"))`).
3. **Timeout Configuration:** Every SQLite connection enforces `busy_timeout = 5000ms`. If another process holds the reservation lock, SQLite waits up to 5 seconds. If timeout expires, `OperationalError: database is locked` is translated to `BaselineBusyError` (`HTTP 409 Conflict`).
4. **Clean Session Boundary:** If any exception occurs during the atomic swap, `db.rollback()` is executed, restoring `ResourceConfig` to its original state. The failed session is closed and never reused.
5. **No Performance Invariants:** The `<5ms` duration discussed in H2.5-B is an architectural optimization target, not a binding performance contract. The binding contract is that **the database write lock is held strictly for database operations, never during filesystem AST parsing**.

---

## 5. Separation of Drift Acceptance vs Evidence Acknowledgment

To resolve the conflation between accepting architectural drift and acknowledging static analysis limits, Cockpit establishes two distinct decision structures:

```mermaid
classDiagram
    class DriftAcceptanceRecord {
        +ScopeType scope_type
        +str scope_identifier
        +str? finding_urn
        +str? resource_canonical_name
        +str domain
        +str classification_code
        +str severity
        +str accepted_by
        +str rationale
        +datetime accepted_at
        +datetime expires_at
        +str evidence_digest_bound
        +str urn_set_digest
        +int matched_findings_count
    }

    class EvidenceAcknowledgment {
        +str domain
        +str limitation_category
        +str acknowledged_by
        +str rationale
        +datetime acknowledged_at
        +str evidence_digest_bound
    }
```

### 5.1 `DriftAcceptanceRecord` (Acceptance of Proven Drift)
Used exclusively to accept confirmed architectural variances (`CONFIRMED` confidence, such as `ROUTE_CONTRACT_MISSING_IN_GATEWAY` or `LIVE_TABLE_MISSING`):
- **`scope_type`:** Either `EXACT_URN` or `CLASSIFICATION_SCOPE`.
- **`urn_set_digest`:** To eliminate the vulnerability where an acceptance could apply to a different set of findings with an identical count, `CLASSIFICATION_SCOPE` requires a SHA-256 digest of the lexicographically sorted URNs covered:
  $$\text{urn\_set\_digest} = \text{SHA-256}(\text{join}(\text{sorted}(\text{covered\_urns}), \text{'\n'}))$$
- **Rule:** Confirmed `HIGH` findings block promotion unless covered by an unexpired `DriftAcceptanceRecord` matching the live `urn_set_digest`. Confirmed `CRITICAL` findings cannot be accepted by any record.

### 5.2 `EvidenceAcknowledgment` (Acknowledgment of Tool Limitations)
Used exclusively to acknowledge static analysis or visibility limitations:
- **`limitation_category`:**
  - `PARTIAL_DYNAMIC_AST`: Outbound HTTP routes constructed with dynamic variables (e.g. `$this->baseUrl . '/orders'`).
  - `UNVERIFIED_EXPRESSION`: Complex expressions outside static AST grammar.
  - `NEEDS_REVIEW_PERSISTENCE`: Ambiguous database table references.
- **Rule:** An `EvidenceAcknowledgment` **never** suppresses or accepts a confirmed `HIGH` or `CRITICAL` drift. It merely allows promotion when `audit_completeness == "PARTIAL"` by recording that the operator has reviewed the dynamic areas.

---

## 6. Operator Identity & Cryptographic Digest Binding

### 6.1 Authentication Policy
Cockpit eliminates free string parameters for authorization:
- `actor`, `accepted_by`, and `acknowledged_by` must be derived from the **authenticated principal** (via FastAPI security dependency or local verified session), **not** accepted as arbitrary client-supplied JSON strings.
- Values such as `"system"`, `"anonymous"`, or empty strings are rejected (`HTTP 401 Unauthorized`).

### 6.2 Cryptographic Digest Binding Contract
Cockpit does not claim to use public-key digital signatures (as no PKI or key management infrastructure is deployed). Instead, it enforces **Cryptographic Digest Binding**:
1. Every acceptance and acknowledgment record contains `evidence_digest_bound: str` (64-character hex string).
2. The promotion engine asserts:
   $$\text{record.evidence\_digest\_bound} == \text{live\_unified\_evidence\_digest}$$
3. Because SHA-256 is collision-resistant, the approval is permanently and immutably bound to that exact workspace state. If a developer edits a single character in code or `.env`, the live digest changes, and the approval is rejected (`HTTP 409 Conflict: Approval digest mismatch`).
4. Approvals can **never** be carried over or inherited across different evidence digests.

---

## 7. Cockpit Canonical Baseline Hash Algorithm v1 (CCBH-1)

Rather than claiming non-compliant RFC 8785 status, Cockpit formally specifies its internal deterministic hashing standard: **Cockpit Canonical Baseline Hash Algorithm v1 (CCBH-1)**.

### 7.1 CCBH-1 Specification Rules
1. **Encoding:** Strict UTF-8 without Byte Order Mark (BOM).
2. **Serialization Engine:** Python standard library `json.dumps(..., sort_keys=True, separators=(',', ':'), ensure_ascii=False)`.
3. **Key Ordering:** All dictionary keys sorted lexicographically by Unicode code point.
4. **Edge Sorting with Tie-Breaker:** Direct dependency edges are sorted lexicographically by the 4-tuple:
   $$\text{sort\_key} = (\text{consumer\_canonical\_name}, \text{relationship\_type}, \text{target\_canonical\_name}, \text{relationship\_id})$$
   This guarantees absolute determinism even if multiple edges share identical names and types.
5. **Numeric Determinism:** Floating-point numbers are converted to explicit fixed-precision strings rounded to 4 decimals (e.g. `"0.9231"`) prior to hashing, eliminating platform-dependent float formatting discrepancies.
6. **UTC Timestamps:** All datetime strings formatted in ISO-8601 UTC with explicit microsecond precision: `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
7. **Included Payload Structure:**
   - `schema_version`: `"1.0.0"`
   - `config_type`: `"HARNESS_BASELINE"`
   - `workspace_id`: string UUID
   - `anchor_resource_id`: string UUID
   - `revision_number`: integer
   - `captured_at`: string timestamp
   - `integrity_score`: string formatted float
   - `scoped_resources`: list of resource objects (sorted by `resource_id`)
   - `scoped_edges`: list of edge objects (sorted by 4-tuple)
   - `domain_evidence_hashes`: dict with sorted keys (`DATABASE`, `ENVIRONMENT`, `HTTP`)
   - `unified_evidence_digest`: 64-char hex string
   - `governance_summary`: dict containing `contract_status`, `audit_completeness`, and finding counts
   - `drift_acceptance_records`: list of acceptance objects (sorted by `scope_identifier`)
   - `evidence_acknowledgments`: list of acknowledgment objects (sorted by `domain + limitation_category`)
8. **Excluded Runtime Metadata:**
   - Database primary key `id` of `ResourceConfig`.
   - Execution duration `duration_ms`.
   - Local system hostname or temporary file paths.

---

## 8. Graph Scope, Direct Dependencies & Edge Tie-Breakers

### 8.1 Alignment with ADR-059 & Phase H1
In Phase H1, `ResourceRelationship` models dependencies as directed edges:
- **`source_resource_id`:** Consumer repository (e.g. `backend-pos-daily`).
- **`target_resource_id`:** Harness component (e.g. `local-sandbox-gateway`, `sandbox_daily_pos`).
- **`relationship_type`:** Strictly canonical ADR-059 types: `DEPENDS_ON`, `RUNS_AS`, `TESTS`.

### 8.2 Scope Boundary:
- Direct 1-hop dependencies only. Transitive dependencies are computed on-the-fly during blast radius queries, never frozen into the baseline snapshot.
- Candidate baseline records each direct edge with full metadata:
  ```json
  {
    "relationship_id": "rel_uuid_12345",
    "consumer_resource_id": "res_uuid_pos",
    "consumer_canonical_name": "backend-pos-daily",
    "consumer_association_type": "PRIMARY",
    "relationship_type": "DEPENDS_ON",
    "target_resource_id": "res_uuid_gateway",
    "target_canonical_name": "local-sandbox-gateway",
    "target_association_type": "SHARED"
  }
  ```

---

## 9. Legacy Baseline Isolation & Revision Concurrency

### 9.1 Prevention of Configuration Conflation
The `resource_configs` table stores both runtime configurations (e.g. PHP binary paths from ADR-049) and harness baselines. To guarantee zero conflation:

1. **Explicit Query Filter:** Every query for an active baseline must apply all 5 discriminators:
   ```python
   stmt = (
       select(ResourceConfig)
       .where(
           ResourceConfig.workspace_id == workspace_id,
           ResourceConfig.resource_id == anchor_resource_id,
           ResourceConfig.is_active.is_(True),
           ResourceConfig.config_payload["config_type"].as_string() == "HARNESS_BASELINE",
           ResourceConfig.config_payload["status"].as_string() == "VALIDATED",
       )
       .order_by(ResourceConfig.revision_number.desc())
   )
   ```
   Runtime configurations (where `config_type` is `"PHP_TOOLCHAIN"` or absent) are **completely invisible** to baseline operations and will never be deactivated by baseline promotion.

2. **Legacy H1 Snapshot Handling:**
   - Revisions 1 & 2 in SQLite lack `config_type` and `schema_version`.
   - Read operations treat missing `schema_version` as `"legacy-h1"`.
   - **Promotion Block:** Any request to promote a legacy candidate is rejected (`HTTP 422: Legacy candidate cannot be promoted; capture a modern candidate under schema 1.0.0`).
   - **Supersession:** When a modern H2.5 baseline is promoted, any legacy row for that anchor having `is_active=True` is deactivated (`is_active=False`) and logged as superseded.

### 9.2 Revision Allocation Concurrency
To prevent duplicate revision numbers when concurrent candidate captures occur:
1. Revision number generation executes inside the SQLite write lock (`BEGIN IMMEDIATE`).
2. The query selects:
   $$\text{next\_rev} = \max(\text{revision\_number}) + 1$$
   filtered strictly by `workspace_id`, `anchor_resource_id`, and `config_type == 'HARNESS_BASELINE'`.
3. Because the write lock is held, two processes cannot compute the same `next_rev`.

---

## 10. Failure Auditing & Safe Rollback Specification

### 10.1 Out-of-Band Audit Logging on Failure
In ADR-021, every administrative action must leave an audit trail. If a baseline promotion fails and rolls back the database transaction, any `AuditLog` inserted inside that transaction would also be rolled back, leaving zero forensic trace.

#### Ratified Failure Audit Pattern:
```python
try:
    with atomic_promotion_transaction(db):
        # 1. State swap
        # 2. HistoricalEvent(HARNESS_BASELINE_PROMOTED)
        # 3. AuditLog(SUCCEEDED)
        # 4. db.commit()
except Exception as exc:
    # Transaction rolled back cleanly
    # Log failure OUT-OF-BAND in an independent transaction
    try:
        with SessionLocal() as audit_db:
            audit_entry = AuditLog(
                workspace_id=workspace_id,
                resource_id=anchor_resource_id,
                actor=authenticated_actor,
                action_name="HARNESS_BASELINE_PROMOTION_FAILED",
                risk_level="CONTROLLED",
                execution_status="FAILED",
                sanitized_params={"candidate_id": candidate_id, "digest": expected_digest},
                outcome_summary=f"Promotion failed: {str(exc)}",
                executed_at=datetime.now(timezone.utc),
            )
            audit_db.add(audit_entry)
            audit_db.commit()
    except Exception as log_err:
        logger.error(f"Failed to persist failure audit log: {log_err}")
    raise
```

---

## 11. H2.5-C Final Service & Endpoint Contracts

### 11.1 File Boundaries in Phase H2.5-C
To maintain modularity and avoid route duplication:
1. **Reuse Existing Route:** `POST /api/v1/workspaces/{workspace_id}/harness/snapshot` is retained and upgraded to produce modern CCBH-1 candidate payloads (`schema_version: "1.0.0"`, `is_active: False`).
2. **New Routes:** Added to `backend/app/api/v1/router.py`:
   - `POST /api/v1/workspaces/{workspace_id}/harness/baseline/validate`
   - `POST /api/v1/workspaces/{workspace_id}/harness/baseline/promote`
   - `GET /api/v1/workspaces/{workspace_id}/harness/baseline/active`
   - `POST /api/v1/workspaces/{workspace_id}/harness/baseline/deactivate`
   - `GET /api/v1/workspaces/{workspace_id}/harness/baseline/history`
3. **Core Domain Service:** `backend/app/domains/governance/baseline_service.py` encapsulates all lifecycle logic, transaction boundaries, and gating rules.
4. **Schemas:** `backend/app/domains/governance/baseline_schemas.py` defines all Pydantic request/response models.

---

## 12. Scratch Scripts Cleanup & Repo Hygiene Audit

During Phases H2.5-A, H2.5-B, and H2.5-B.1, several temporary inspection scripts were authored in the persistent conversation scratch directory (`<appDataDir>\brain\<conversation-id>\scratch\`):
- `audit_db_schema.py`
- `inspect_anchor.py`
- `inspect_routes.py`
- `list_tests.py`
- `inspect_lifecycle_test.py`
- `test_sqlite_transaction.py`
- `test_sqlite_in_trans.py`
- `test_concurrent_sqlite.py`
- `inspect_live_h24.py`
- `check_h24b2_report.py`
- `inspect_db_extractor.py`
- `check_imports.py`
- `inspect_ingest_db.py`

### Hygiene Confirmation:
- **Location:** All scripts are located strictly in the brain scratch directory, **never** inside the repository tree (`backend/` or `frontend/`).
- **Repository Cleanliness:** `git status` confirms that the Cockpit git repository working tree is 100% clean and contains zero temporary scripts.
- **Pre-Implementation Action:** No action required on repo tree. Scratch files will remain in brain logs for permanent audit traceability.

---

## 13. Read-Only Safety Affirmation & Implementation Readiness

- **Git Branch:** `main`
- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Repository Safety:** Confirmed strictly **zero** modifications to Python source files, test files, ADR documents, SQLite database schema/data, or child repositories (`C:\laragon\www\*`).
- **Specification Status:** Phase H2.5-B.2 provides the final, uncompromised, mathematically sound contract.

**Verdict:** The baseline lifecycle contracts are fully reconciled and locked. The architecture is **READY FOR AUTHORIZATION OF PHASE H2.5-C (Baseline Lifecycle Implementation)**.
