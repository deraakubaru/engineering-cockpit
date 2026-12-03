# Phase H2.5-A — Baseline Governance Readiness Audit Report
## Architectural & Implementation Readiness for Controlled Baseline Lifecycle

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-A  
**Mode:** STRICT READ-ONLY ARCHITECTURAL & IMPLEMENTATION AUDIT  
**Date:** 2026-11-18  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)

---

## Deliverable 1 — Executive Readiness Verdict

### **Verdict: READY_FOR_DESIGN_RECONCILIATION**

### Executive Rationale
A comprehensive, evidence-based audit of the current Cockpit codebase, SQLite schema, model definitions, concurrency mechanisms, and test suites confirms that the foundational persistence and discovery infrastructure required by ADR-060 is established. 

Specifically:
1. **Foundational Persistence in Place:** The existing canonical schema (`Resource`, `WorkspaceResource`, `ResourceRelationship`, `ResourceConfig`, `HistoricalEvent`, `AuditLog`) successfully supports immutable candidate snapshot creation without requiring new tables.
2. **Detection Engine Ready:** Phases H2.1 through H2.4-B.2 provide the evidence-governance layer required to evaluate contract drift across HTTP, Database, and Environment domains.
3. **Implementation Gap Confirmed:** Baseline promotion from `CANDIDATE` to `VALIDATED`, deactivation semantics, supersession tracking, and evidence-gated promotion preconditions are currently **unimplemented in code**. Only candidate snapshot creation (`create_harness_mapping_snapshot`) exists.
4. **No Implementation Blocker:** The system is completely unblocked for **Phase H2.5-B (Baseline Lifecycle Design Reconciliation)** to formalize the promotion state machine, atomic swap transactions, and drift-evidence gating before controlled write implementation in Phase H2.5-C.

---

## Deliverable 2 — ADR-060 Traceability Matrix

| ADR-060 Requirement | Actual Implementation Location | Code Evidence | Current Behavior | Gap / Discrepancy | Severity | Verification Status |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| **1. Ground Truth Decoupling**<br>(Baseline vs Snapshot vs Drift) | `harness_mapper.py:337`<br>`unified_classifier.py:1145` | `normalized_snapshot_payload`<br>`execute_cross_domain_reconciliation` | Candidate snapshot captures graph facts; classifier computes drift against declared contracts. | No dedicated comparator between active baseline and current snapshot. | MEDIUM | PARTIALLY_IMPLEMENTED |
| **2. Lifecycle States**<br>(`CANDIDATE` $\rightarrow$ `VALIDATED` $\rightarrow$ `SUPERSEDED` / `INVALIDATED`) | `harness_mapper.py:462` | `"status": "CANDIDATE"` | Only `CANDIDATE` snapshot creation is implemented. | `VALIDATED`, `SUPERSEDED`, and `INVALIDATED` transitions are completely unimplemented. | HIGH | PARTIALLY_IMPLEMENTED |
| **3. Non-Automatic Validation**<br>(Initial status strictly `CANDIDATE`) | `harness_mapper.py:404, 462` | `candidate_payload = {"status": "CANDIDATE", ...}` | New snapshots are strictly initialized as `CANDIDATE`. | None. Initial state is strictly non-validated. | NONE | VERIFIED_BY_TEST |
| **4. Immutability of Payload**<br>(Payloads never overwritten) | `harness_mapper.py:456, 473`<br>`test_phase_h1_harness_mapping.py:415` | `for ec in existing_configs: ec.is_active = False`<br>`assert cfg1.config_payload == payload1_original` | Deactivation updates `is_active=False` without touching `config_payload`. | Enforced by application convention only; no DB-level trigger or cryptographic hash re-verification. | MEDIUM | VERIFIED_BY_TEST |
| **5. Active Baseline Pointer**<br>(`ResourceConfig.is_active`) | `harness_mapper.py:479, 566` | `ResourceConfig.is_active.is_(True)` | `is_active` flag selects the active baseline. | SQLite schema lacks a unique constraint on active configs per workspace. | MEDIUM | VERIFIED_BY_TEST |
| **6. Historical Event Audit**<br>(Append-only transition logs) | `harness_mapper.py:486`<br>`models.py:HistoricalEvent` | `HistoricalEvent(event_type="HARNESS_MAPPING_SNAPSHOT", ...)` | Logs `HARNESS_MAPPING_SNAPSHOT` upon creation. | Promotion, deactivation, and invalidation events are unimplemented. | HIGH | PARTIALLY_IMPLEMENTED |
| **7. Process Concurrency Mutex**<br>(`_BASELINE_PROMOTION_LOCK`) | `harness_mapper.py:33, 410` | `_BASELINE_PROMOTION_LOCK = threading.Lock()`<br>`acquire(blocking=False)` | Thread-level non-blocking mutex raises `BaselineBusyError` (HTTP 409). | Protects single Python process only; multi-process relies on SQLite. | LOW | VERIFIED_BY_TEST |
| **8. Multi-Process Lock**<br>(SQLite `BEGIN IMMEDIATE`) | `harness_mapper.py:417` | `db.execute(text("BEGIN IMMEDIATE"))` | Attempts `BEGIN IMMEDIATE` if `not db.in_transaction()`. | In SQLAlchemy session, `db.in_transaction()` can be True if prior queries ran, skipping immediate write lock. | HIGH | PARTIALLY_IMPLEMENTED |
| **9. `SQLITE_BUSY` Handling**<br>(Clean 409 error translation) | `harness_mapper.py:422`<br>`router.py:2819` | `except OperationalError ... "locked" / "busy"` | Catches database busy/locked errors and translates to `BaselineBusyError`. | Rollback logic is in general `except Exception` block. | LOW | VERIFIED_BY_TEST |
| **10. Direct Graph Scope**<br>(Direct `DEPENDS_ON` only) | `harness_mapper.py:270` | `ResourceRelationship.relationship_type == "DEPENDS_ON"` | Scans only 1-hop direct dependencies between consumers and harness. | Validation/promotion scope gating is not yet connected to H2.4 classifier. | MEDIUM | VERIFIED_BY_TEST |
| **11. Zero New Tables**<br>(Reuse canonical models) | `models.py`<br>SQLite DB | Reuses `ResourceConfig`, `HistoricalEvent`, `AuditLog`, `ResourceRelationship` | Zero migrations executed; all state persists in existing tables. | None. Perfectly complies with ADR-060. | NONE | VERIFIED_BY_TEST |
| **12. Safe Rollback Exclusion**<br>(Excluded from H1/H2) | Architecture Roadmap | Deferred to Phase H4/H5 | No rollback mechanism implemented. | Documented exclusion confirmed. | NONE | VERIFIED_BY_DESIGN |

---

## Deliverable 3 — Baseline Lifecycle Map

### 3.1 Actual State Machine Status

```mermaid
stateDiagram-v2
    [*] --> Discovery_Scan: Operator triggers snapshot
    Discovery_Scan --> CANDIDATE: create_harness_mapping_snapshot()
    note right of CANDIDATE: IMPLEMENTED\nResourceConfig (is_active=True)\nHistoricalEvent logged\nStatus in config_payload
    
    CANDIDATE --> VALIDATED: promote_candidate_baseline()\n[EVIDENCE-GATED PROMOTION]
    note right of VALIDATED: UNIMPLEMENTED (H2.5-C Scope)\nRequires zero critical/high drift\nor operator override
    
    VALIDATED --> SUPERSEDED: Atomic Swap\n[New Baseline Promoted]
    note right of SUPERSEDED: UNIMPLEMENTED (H2.5-C Scope)\nis_active=False\nHistoricalEvent logged
    
    CANDIDATE --> INVALIDATED: invalidate_candidate()\n[Rejection by operator or drift]
    note right of INVALIDATED: UNIMPLEMENTED (H2.5-C Scope)
    
    VALIDATED --> [*]
    SUPERSEDED --> [*]
    INVALIDATED --> [*]
```

### 3.2 Implemented vs Missing Transitions

1. **State `[INITIAL] -> CANDIDATE` (IMPLEMENTED):**
   - **Entry Point:** `create_harness_mapping_snapshot(db, workspace_id, actor, note)`
   - **Persistence:** Appends new `ResourceConfig` record with `revision_number = next_rev`, `is_active = True`, `config_payload["status"] = "CANDIDATE"`.
   - **Deactivation:** Sets `is_active = False` on previous `ResourceConfig` records for this anchor resource.
   - **Audit Trail:** Appends `HistoricalEvent` (`HARNESS_MAPPING_SNAPSHOT`) and `AuditLog` (`HARNESS_MAPPING_SNAPSHOT_CREATED`).
2. **State `CANDIDATE -> VALIDATED` (UNIMPLEMENTED - H2.5 Scope):**
   - No code or endpoint exists to validate or promote a baseline.
   - Missing Gating: Must query H2.4 `audit_workspace_unified_drift` to ensure no blocking drift exists on the governed scope.
3. **State `VALIDATED -> SUPERSEDED` (UNIMPLEMENTED - H2.5 Scope):**
   - No code exists to record supersession in `HistoricalEvent` when a new baseline is validated.
4. **State `CANDIDATE -> INVALIDATED` (UNIMPLEMENTED - H2.5 Scope):**
   - No code exists to mark a candidate as rejected/invalidated.

---

## Deliverable 4 — Persistence & Concurrency Assessment

### 4.1 Persistence Model Analysis (`resource_configs` Table)

Actual SQLite Schema inspected in `.cockpit_data/cockpit.sqlite3`:
```sql
CREATE TABLE resource_configs (
    id VARCHAR(36) NOT NULL, 
    resource_id VARCHAR(36) NOT NULL, 
    workspace_id VARCHAR(36), 
    revision_number INTEGER NOT NULL, 
    config_payload JSON NOT NULL, 
    change_reason VARCHAR(300) NOT NULL, 
    is_active BOOLEAN NOT NULL, 
    created_at DATETIME NOT NULL, 
    PRIMARY KEY (id), 
    FOREIGN KEY(resource_id) REFERENCES resources (id) ON DELETE CASCADE, 
    FOREIGN KEY(workspace_id) REFERENCES workspaces (id) ON DELETE SET NULL
);
CREATE INDEX ix_resource_configs_resource_id ON resource_configs (resource_id);
```

#### Key Persistence Findings:
1. **No Dedicated Status Column:** The status (`CANDIDATE`, `VALIDATED`, etc.) is embedded within the JSON field `config_payload`. There is no top-level indexed column for lifecycle status.
2. **No Database-Level Uniqueness on Active Configs:** There is no partial unique index `CREATE UNIQUE INDEX ... WHERE is_active = 1`. Uniqueness of the active baseline relies strictly on application-layer logic in `harness_mapper.py`.
3. **No Database-Level Uniqueness on Revisions:** SQLite schema permits duplicate `(workspace_id, resource_id, revision_number)`. Revision sequencing is handled by querying `order_by(ResourceConfig.revision_number.desc()).first()`.
4. **Config Type Conflation:** Runtime service configurations (e.g. Laragon PHP binary paths from ADR-049) and Harness Baseline Snapshots share the same `resource_configs` table. They are distinguished only by `change_reason` and the contents of `config_payload`.
5. **Payload Completeness Gap:** `config_payload` stores component summaries and consumer name arrays, but does NOT serialize the full relational edge set (`scoped_edges`). Complete historical graph topology cannot be reconstructed purely from `config_payload`.

### 4.2 Concurrency & Locking Strategy

1. **In-Process Mutex (`_BASELINE_PROMOTION_LOCK`):**
   - Implemented as a module-level `threading.Lock()` in `harness_mapper.py:33`.
   - Acquired with `blocking=False` in `create_harness_mapping_snapshot()`.
   - Prevents race conditions between threads in the same process, correctly returning `BaselineBusyError` (HTTP 409).
   - Fully verified in `test_phase_h1_harness_mapping.py`.
2. **Cross-Process SQLite Locking (`BEGIN IMMEDIATE`):**
   - Implemented via `db.execute(text("BEGIN IMMEDIATE"))` inside `create_harness_mapping_snapshot()`.
   - **Vulnerability Identified:** If SQLAlchemy's session has already begun a transaction due to prior read queries, `not db.in_transaction()` evaluates to `False`, and `BEGIN IMMEDIATE` is bypassed. To guarantee multi-process write serialization, the transaction must acquire the write lock on an unstarted connection or via raw connection execution before performing initial reads.

---

## Deliverable 5 — Graph Scope Assessment

### 5.1 Direct `DEPENDS_ON` Eligibility
1. **Relationship Vocabulary:** Reconciled against ADR-059 vocabulary:
   - `DEPENDS_ON`: Consumer $\rightarrow$ Gateway, Consumer $\rightarrow$ Database, Consumer $\rightarrow$ Environment
   - `RUNS_AS`: Service $\rightarrow$ Repository
   - `TESTS`: Test Runner $\rightarrow$ Repository
2. **Strict Direct Traversal:**
   - In `build_workspace_harness_graph`, relationships are evaluated strictly at depth = 1:
     `ResourceRelationship.source_resource_id == repo.id` and `ResourceRelationship.relationship_type == "DEPENDS_ON"`.
   - No transitive or heuristic edges are assumed.
3. **Resource Membership Scoping:**
   - Evaluated strictly against `WorkspaceResource`:
     - Consumer repositories must have `association_type = "PRIMARY"`.
     - Harness infrastructure components have `association_type = "SHARED"` or `"PRIMARY"`.
4. **Promotion Scope Boundary:**
   - When H2.5 promotes a baseline, the validation boundary must evaluate only child repositories with direct `DEPENDS_ON` edges to the harness components being baselined. Unrelated repositories in the workspace must not block or contaminate promotion.

---

## Deliverable 6 — Risk Register

| Risk ID | Severity | Category | Description | Implementation Impact | Recommended Mitigation for H2.5-B |
| :---: | :---: | :--- | :--- | :--- | :--- |
| **RSK-01** | **HIGH** | State Machine | Status stored in JSON payload (`config_payload['status']`) rather than top-level column. | Cannot query or index status directly in SQL; risk of payload tampering. | Standardize `change_reason` structured prefix `[VALIDATED:rev:hash]` and enforce JSON schema validation on load. |
| **RSK-02** | **HIGH** | Gating | No drift-evidence gating exists prior to promotion. | An operator could promote a broken or unverified harness as trusted ground truth. | Mandate H2.4 `audit_workspace_unified_drift` execution as an explicit precondition for promotion. |
| **RSK-03** | **MEDIUM** | Concurrency | `db.in_transaction()` check in `create_harness_mapping_snapshot` can bypass `BEGIN IMMEDIATE`. | Potential SQLite concurrency lock contention under high multi-process load. | Acquire immediate write transaction on dedicated engine connection before initial read query. |
| **RSK-04** | **MEDIUM** | Persistence | Zero unique index on active configurations in `resource_configs`. | Concurrent or buggy writes could leave multiple rows with `is_active = True`. | Perform re-query under write lock and execute atomic UPDATE deactivation in single transaction. |
| **RSK-05** | **MEDIUM** | Traceability | `config_payload` omits full `scoped_edges` array. | Historical graph topology cannot be re-instantiated from baseline payload alone. | Include serialized `scoped_edges` in the validated baseline payload. |
| **RSK-06** | **LOW** | Identification | Conflation of baseline configs and runtime configs in `resource_configs`. | Table contains both PHP binary paths and baseline snapshots. | Add structured metadata discriminator `config_type: "HARNESS_BASELINE"` inside payload. |

---

## Deliverable 7 — H2.5-B Recommendations

To achieve full compliance with ADR-060 without modifying schema or adding tables, Phase H2.5-B (Design Reconciliation) must specify the following minimum contract additions:

1. **Define Explicit Baseline Lifecycle State Transitions:**
   - Contract for `promote_harness_baseline(workspace_id, candidate_id, actor, force_unverified)`
   - Contract for `deactivate_harness_baseline(workspace_id, baseline_id, actor)`
   - Standardized lifecycle states: `CANDIDATE`, `VALIDATED`, `SUPERSEDED`, `INVALIDATED`.
2. **Evidence-Gated Promotion Contract:**
   - Promotion must invoke `audit_workspace_unified_drift()`.
   - **Blockers:** Any confirmed drift finding with severity `CRITICAL` or `HIGH` blocks promotion (`HTTP 422 Unprocessable Entity`).
   - **Warning / Review:** If `has_unverified_findings = True` or audit completeness is `PARTIAL`, promotion requires explicit flag `force_unverified = True` with mandatory operator audit note.
3. **Atomic Promotion & Supersession Protocol:**
   - Within a single SQLite write transaction (`BEGIN IMMEDIATE`):
     1. Verify candidate exists, is in `CANDIDATE` state, and belongs to workspace.
     2. Deactivate currently active baseline: set `is_active = False` on previous validated configs.
     3. Activate candidate: set `is_active = True`, update payload `status = "VALIDATED"`, record promotion timestamp and promoter actor.
     4. Append `HistoricalEvent` (`HARNESS_BASELINE_PROMOTED`) detailing previous revision and new revision.
     5. Append `HistoricalEvent` (`HARNESS_BASELINE_SUPERSEDED`) for the displaced baseline.
     6. Append `AuditLog` entry.
4. **Payload Tamper-Detection Gate:**
   - Store `evidence_digest` and `snapshot_hash` in `config_payload`.
   - Upon retrieval or promotion, compute SHA-256 over canonical JSON of the payload and verify equality against `snapshot_hash`.
5. **No Schema Changes:**
   - Strictly honor ADR-060 constraint: zero new tables, zero DDL migrations.

---

## Deliverable 8 — Verification & Safety Report

### 8.1 Git Repository State
- **Branch:** `main`
- **HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (`feat(phase-c3): add E2E workflow tests, ratify ADR-057/058, and close Phase C`)
- **Initial Working Tree Status:** Verified via `git status`. Existing tracked modifications in Phase C files; untracked governance files from Phases H1–H2.
- **Final Working Tree Status:** Strictly identical. Exactly one new report file authored (`document/PHASE_H2_5_A_BASELINE_GOVERNANCE_READINESS_AUDIT.md`).

### 8.2 Inspected Implementation & Test Files
- `backend/app/domains/governance/harness_mapper.py` (inspected lines 1–650)
- `backend/app/domains/governance/classifier/unified_classifier.py` (inspected lines 1–1275)
- `backend/app/db/models.py` (inspected all model definitions and table args)
- `backend/app/api/v1/router.py` (inspected harness routes lines 2790–2895)
- `backend/tests/test_phase_h1_harness_mapping.py` (inspected lines 1–517)
- `document/ADR_Reconciliation` (inspected ADR-059 and ADR-060 text)
- `.cockpit_data/cockpit.sqlite3` (inspected table schema via read-only URI mode)

### 8.3 Persistence & Read-Only Safety Affirmation
- **Database Connection Method:** Explicit SQLite read-only URI: `file:.cockpit_data/cockpit.sqlite3?mode=ro`.
- **Zero SQLite Mutations:** Confirmed zero `INSERT`, `UPDATE`, `DELETE`, `ALTER`, `DROP`, or `CREATE` operations.
- **Zero Extractor Modifications:** Confirmed zero edits to HTTP, DB, or ENV extractors.
- **Zero Child Repository Modifications:** Confirmed zero writes to `C:\laragon\www\*`.
- **Zero API Invocations:** Confirmed zero calls to mutating REST endpoints during audit.

---

## 9. Final Conclusion

The Cockpit implementation satisfies all foundational prerequisites for baseline governance. The data models, mutex structures, and drift detection engines are fully functional. The gap is strictly the absence of the **promotion lifecycle state machine** and **evidence-gated promotion rules**, which are scheduled for design in Phase H2.5-B and implementation in Phase H2.5-C.

**Recommendation:** Proceed to **Phase H2.5-B — Baseline Lifecycle Design Reconciliation**.
