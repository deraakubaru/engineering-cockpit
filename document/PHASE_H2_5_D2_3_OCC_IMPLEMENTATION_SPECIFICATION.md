# Phase H2.5-D.2.3 — OCC Remediation Implementation Specification & Test Contract

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3  
**Mode:** STRICT READ-ONLY IMPLEMENTATION SPECIFICATION  
**Predecessors:** H2.5-D.2, H2.5-D.2.1, H2.5-D.2.2  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** READ-ONLY INSPECTION AND SPECIFICATION ONLY  
**Implementation Authorization:** NOT GRANTED  

---

## 1. Objective & Architectural Intent

This document provides the definitive, implementation-ready specification to remediate the confirmed **stale-validation race** in `promote_candidate_baseline()`.

### The Core Invariant
**The active baseline identity and approved evidence state verified during validation must remain strictly consistent until the promotion transaction commits.**

If the active baseline shifts, disappears, or if candidate identity/state mutates between validation and commit, the promotion transaction must abort immediately, roll back completely, and return `HTTP 409 Conflict`.

This phase is **specification only**. No source code, tests, database records, configuration, or existing documentation are modified.

---

## 2. Baseline Architecture & Confirmed Findings

The following facts are established by predecessor phases H2.5-D.2, D.2.1, and D.2.2 and form the immutable baseline for this specification:

1. **Physical Write Serialization:** SQLite `BEGIN IMMEDIATE` physically serializes all database write transactions.
2. **Intra-Process Serialization:** `_BASELINE_PROMOTION_LOCK = threading.Lock()` serializes promotion transactions within a single process.
3. **Lock Acquisition Gap:** Currently, the promotion mutex is acquired in Phase 2, *after* Phase 1 read-only validation completes.
4. **Stale Validation Race Window:** Two concurrent requests (either multi-process or interleaved asynchronous threads within the same worker) can both validate against Active Baseline Revision 1. If Request 1 promotes Revision 2, Request 2 subsequently acquires the write lock and blindly supersedes Revision 2 using its stale Phase 1 validation.
5. **Candidate Check Sufficiency Gap:** Inside Phase 3, candidate status is re-read from SQLite (`status == 'CANDIDATE'`), but candidate eligibility, active baseline identity, and evidence validity are not checked against the validation state.
6. **Single-Worker Topology Limitation:** `SingleWorkerLock` guards the web server lifespan, but does not provide a domain-service-level concurrency guarantee for non-web callers (CLI, automated workers, tests) or future multi-worker architectures.
7. **Physical Atomicity Proven:** Physical rollback and single-active-baseline invariants passed all D.2 stress tests.
8. **OCC Enforcement Unimplemented:** Compare-and-swap (CAS) validation against active baseline identity is currently absent.

---

## 3. Source Inspection & Contract Baseline

Detailed inspection of current codebase structures establishes the exact implementation touchpoints:

| Component | Source File & Location | Verified Current Behavior | Required Modification |
|---|---|---|---|
| **`promote_candidate_baseline`** | `backend/app/domains/governance/baseline_service.py` (lines 664–865) | Re-queries candidate status under lock, but deactivates whatever active baseline exists without checking revision or snapshot hash. | Inject Validation Snapshot capture and Phase 3 CAS assertions. |
| **`validate_candidate_baseline`** | `backend/app/domains/governance/baseline_service.py` (lines 538–660) | Queries active baseline revision and returns `active_baseline_revision`, but omits `active_baseline_id` and `active_baseline_snapshot_hash`. | Enrich return dictionary with active baseline ID and CCBH-1 snapshot hash. |
| **Exception Hierarchy** | `backend/app/domains/governance/baseline_service.py` (lines 49–75) | Contains `BaselineBusyError` and `BaselineGatingError`. Missing OCC conflict error type. | Define `BaselineConflictError` with structured conflict details. |
| **Failure Catalog** | `backend/app/domains/governance/baseline_service.py` (lines 63–75) | `FAILURE_ERROR_CATALOG` defines 10 error codes. Missing OCC codes. | Add `E_ACTIVE_BASELINE_SHIFTED`, `E_ACTIVE_BASELINE_APPEARED`, `E_ACTIVE_BASELINE_DISAPPEARED`, `E_CANDIDATE_MUTATED`. |
| **API Router Mapping** | `backend/app/api/v1/router.py` (lines 3249–3280) | Maps `BaselineBusyError` to 409, `BaselineGatingError` to 422, `ValueError` to 404. | Add handler for `BaselineConflictError` mapping to 409 with structured payload. |
| **Pydantic Schemas** | `backend/app/domains/governance/baseline_schemas.py` | `BaselineValidationResponse` has `active_baseline_revision: int \| None`. | Add `active_baseline_id: str \| None` and `active_baseline_snapshot_hash: str \| None`. |

---

## 4. Required OCC Contract Specification

### 4.1 Validation Snapshot (`ValidationSnapshot`)

Before entering Phase 2 mutex acquisition or Phase 3 write transactions, `promote_candidate_baseline()` must construct an immutable `ValidationSnapshot` derived from Phase 1 validation:

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class ValidationSnapshot:
    workspace_id: str
    anchor_resource_id: str
    candidate_id: str
    candidate_revision_number: int
    candidate_snapshot_hash: str
    active_baseline_id: str | None
    active_baseline_revision: int | None
    active_baseline_snapshot_hash: str | None
    expected_evidence_digest: str
    live_evidence_digest: str
    can_promote: bool
    evaluated_at: str
```

#### Field-by-Field Rationale:
- **`workspace_id` & `anchor_resource_id` (Mandatory):** Scope boundary. Prevents cross-workspace or cross-anchor configuration reuse.
- **`candidate_id` & `candidate_revision_number` (Mandatory):** Uniquely identifies the candidate resource configuration and its monotonic revision.
- **`candidate_snapshot_hash` (Mandatory):** Cryptographic CCBH-1 digest of candidate payload. Asserts candidate payload was not mutated between validation and commit.
- **`active_baseline_id` (Mandatory):** Specific ID of the active `ResourceConfig` at validation time (`None` if first baseline).
- **`active_baseline_revision` (Mandatory):** Monotonic revision number of the active baseline at validation time (`None` if first baseline).
- **`active_baseline_snapshot_hash` (Mandatory):** CCBH-1 digest of the active baseline at validation time. Asserts the active baseline's payload is identical.
- **`expected_evidence_digest` (Mandatory):** The operator-approved digest passed in the promotion request.
- **`live_evidence_digest` (Mandatory):** The live unified evidence digest audited during Phase 1.
- **`can_promote` (Mandatory):** Must be `True`; otherwise promotion aborts in Phase 1 before lock acquisition.
- **Excluded / Redundant Fields:** Individual findings arrays, raw telemetry, or scoped edge lists must NOT be embedded in the snapshot; their integrity is mathematically guaranteed by `live_evidence_digest` and `candidate_snapshot_hash`.

---

### 4.2 Active Baseline Compare-and-Swap (CAS)

Inside `atomic_promotion_transaction(db)` under SQLite `BEGIN IMMEDIATE`, the service executes:

```python
current_active = (
    db.query(ResourceConfig)
    .filter(
        ResourceConfig.workspace_id == snapshot.workspace_id,
        ResourceConfig.resource_id == snapshot.anchor_resource_id,
        ResourceConfig.is_active == True,
    )
    .first()
)
```

The service must evaluate the following four mutually exclusive cases:

```
                               ┌────────────────────────────────┐
                               │  Phase 3: Active Baseline CAS  │
                               └───────────────┬────────────────┘
                                               │
                       ┌───────────────────────┴───────────────────────┐
                       ▼                                               ▼
           [snapshot.active_id is NOT None]                [snapshot.active_id is None]
                       │                                               │
            ┌──────────┴──────────┐                         ┌──────────┴──────────┐
            ▼                     ▼                         ▼                     ▼
   [current_active is None] [current_active is NOT None] [current_active is None] [current_active is NOT None]
            │                     │                         │                     │
         Case D:               Case A/B:                 Case C1:              Case C2:
      Active Baseline      Compare ID, Rev, Hash       First Baseline         Active Baseline
        Disappeared               │                      Match Valid             Appeared
            │                     ├─ Match: Case A          │                     │
            ▼                     │         Proceed         ▼                     ▼
      OCC Conflict                ▼                      Proceed             OCC Conflict
       (HTTP 409)          Mismatch: Case B                                   (HTTP 409)
                             OCC Conflict
                              (HTTP 409)
```

#### Case A — Existing Active Baseline Unchanged (SUCCESS PATH)
- **Precondition:** `snapshot.active_baseline_id is not None`.
- **Evaluation:**
  1. `current_active is not None`.
  2. `current_active.id == snapshot.active_baseline_id`.
  3. `current_active.revision_number == snapshot.active_baseline_revision`.
  4. `(current_active.config_payload or {}).get("snapshot_hash") == snapshot.active_baseline_snapshot_hash`.
- **Action:** CAS passes. Proceed to atomic deactivation and promotion.

#### Case B — Existing Active Baseline Shifted (OCC CONFLICT)
- **Precondition:** `snapshot.active_baseline_id is not None`.
- **Evaluation:** `current_active is not None`, but `current_active.id != snapshot.active_baseline_id`, OR `current_active.revision_number != snapshot.active_baseline_revision`, OR payload snapshot hash has changed.
- **Action:**
  1. Abort promotion immediately.
  2. Transaction rolls back via context manager.
  3. Raise `BaselineConflictError(message, error_code="E_ACTIVE_BASELINE_SHIFTED", conflict_details=...)`.
  4. Out-of-band audit logger records failure with `E_ACTIVE_BASELINE_SHIFTED`.
  5. Zero supersession event, zero promotion event, zero deactivation.

#### Case C — First Baseline Promotion
- **Precondition:** `snapshot.active_baseline_id is None` (no baseline existed at validation time).
- **Evaluation:**
  - **Subcase C1 (Unchanged):** `current_active is None`. CAS passes. Candidate is promoted as Revision 1 with no superseded event.
  - **Subcase C2 (Active Baseline Appeared):** `current_active is not None`. Another baseline was activated in the interim.
    - **Action:** Abort promotion immediately. Raise `BaselineConflictError("An active baseline was registered after validation; candidate must be re-validated.", error_code="E_ACTIVE_BASELINE_APPEARED", conflict_details=...)`.

#### Case D — Active Baseline Disappeared (OCC CONFLICT)
- **Precondition:** `snapshot.active_baseline_id is not None`.
- **Evaluation:** `current_active is None` (the active baseline observed during validation was manually deactivated or removed).
- **Action:** Abort promotion immediately. Raise `BaselineConflictError("The active baseline observed during validation has disappeared; candidate must be re-validated.", error_code="E_ACTIVE_BASELINE_DISAPPEARED", conflict_details=...)`. Do NOT treat as an implicit first-baseline promotion.

---

### 4.3 Candidate Compare-and-Swap

Inside `atomic_promotion_transaction(db)` under SQLite `BEGIN IMMEDIATE`, before mutating any records:

```python
current_candidate = (
    db.query(ResourceConfig)
    .filter(
        ResourceConfig.id == snapshot.candidate_id,
        ResourceConfig.workspace_id == snapshot.workspace_id,
    )
    .first()
)
```

The service must verify all seven candidate invariants:
1. **Existence:** `current_candidate is not None`. If None -> `BaselineConflictError(E_CANDIDATE_NOT_FOUND)`.
2. **Anchor Invariant:** `current_candidate.resource_id == snapshot.anchor_resource_id`. If mismatch -> `BaselineConflictError(E_CANDIDATE_SCOPE_MUTATED)`.
3. **Inactive Invariant:** `current_candidate.is_active is False`. If True -> `BaselineConflictError(E_CANDIDATE_ALREADY_ACTIVE)`.
4. **Revision Invariant:** `current_candidate.revision_number == snapshot.candidate_revision_number`. If mismatch -> `BaselineConflictError(E_CANDIDATE_REVISION_MUTATED)`.
5. **Status Invariant:** `(current_candidate.config_payload or {}).get("status") == "CANDIDATE"`. If mismatch -> `BaselineConflictError(E_CANDIDATE_STATUS_MUTATED)`.
6. **Payload Integrity Invariant:** `(current_candidate.config_payload or {}).get("snapshot_hash") == snapshot.candidate_snapshot_hash`. If mismatch -> `BaselineConflictError(E_CANDIDATE_HASH_MUTATED)`.
7. **Config Type Invariant:** `(current_candidate.config_payload or {}).get("config_type") == "HARNESS_BASELINE"`.

Any failure of these checks fails closed, rolls back the transaction, and maps to `HTTP 409 Conflict`.

---

### 4.4 Evidence Digest & Cryptographic Binding Rules

The system handles several cryptographic digests. They must NOT be conflated:

| Digest Name | Origin & Representation | Equality Assertion Rules | Disallowed Cross-Comparisons |
|---|---|---|---|
| **`expected_evidence_digest`** | Operator-supplied SHA-256 in `BaselinePromoteRequest`. | Must equal `live_evidence_digest` and `candidate_evidence_digest`. | Never compare to `snapshot_hash` or `urn_set_digest`. |
| **`live_evidence_digest`** | Output of `audit_workspace_unified_drift()`. | Must equal `expected_evidence_digest` and `candidate_evidence_digest`. | Never compare to `snapshot_hash`. |
| **`candidate_evidence_digest`** | Stored in `candidate.config_payload["unified_evidence_digest"]`. | Must equal `live_evidence_digest`. | Never compare to `snapshot_hash`. |
| **`candidate_snapshot_hash`** | CCBH-1 hash of candidate preimage dictionary. | Must equal `compute_ccbh1_snapshot_hash(candidate.config_payload)`. | Never compare to evidence digests. |
| **`active_baseline_snapshot_hash`** | CCBH-1 hash of active baseline preimage dictionary. | Must equal active baseline's stored `snapshot_hash`. | Never compare to candidate hash or evidence digests. |
| **`evidence_digest_bound`** | Stored in `DriftAcceptanceRecord` and `EvidenceAcknowledgment`. | Must equal `live_evidence_digest`. | Never compare to CCBH-1 snapshot hashes. |
| **`urn_set_digest`** | 7-step SHA-256 digest of covered URN tuples. | Must equal `compute_urn_set_digest(covered_findings)`. | Never compare to evidence digests. |

---

### 4.5 Validation Re-Execution Decision Analysis

| Evaluation Dimension | Option A: Re-run Full Drift Audit under `BEGIN IMMEDIATE` | Option B: Pre-Lock Validation Snapshot + In-Transaction CAS (Recommended) |
|---|---|---|
| **SQLite Lock Duration** | **300ms – 2,500ms** (executes AST parsing, socket probes, filesystem traversal under write lock). | **< 5ms** (performs only indexed in-memory and SQLite queries). |
| **Concurrency Impact** | **Catastrophic.** Blocks all other database writers and contenders for seconds; triggers widespread `SQLITE_BUSY`. | **Optimal.** Database write reservation held strictly for atomic state swap. |
| **Contract Compliance** | Violates B2 Final Contract Lock Section 4.2 Rule 5: *"write lock is held strictly for database operations, never during filesystem AST parsing."* | **100% Compliant** with B2 Final Contract Lock and ADR-060. |
| **Epistemic Correctness** | Re-computes live state, but still suffers race if filesystem changes during commit. | Mathematically enforces that ground truth observed at validation has not shifted at commit. |
| **Deterministic Rollback** | Complex failure modes if external extractor fails under write lock. | Clean, fast rollback on any CAS mismatch. |

**Ratified Architecture Decision:** **Option B.** Live drift audit executes in Phase 1 without write locks. Phase 3 executes the strict Compare-And-Swap algorithm on the `ValidationSnapshot`.

---

## 5. Concurrency, Error Hierarchy & HTTP Mapping

### 5.1 Exception Class Definition

In `backend/app/domains/governance/baseline_service.py`:

```python
class BaselineConflictError(Exception):
    """
    Raised when active baseline or candidate state shifts between validation
    and promotion commit, violating Optimistic Concurrency Control (OCC).
    """
    def __init__(
        self,
        message: str,
        error_code: str = "E_ACTIVE_BASELINE_SHIFTED",
        conflict_details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.error_code = error_code
        self.conflict_details = conflict_details or {}
```

### 5.2 Failure Catalog Additions (`FAILURE_ERROR_CATALOG`)

```python
    "E_ACTIVE_BASELINE_SHIFTED": "Active baseline changed since validation; re-validation required.",
    "E_ACTIVE_BASELINE_APPEARED": "Active baseline registered concurrently when initial state had none.",
    "E_ACTIVE_BASELINE_DISAPPEARED": "Active baseline observed during validation was deactivated or removed.",
    "E_CANDIDATE_MUTATED": "Candidate baseline state, revision, or hash shifted since validation.",
    "E_CANDIDATE_SCOPE_MUTATED": "Candidate baseline workspace or anchor binding shifted since validation.",
```

### 5.3 Exception Taxonomy & HTTP Status Mapping

| Exception Class | Trigger Condition | HTTP Status | Response Error Code | Operator Action Required |
|---|---|---|---|---|
| **`BaselineConflictError`** | Active baseline shifted, appeared, disappeared, or candidate mutated (OCC CAS failure). | **409 Conflict** | `E_ACTIVE_BASELINE_SHIFTED` / `E_CANDIDATE_MUTATED` | **Re-validate candidate** against current active baseline. No automatic retry. |
| **`BaselineBusyError`** | SQLite write reservation lock timeout (15s) or mutex busy. | **409 Conflict** | `E_SQLITE_BUSY_TIMEOUT` | Transient contention; retry allowed with backoff. |
| **`BaselineGatingError`** | Unaccepted HIGH drift, confirmed CRITICAL drift, expired acceptance, digest mismatch. | **422 Unprocessable** | `E_GATING_CRITICAL_DRIFT`, `E_DIGEST_DESYNCHRONIZED`, etc. | Remediate drift or update drift acceptance records. |
| **`ValueError`** | Workspace or Candidate ID not found. | **404 Not Found** | `E_NOT_FOUND` | Verify requested resource IDs. |
| **`HTTPException(401/403)`** | Unauthenticated principal or missing `promote_candidate` permission. | **401 / 403** | Auth framework codes | Authenticate with operator token. |

### 5.4 Sanitized HTTP 409 Conflict Response Envelope

```json
{
  "detail": {
    "message": "Active baseline shifted from revision #1 to #2 during promotion; candidate must be re-validated.",
    "error_code": "E_ACTIVE_BASELINE_SHIFTED",
    "conflict_details": {
      "candidate_id": "c1a2b3c4-...",
      "validated_active_revision": 1,
      "current_active_revision": 2,
      "anchor_resource_id": "7b0502bf-...",
      "conflict_type": "BASELINE_SUPERSEDED_CONCURRENTLY"
    }
  }
}
```
*Note:* No secrets, raw ASTs, or internal database engine traces are exposed.

---

## 6. Complete Transaction & Service Lifecycle

The promotion lifecycle must strictly follow this 12-step execution pipeline:

```
Step  Phase      Action                                             Lock / Boundary
────  ─────────  ─────────────────────────────────────────────────  ───────────────────────────────
 1    Phase 1    validate_candidate_baseline()                      Read-only, NO LOCKS HELD
 2    Phase 1    Construct immutable ValidationSnapshot             In-memory
 3    Phase 2    Acquire _BASELINE_PROMOTION_LOCK.acquire(False)    Intra-process mutex
 4    Phase 3    atomic_promotion_transaction(db) context manager:  
                 ├─ Reset session: if db.in_transaction(): rollback
                 └─ conn.exec_driver_sql("BEGIN IMMEDIATE")         SQLite RESERVED lock acquired
 5    Phase 3    Candidate CAS: Re-query candidate by ID;           Under SQLite write lock
                 Assert exists, inactive, status=CANDIDATE, hash    
 6    Phase 3    Active Baseline CAS: Re-query active baseline;     Under SQLite write lock
                 Assert Case A/C1 match; reject Case B/C2/D         
 7    Phase 3    Verify digest & acceptance bindings                Under SQLite write lock
 8    Phase 3    Deactivate old active baseline (is_active=False)   Staged in transaction
 9    Phase 3    Activate candidate (is_active=True, VALIDATED)     Staged in transaction
 10   Phase 3    Insert HistoricalEvents (SUPERSEDED, PROMOTED)     Staged in transaction
 11   Phase 3    Insert AuditLog (HARNESS_BASELINE_PROMOTED)        Staged in transaction
 12   Phase 3    db.commit() -> Closes transaction & DBAPI lock;    SQLite write lock released
                 finally: _BASELINE_PROMOTION_LOCK.release()        Mutex released
```

### Rollback & Failure Guarantees
- If any CAS assertion in Steps 5, 6, or 7 fails, `BaselineConflictError` is raised.
- `atomic_promotion_transaction` executes `db.rollback()` in its `finally` block before the error propagates.
- The `except Exception` handler in `promote_candidate_baseline` calls `log_promotion_failure_out_of_band()` in an isolated session, logging `E_ACTIVE_BASELINE_SHIFTED`.
- `_BASELINE_PROMOTION_LOCK.release()` is guaranteed by outer `finally`.
- Zero candidate records are activated, zero active records are deactivated, and zero promotion events persist.

---

## 7. Required Test Contract Matrix (OCC-01 through OCC-15)

The future implementation must satisfy the following 15-test verification contract:

| Test ID | Test Scenario | Preconditions | Synchronization & Execution Model | Expected Result & Error Code | Postcondition Verification |
|---|---|---|---|---|---|
| **OCC-01** | Sequential baseline promotion | Revision 1 active; Candidate Revision 2 validated. | Single thread; baseline unchanged. | Promotion succeeds (`HTTP 200`). | Rev 1 deactivated; Rev 2 active; single active baseline verified. |
| **OCC-02** | Same-process interleaved thread race | Rev 1 active; Candidate A & B validated against Rev 1. | 2 threads in same process; Thread 1 promotes; Thread 2 enters Phase 3. | Thread 1 succeeds; Thread 2 fails with `BaselineConflictError` (`E_ACTIVE_BASELINE_SHIFTED`). | Rev 2 active; Candidate B remains `CANDIDATE` and inactive; exactly 1 active baseline. |
| **OCC-03** | Multi-process same-anchor race | Rev 1 active; Candidate A & B validated against Rev 1. | 2 OS processes; synchronized on `mp.Barrier(2)` before `BEGIN IMMEDIATE`. | Process 1 promotes; Process 2 fails with `BaselineConflictError` (`E_ACTIVE_BASELINE_SHIFTED`). | Rev 2 active; Candidate B remains inactive; exactly 1 active baseline. |
| **OCC-04** | First-baseline race | No active baseline; Candidate 1 & 2 validated. | 2 OS processes; synchronized on `mp.Barrier(2)`. | Process 1 promotes as Rev 1; Process 2 fails with `BaselineConflictError` (`E_ACTIVE_BASELINE_APPEARED`). | Candidate 1 is Rev 1 active; Candidate 2 remains `CANDIDATE` inactive. |
| **OCC-05** | Active baseline disappearance | Rev 1 active; Candidate 2 validated against Rev 1. | Between validation and lock, Rev 1 is deactivated out-of-band. | Promotion fails with `BaselineConflictError` (`E_ACTIVE_BASELINE_DISAPPEARED`). | Candidate 2 remains inactive; zero active baselines. |
| **OCC-06** | Candidate status mutation | Candidate validated in `CANDIDATE` status. | Between validation and lock, candidate status is changed to `INVALIDATED`. | Promotion fails with `BaselineConflictError` (`E_CANDIDATE_MUTATED`). | Candidate remains invalidated; active baseline untouched. |
| **OCC-07** | Candidate payload mutation | Candidate validated with hash $H_1$. | Between validation and lock, candidate payload hash altered to $H_2$. | Promotion fails with `BaselineConflictError` (`E_CANDIDATE_MUTATED`). | Rollback; active baseline untouched. |
| **OCC-08** | Candidate scope mutation | Candidate validated for anchor $A_1$. | Between validation and lock, candidate `resource_id` altered to $A_2$. | Promotion fails with `BaselineConflictError` (`E_CANDIDATE_SCOPE_MUTATED`). | Rollback; anchor $A_1$ untouched. |
| **OCC-09** | Expected evidence digest mismatch | Live evidence digest is $D_{\text{live}}$. | Operator supplies $D_{\text{expected}} \neq D_{\text{live}}$. | Fails in Phase 1 with `BaselineGatingError` (`E_DIGEST_DESYNCHRONIZED`, `HTTP 422`). | Zero lock acquisition; zero DB mutation. |
| **OCC-10** | Acceptance record binding mismatch | Live evidence digest is $D_1$. | Drift acceptance record has `evidence_digest_bound = D_2`. | Fails in Phase 1 with `BaselineGatingError` (`E_DIGEST_DESYNCHRONIZED`, `HTTP 422`). | Zero lock acquisition; zero DB mutation. |
| **OCC-11** | OCC rollback verification | Rev 1 active; Candidate 2 validated. | Force OCC failure inside Phase 3. | `BaselineConflictError` raised; `db.rollback()` executed. | Rev 1 remains active; Candidate 2 remains inactive; zero events committed. |
| **OCC-12** | Recovery after OCC conflict | OCC conflict encountered on Candidate B (from OCC-02). | Submit fresh validation of Candidate B against newly active Rev 2. | Fresh promotion succeeds cleanly (`HTTP 200`). | Rev 2 superseded; Candidate B promoted to Rev 3; exactly 1 active baseline. |
| **OCC-13** | Existing SQLite lock contention | Rev 1 active; Candidate 2 validated. | External process holds `BEGIN EXCLUSIVE` for 3s; contender timeout 0.2s. | Contender times out and raises `BaselineBusyError` (`HTTP 409`), NOT `BaselineConflictError`. | Clean separation between busy contention and OCC conflict. |
| **OCC-14** | Lifecycle regression suite | Pristine lifecycle state. | Execute complete existing test suite (`test_phase_h2_5_baseline_lifecycle.py`). | 100% PASS across all existing validation, promotion, deactivation, and history tests. | Zero regression of existing functionality. |
| **OCC-15** | Session ownership boundary verification | Caller session has uncommitted dirty objects (`db.add(DirtyModel())`). | Caller invokes `promote_candidate_baseline(db)`. | Documented fail-fast check: service detects pending uncommitted writes and raises `ValueError("Session has pending uncommitted writes")`. | Caller mutations are NOT silently discarded. |

---

## 8. Deployment and Repository Abstraction Boundary (ADR-056 Alignment)

The OCC contract specified here is deliberately decoupled from host-specific process assumptions:

1. **Independent of `SingleWorkerLock`:**  
   Because the Compare-and-Swap assertions operate directly on database rows within the write transaction, the OCC guarantee holds true across multi-worker, multi-node, or distributed process topologies.
2. **Independent of In-Memory Mutex:**  
   The in-process mutex `_BASELINE_PROMOTION_LOCK` acts purely as a fast local optimization to prevent thread churn on SQLite write locks. The fundamental correctness of OCC is enforced by the database transaction CAS.
3. **PostgreSQL Migration Path (ADR-056 Phase 6):**  
   When migrating from SQLite to PostgreSQL:
   - `conn.exec_driver_sql("BEGIN IMMEDIATE")` is replaced with row-level locking:  
     `SELECT id, revision_number, config_payload FROM resource_configs WHERE workspace_id = :ws AND resource_id = :anchor AND is_active = True FOR UPDATE`
   - The CAS logic (Case A, B, C, D) remains 100% identical and directly portable.

---

## 9. Scope Boundaries and Non-Goals

### Allowed in Future Remediation:
- Adding `BaselineConflictError` and updating failure catalogs.
- Enriching `validate_candidate_baseline` return dictionary with active baseline ID and CCBH-1 hash.
- Updating `promote_candidate_baseline` with `ValidationSnapshot` and Phase 3 CAS logic.
- Adding HTTP 409 exception handling in `router.py`.
- Implementing test suite `OCC-01` through `OCC-15` in an isolated test file.

### Prohibited (Out of Scope):
- Altering SQLite database schemas, creating new tables, or generating migrations.
- Modifying CCBH-1 canonical hashing algorithms or preimage structures.
- Altering Domain A/B/C/D telemetry extractors or unified classifier logic.
- Altering authentication middleware, token rotation, or CORS allowlists.
- Modifying persistent data in `.cockpit_data/cockpit.sqlite3`.
- Performing Phase D.3 real candidate capture.

---

## 10. Bounded Implementation File Allowlist

The future remediation implementation must be strictly confined to the following four production files:

1. `backend/app/domains/governance/baseline_service.py`
   - Define `BaselineConflictError`.
   - Update `FAILURE_ERROR_CATALOG` with OCC error codes.
   - Update `validate_candidate_baseline()` to populate active baseline ID and CCBH-1 hash.
   - Update `promote_candidate_baseline()` with `ValidationSnapshot` capture and Phase 3 CAS compare-and-swap logic.
   - Fix cosmetic static timeout string (`15000ms`) to dynamically interpolate or use generic wording.
2. `backend/app/domains/governance/baseline_schemas.py`
   - Enrich `BaselineValidationResponse` with `active_baseline_id: str | None` and `active_baseline_snapshot_hash: str | None`.
3. `backend/app/api/v1/router.py`
   - Add `except BaselineConflictError as exc:` in `promote_candidate_baseline_endpoint()` returning `HTTP 409 Conflict`.
4. `backend/tests/test_phase_h2_5_occ_remediation.py` (New isolated test file)
   - Implement tests `OCC-01` through `OCC-15`.

---

## 11. Final Gate Decision

### **Gate Decision: `SPECIFICATION READY`**

### Summary of Status:
- **Phase H2.5-D.2 Status:** Remains **`CONDITIONALLY VERIFIED`**.
- **Phase H2.5-D.2.2 Status:** OCC contract reconciliation is **`ACCEPTED & LOCKED`**.
- **Phase H2.5-D.2.3 Status:** OCC implementation specification and test contract are **`SPECIFICATION READY`**.
- **OCC Implementation:** **NOT YET IMPLEMENTED** (Strict read-only constraints respected; zero code changes made).
- **Phase H2.5-D.3 Status:** Strictly on **`HOLD`**.

---
*Report certified by Antigravity Autonomous Harness Governance Specification Authority.*
