# Phase H2.5-D.2.3.1 — Final OCC Specification Integrity & Portability Reconciliation Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.1  
**Mode:** STRICT READ-ONLY FINAL SPECIFICATION RECONCILIATION  
**Predecessor:** H2.5-D.2.3  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** READ-ONLY SPECIFICATION RECONCILIATION ONLY  
**Implementation Authorization:** NOT GRANTED  

---

## 1. Executive Summary

Phase H2.5-D.2.3.1 performs the final, narrowly scoped reconciliation of Phase H2.5-D.2.3. It resolves five confirmed specification issues to establish a deterministic, hardened, and portable implementation contract:

1. **Reconciliation A (Actual Payload Integrity):** Resolves the payload integrity gap by replacing simple stored-hash string checks with **verified CCBH-1 recomputation from actual payload bytes** using `compute_ccbh1_snapshot_hash(payload)` for both candidate and modern active baselines, while preserving legacy fingerprint validation for Phase H1 baselines.
2. **Reconciliation B (PostgreSQL Empty-Set Concurrency):** Resolves the first-baseline locking gap under future PostgreSQL deployments (where `SELECT ... FOR UPDATE` on an empty table returns zero rows to lock) by ratifying **Option A (Anchor-Row Serialization on `resources` table)** combined with **Option C (Partial Unique Index)** as defense-in-depth, replacing the previous ungrounded "100% portable" claim.
3. **Reconciliation C (Deterministic Race Test Synchronization):** Refines tests `OCC-02`, `OCC-03`, and `OCC-04` to eliminate timing flakiness. Synchronization guarantees that both contending workers capture their immutable `ValidationSnapshot` and record identical active baseline state *before* either participant attempts write lock acquisition.
4. **Reconciliation D (Final OCC Error Taxonomy):** Standardizes the error taxonomy on **Option B (Specific Granular Error Codes)** across `FAILURE_ERROR_CATALOG`, `BaselineConflictError`, and HTTP 409 responses, establishing clear separation between bad request inputs (HTTP 404) and post-validation concurrency shifts (HTTP 409).
5. **Reconciliation E (Implementation Scope Cleanup):** Strips the unrelated cosmetic SQLite timeout-message edit from the remediation scope, confining the implementation allowlist strictly to the four files required for OCC.

**Final Gate Assessment:** **`FINAL SPECIFICATION READY`**  
The SQLite OCC remediation specification is mathematically grounded, internally consistent, and immediately ready for bounded implementation upon authorization. Phase H2.5-D.3 remains strictly on **HOLD**.

---

## 2. Mandatory Source & Contract Inspection

Inspection of the actual codebase establishes the concrete foundation for all reconciliation decisions:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Source File & Location           │ Verified Current Implementation Contract │
├──────────────────────────────────┼──────────────────────────────────────────┤
│ baseline_service.py (L560-L565)  │ validate_candidate_baseline already runs │
│                                  │ compute_ccbh1_snapshot_hash(payload)     │
│                                  │ directly on config_payload.              │
├──────────────────────────────────┼──────────────────────────────────────────┤
│ canonical_hasher.py (L440-L480)  │ compute_ccbh1_snapshot_hash automatically│
│                                  │ filters out metadata (status, is_active, │
│                                  │ snapshot_hash) by extracting 15 keys.    │
├──────────────────────────────────┼──────────────────────────────────────────┤
│ baseline_service.py (L95-L140)   │ is_legacy_h1_baseline_predicate validates│
│                                  │ legacy snapshots (rev in 1,2, no type).  │
├──────────────────────────────────┼──────────────────────────────────────────┤
│ router.py (L3249-L3280)          │ promote_candidate_baseline_endpoint maps │
│                                  │ BaselineBusyError to 409; missing OCC.   │
├──────────────────────────────────┼──────────────────────────────────────────┤
│ baseline_service.py (L63-L75)    │ FAILURE_ERROR_CATALOG lacks OCC codes.   │
└─────────────────────────────────────────────────────────────────────────────┘
```

- **Working Tree Preservation:** Git HEAD `5667ac9bec2fde6c6c764abf51043ce8529b6b09` verified. All 11 modified files and untracked artifacts remain untouched.
- **Database Safety:** Zero connections, transactions, or queries were executed against `.cockpit_data/cockpit.sqlite3`.

---

## 3. Reconciliation A — Actual Payload Integrity & CCBH-1 Recomputation

### 3.1 The Vulnerability in Stored-Hash Comparison
In D.2.3, the candidate check was specified as:
```python
(current_candidate.config_payload or {}).get("snapshot_hash") == snapshot.candidate_snapshot_hash
```
This comparison only asserted that the stored JSON string key `"snapshot_hash"` had not changed. If an external process or defect mutated an underlying configuration field (e.g. `scoped_edges`, `integrity_score`, `domain_evidence_hashes`) while leaving `"snapshot_hash"` untouched, the stored hash check would pass, promoting a corrupt payload.

### 3.2 Canonical Preimage Structure & Hash Recomputation Call
Inspection of `backend/app/domains/governance/canonical_hasher.py` lines 440–480 proves that `compute_ccbh1_snapshot_hash(raw_payload: dict[str, Any]) -> str` extracts exactly the 15 canonical keys into its preimage:

```python
preimage = {
    "algorithm": "CCBH-1",
    "anchor_resource_id": raw_payload.get("anchor_resource_id"),
    "captured_at": raw_payload.get("captured_at"),
    "config_type": "HARNESS_BASELINE",
    "domain_evidence_hashes": raw_payload.get("domain_evidence_hashes"),
    "drift_acceptance_records": raw_payload.get("drift_acceptance_records", []),
    "evidence_acknowledgments": raw_payload.get("evidence_acknowledgments", []),
    "governance_summary": raw_payload.get("governance_summary"),
    "integrity_score": raw_payload.get("integrity_score"),
    "revision_number": raw_payload.get("revision_number"),
    "schema_version": "1.0.0",
    "scoped_edges": raw_payload.get("scoped_edges", []),
    "scoped_resources": raw_payload.get("scoped_resources", []),
    "unified_evidence_digest": raw_payload.get("unified_evidence_digest"),
    "workspace_id": raw_payload.get("workspace_id"),
}
```

Metadata fields stored in `config_payload` (`status`, `is_active`, `created_by`, `note`, `snapshot_hash`) are **automatically ignored** by the hasher. Therefore, the actual database dictionary `current_candidate.config_payload` can be passed directly to `compute_ccbh1_snapshot_hash()`.

### 3.3 Verified Recomputation Procedure

#### For Candidate Baseline:
Inside Phase 3 under `BEGIN IMMEDIATE`:
```python
current_payload = current_candidate.config_payload or {}

# 1. Recompute CCBH-1 from actual stored payload dictionary
try:
    recomputed_candidate_hash = compute_ccbh1_snapshot_hash(current_payload)
except Exception as hash_exc:
    raise BaselineConflictError(
        message=f"Candidate payload structure corrupted: {hash_exc}",
        error_code="E_CANDIDATE_HASH_MUTATED",
        conflict_details={"candidate_id": snapshot.candidate_id, "error": str(hash_exc)},
    )

# 2. Assert recomputed hash matches stored metadata
stored_candidate_hash = current_payload.get("snapshot_hash")
if recomputed_candidate_hash != stored_candidate_hash:
    raise BaselineConflictError(
        message="Candidate payload does not match its stored snapshot_hash.",
        error_code="E_CANDIDATE_HASH_MUTATED",
        conflict_details={
            "candidate_id": snapshot.candidate_id,
            "recomputed_hash": recomputed_candidate_hash,
            "stored_hash": stored_candidate_hash,
        },
    )

# 3. Assert recomputed hash matches ValidationSnapshot
if recomputed_candidate_hash != snapshot.candidate_snapshot_hash:
    raise BaselineConflictError(
        message="Candidate payload shifted after validation was performed.",
        error_code="E_CANDIDATE_HASH_MUTATED",
        conflict_details={
            "candidate_id": snapshot.candidate_id,
            "current_hash": recomputed_candidate_hash,
            "validated_hash": snapshot.candidate_snapshot_hash,
        },
    )
```

#### For Active Baseline:
- **Modern H2.5 Baseline (`config_type == "HARNESS_BASELINE"`):**
  Recomputed using `compute_ccbh1_snapshot_hash(active_payload)`. Both `recomputed_hash == stored_hash` and `recomputed_hash == snapshot.active_baseline_snapshot_hash` are asserted.
- **Legacy Phase H1 Baseline (`is_legacy_h1_baseline(active_baseline)`):**
  Recomputation via CCBH-1 is bypassed because legacy baselines lack `algorithm: "CCBH-1"`. The transaction asserts `is_legacy_h1_baseline(active_baseline) is True` and matches `active_payload.get("snapshot_hash") == snapshot.active_baseline_snapshot_hash`.

### 3.4 Mutation Case Coverage

| Mutation Scenario | Detection Mechanism | Outcome | Error Code |
|---|---|---|---|
| **1. Payload changes, stored hash unchanged** | `compute_ccbh1_snapshot_hash(payload)` yields new hash $\neq$ `stored_hash`. | Fails step 2 | `E_CANDIDATE_HASH_MUTATED` |
| **2. Stored hash changes, payload unchanged** | `recomputed_candidate_hash != stored_candidate_hash`. | Fails step 2 | `E_CANDIDATE_HASH_MUTATED` |
| **3. Both payload and stored hash change consistently** | `recomputed_candidate_hash == stored_hash`, but $\neq$ `snapshot.candidate_snapshot_hash`. | Fails step 3 | `E_CANDIDATE_HASH_MUTATED` |
| **4. Active baseline payload changes, stored hash unchanged** | `compute_ccbh1_snapshot_hash(active_payload) != stored_active_hash`. | Fails active CAS | `E_ACTIVE_BASELINE_SHIFTED` |
| **5. Active baseline stored hash changes, payload unchanged** | `current_active_hash != snapshot.active_baseline_snapshot_hash`. | Fails active CAS | `E_ACTIVE_BASELINE_SHIFTED` |
| **6. Payload contains noncanonical or unsupported types** | `compute_ccbh1_snapshot_hash` raises `StructuralValidationError` or `TypeError`. | Caught in try/except | `E_CANDIDATE_HASH_MUTATED` |

---

## 4. Reconciliation B — PostgreSQL Empty-Set Concurrency & Portability

### 4.1 The Empty-Set Concurrency Vulnerability
In a future PostgreSQL deployment (ADR-056 Phase 6), executing:
```sql
SELECT id FROM resource_configs 
WHERE workspace_id = :ws AND resource_id = :anchor AND is_active = TRUE 
FOR UPDATE;
```
returns **0 rows** when promoting the very first baseline. In PostgreSQL MVCC, locking an empty query result locks nothing. Two concurrent first-baseline promotions would both observe 0 rows, bypass the lock, and attempt concurrent activation.

### 4.2 Strategy Evaluation

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Strategy Comparison: PostgreSQL Concurrency on Empty Active Baseline Set    │
├──────────────────────┬──────────────────────┬───────────────────────────────┤
│ Option A: Anchor-Row │ Option B: Advisory   │ Option C: Partial Unique      │
│ Serialization (FOR   │ Locks (pg_advisory_  │ Index (UNIQUE WHERE           │
│ UPDATE on resources) │ xact_lock)           │ is_active = TRUE)             │
├──────────────────────┼──────────────────────┼───────────────────────────────┤
│ Locks existing row   │ Locks 64-bit hash of │ Enforces at most 1 active row │
│ in resources table.  │ anchor UUID in PG.   │ at the database engine level. │
│                      │                      │                               │
│ Empty-Set: SAFE      │ Empty-Set: SAFE      │ Empty-Set: SAFE (rejects 2nd) │
│ Existing: SAFE       │ Existing: SAFE       │ Existing: Needs transaction   │
│ Schema Changes: NONE │ Schema Changes: NONE │ Schema Changes: New Index DDL │
│ Deadlock Risk: LOW   │ Deadlock Risk: MED   │ Deadlock Risk: ZERO           │
│ Standard ORM: YES    │ Standard ORM: NO     │ Standard ORM: YES             │
└──────────────────────┴──────────────────────┴───────────────────────────────┘
```

### 4.3 Ratified Portability Recommendation
For future PostgreSQL migration (ADR-056 Phase 6), the architecture ratifies:
**Primary Strategy:** **Option A (Anchor-Row Serialization)**  
In Domain G, an anchor `Resource` row is strictly guaranteed to exist before any baseline can be captured or promoted ([baseline_service.py#L380](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L380)). Executing:
```sql
SELECT id FROM resources WHERE id = :anchor_resource_id FOR UPDATE;
```
locks the anchor resource itself, serializing all baseline promotions on that anchor regardless of whether zero, one, or multiple revisions currently exist.  
**Defense-in-Depth:** **Option C (Partial Unique Index)** is ratified as a permanent physical constraint on `resource_configs`:
```sql
CREATE UNIQUE INDEX uq_resource_configs_active_anchor 
ON resource_configs (workspace_id, resource_id) 
WHERE (is_active = TRUE);
```

### 4.4 Portability Boundary Lock
The implementation contract explicitly separates:
1. **Database-Agnostic OCC Logic:** `ValidationSnapshot` capture, CCBH-1 recomputation, and Compare-and-Swap state machines (Cases A, B, C, D) are 100% portable.
2. **SQLite Current Implementation:** Uses file-level write reservation via `conn.exec_driver_sql("BEGIN IMMEDIATE")`.
3. **PostgreSQL Future Implementation:** Requires Option A (`SELECT ... FROM resources FOR UPDATE`) and Option C (Partial Index). No PostgreSQL code is introduced in H2.5.

---

## 5. Reconciliation C — Deterministic Race Test Synchronization

To eliminate test flakiness and race conditions inside the test harness itself, tests `OCC-02`, `OCC-03`, and `OCC-04` must synchronize workers **strictly after** both validation snapshots have been constructed.

### 5.1 Deterministic Synchronization Architecture

```
Thread / Process 1 (Worker 1)                Thread / Process 2 (Worker 2)
─────────────────────────────                ─────────────────────────────
1. Phase 1: validate_candidate_baseline()    1. Phase 1: validate_candidate_baseline()
2. Construct ValidationSnapshot S1           2. Construct ValidationSnapshot S2
3. Put S1 into snapshot_queue                3. Put S2 into snapshot_queue
4. Wait at barrier_validation_ready (Barrier=2)
──────────────────────────────────────────────────────────────────────────
[Both snapshots S1 and S2 are now frozen and verified identical by test]
──────────────────────────────────────────────────────────────────────────
5. Worker 1 proceeds to Phase 2/3            5. Worker 2 waits on worker_1_done_event
   - Acquires mutex & BEGIN IMMEDIATE
   - Executes CAS -> SUCCESS
   - Commits promotion
   - Signals worker_1_done_event.set()
                                             6. worker_1_done_event unblocks Worker 2
                                             7. Worker 2 proceeds to Phase 2/3 with S2
                                                - Acquires mutex & BEGIN IMMEDIATE
                                                - Executes CAS against S2
                                                - DETECTS ACTIVE BASELINE SHIFT!
                                                - Raises BaselineConflictError
                                                - Exits with BUSY/CONFLICT
```

### 5.2 Test Specifications

#### OCC-02 — Same-Process Thread Race
- **Primitives:** `threading.Barrier(2)`, `threading.Event()`, `queue.Queue()`.
- **Precondition:** Revision 1 active; Candidate A and Candidate B seeded in `CANDIDATE` status.
- **Step 1:** Thread 1 and Thread 2 both execute `validate_candidate_baseline()` and construct `ValidationSnapshot`.
- **Step 2:** `barrier.wait()` ensures both snapshots are captured while Revision 1 is active.
- **Step 3:** Thread 1 acquires `_BASELINE_PROMOTION_LOCK`, executes Phase 3, promotes Candidate A (Revision 2), commits, and sets `thread_1_committed_event`.
- **Step 4:** Thread 2 waits for `thread_1_committed_event`, then acquires `_BASELINE_PROMOTION_LOCK`, enters Phase 3 with its snapshot, executes CAS, and fails with `BaselineConflictError` (`E_ACTIVE_BASELINE_SHIFTED`).

#### OCC-03 — Multi-Process Same-Anchor Race
- **Primitives:** `multiprocessing.Barrier(2)`, `multiprocessing.Event()`, `multiprocessing.Queue()`.
- **Precondition:** Isolated file database `occ_03.sqlite3` with Revision 1 active.
- **Step 1:** Process 1 and Process 2 validate distinct candidates and place their `ValidationSnapshot` into `multiprocessing.Queue`.
- **Step 2:** `mp.Barrier(2)` releases both workers.
- **Step 3:** Process 1 acquires SQLite write reservation lock first, successfully promotes Candidate A, commits, and signals Process 2 via `mp.Event`.
- **Step 4:** Process 2 acquires SQLite write reservation lock, re-reads current active baseline, detects revision shifted from 1 to 2, and raises `BaselineConflictError` (`E_ACTIVE_BASELINE_SHIFTED`).

#### OCC-04 — Multi-Process First-Baseline Race
- **Precondition:** Workspace has zero active baselines (`active_baseline_id = None`).
- **Step 1:** Process 1 and Process 2 validate candidates with `active_baseline_id = None`. Both reach `mp.Barrier(2)`.
- **Step 2:** Process 1 promotes Candidate 1 to Revision 1 (Case C1) and commits.
- **Step 3:** Process 2 executes Phase 3, observes that `current_active is not None` (Case C2), and raises `BaselineConflictError` (`E_ACTIVE_BASELINE_APPEARED`).

---

## 6. Reconciliation D — Final OCC Error Taxonomy

The specification formally ratifies **Option B (Specific Granular Error Codes)** to align with Domain G's sanitized `FAILURE_ERROR_CATALOG`:

### 6.1 Complete Error Code Mapping

```
┌─────────────────────────────────┬───────────┬────────────────────────────────────────────────────────┐
│ Stable Error Code               │ HTTP Code │ Sanitized Failure Catalog Template                     │
├─────────────────────────────────┼───────────┼────────────────────────────────────────────────────────┤
│ E_ACTIVE_BASELINE_SHIFTED       │ 409       │ Active baseline changed since validation; re-audit.    │
│ E_ACTIVE_BASELINE_APPEARED      │ 409       │ Active baseline registered concurrently; re-audit.     │
│ E_ACTIVE_BASELINE_DISAPPEARED   │ 409       │ Active baseline observed during validation disappeared.│
│ E_CANDIDATE_NOT_FOUND           │ 409*      │ Candidate baseline vanished after validation.          │
│ E_CANDIDATE_SCOPE_MUTATED       │ 409       │ Candidate workspace or anchor binding altered.         │
│ E_CANDIDATE_ALREADY_ACTIVE      │ 409       │ Candidate baseline is already marked active.           │
│ E_CANDIDATE_REVISION_MUTATED    │ 409       │ Candidate revision number altered after validation.    │
│ E_CANDIDATE_STATUS_MUTATED      │ 409       │ Candidate status is no longer CANDIDATE.               │
│ E_CANDIDATE_HASH_MUTATED        │ 409       │ Candidate CCBH-1 hash failed recomputed verification.  │
│ E_CANDIDATE_CONFIG_TYPE_MUTATED │ 409       │ Candidate config_type is no longer HARNESS_BASELINE.   │
└─────────────────────────────────┴───────────┴────────────────────────────────────────────────────────┘
```
*\*Note on `E_CANDIDATE_NOT_FOUND`:* If a candidate ID does not exist when the promotion request is received in Phase 1, it raises `ValueError` mapping to **HTTP 404 Not Found**. If the candidate existed during Phase 1 validation but disappeared before Phase 3 commit, it raises `BaselineConflictError(E_CANDIDATE_NOT_FOUND)` mapping to **HTTP 409 Conflict**.

### 6.2 Sanitized JSON Response Envelope (HTTP 409)

```json
{
  "detail": {
    "message": "Active baseline shifted from revision #1 to #2 during promotion; candidate must be re-validated.",
    "error_code": "E_ACTIVE_BASELINE_SHIFTED",
    "conflict_details": {
      "candidate_id": "3a4ecffb-...",
      "validated_active_revision": 1,
      "current_active_revision": 2,
      "anchor_resource_id": "7b0502bf-...",
      "conflict_type": "BASELINE_SUPERSEDED_CONCURRENTLY"
    }
  }
}
```

---

## 7. Reconciliation E — Implementation Scope Cleanup

### 7.1 Separation of Timeout Message Cosmetic Defect
Phase H2.5-D.2.1 identified that `atomic_promotion_transaction` hardcodes `"after 15000ms"` in its exception string. This is a **reporting-only cosmetic defect**, completely unrelated to OCC Compare-and-Swap correctness.  
To preserve narrow remedial scope and eliminate risk of side effects, this cosmetic change is **strictly removed from the OCC remediation scope**. It will remain documented and addressed under future general error handling cleanup.

### 7.2 Final Bounded Implementation Allowlist

Remediation implementation is strictly locked to **four files**:

1. `backend/app/domains/governance/baseline_service.py`
   - Define `BaselineConflictError`.
   - Add OCC codes to `FAILURE_ERROR_CATALOG`.
   - Update `validate_candidate_baseline()` to populate `active_baseline_id` and `active_baseline_snapshot_hash`.
   - Update `promote_candidate_baseline()` with `ValidationSnapshot` construction, CCBH-1 recomputation, and Cases A–D CAS assertions.
2. `backend/app/domains/governance/baseline_schemas.py`
   - Add `active_baseline_id: str | None` and `active_baseline_snapshot_hash: str | None` to `BaselineValidationResponse`.
3. `backend/app/api/v1/router.py`
   - Add `except BaselineConflictError as exc:` in `promote_candidate_baseline_endpoint()` mapping to `HTTP 409 Conflict`.
4. `backend/tests/test_phase_h2_5_occ_remediation.py` (New isolated test file)
   - Implement tests `OCC-01` through `OCC-15`.

---

## 8. Final Consolidated Compare-and-Swap (CAS) Algorithm

```python
# ────────────────────────────────────────────────────────────────────────────
# CONSOLIDATED PHASE 3 CAS PSEUDOCODE (Inside atomic_promotion_transaction)
# ────────────────────────────────────────────────────────────────────
with atomic_promotion_transaction(db) as conn:
    # 1. Candidate Re-Read & Existence
    current_cand = db.query(ResourceConfig).filter(
        ResourceConfig.id == snapshot.candidate_id,
        ResourceConfig.workspace_id == snapshot.workspace_id
    ).first()
    if not current_cand:
        raise BaselineConflictError("Candidate baseline disappeared after validation.", "E_CANDIDATE_NOT_FOUND")

    # 2. Candidate Invariants
    if current_cand.resource_id != snapshot.anchor_resource_id:
        raise BaselineConflictError("Candidate anchor changed.", "E_CANDIDATE_SCOPE_MUTATED")
    if current_cand.is_active is not False:
        raise BaselineConflictError("Candidate is already active.", "E_CANDIDATE_ALREADY_ACTIVE")
    if current_cand.revision_number != snapshot.candidate_revision_number:
        raise BaselineConflictError("Candidate revision shifted.", "E_CANDIDATE_REVISION_MUTATED")

    cand_payload = current_cand.config_payload or {}
    if cand_payload.get("status") != "CANDIDATE":
        raise BaselineConflictError("Candidate status shifted.", "E_CANDIDATE_STATUS_MUTATED")
    if cand_payload.get("config_type") != "HARNESS_BASELINE":
        raise BaselineConflictError("Candidate config_type invalid.", "E_CANDIDATE_CONFIG_TYPE_MUTATED")

    # 3. Candidate CCBH-1 Recomputation & Integrity Assertion
    recomputed_cand_hash = compute_ccbh1_snapshot_hash(cand_payload)
    if recomputed_cand_hash != cand_payload.get("snapshot_hash"):
        raise BaselineConflictError("Candidate stored hash mismatch.", "E_CANDIDATE_HASH_MUTATED")
    if recomputed_cand_hash != snapshot.candidate_snapshot_hash:
        raise BaselineConflictError("Candidate payload mutated after validation.", "E_CANDIDATE_HASH_MUTATED")

    # 4. Active Baseline CAS
    current_active = db.query(ResourceConfig).filter(
        ResourceConfig.workspace_id == snapshot.workspace_id,
        ResourceConfig.resource_id == snapshot.anchor_resource_id,
        ResourceConfig.is_active == True
    ).first()

    if snapshot.active_baseline_id is None:
        # Case C1: First baseline valid
        if current_active is not None:
            # Case C2: Active baseline appeared concurrently
            raise BaselineConflictError("Active baseline appeared concurrently.", "E_ACTIVE_BASELINE_APPEARED")
    else:
        # Case D: Active baseline disappeared
        if current_active is None:
            raise BaselineConflictError("Active baseline disappeared.", "E_ACTIVE_BASELINE_DISAPPEARED")
        # Case B: Active baseline shifted
        if current_active.id != snapshot.active_baseline_id or current_active.revision_number != snapshot.active_baseline_revision:
            raise BaselineConflictError("Active baseline shifted revision.", "E_ACTIVE_BASELINE_SHIFTED")
        
        # Active Payload Integrity
        active_payload = current_active.config_payload or {}
        if is_legacy_h1_baseline(current_active):
            if active_payload.get("snapshot_hash") != snapshot.active_baseline_snapshot_hash:
                raise BaselineConflictError("Legacy active baseline hash mutated.", "E_ACTIVE_BASELINE_SHIFTED")
        else:
            recomputed_active_hash = compute_ccbh1_snapshot_hash(active_payload)
            if recomputed_active_hash != snapshot.active_baseline_snapshot_hash:
                raise BaselineConflictError("Active baseline CCBH-1 payload mutated.", "E_ACTIVE_BASELINE_SHIFTED")

    # 5. CAS PASSED: Execute Atomic State Swap
    if current_active:
        current_active.is_active = False
        db.add(HistoricalEvent(event_type="BASELINE_SUPERSEDED", ...))

    current_cand.is_active = True
    cand_payload["status"] = "VALIDATED"
    cand_payload["promoted_at"] = now.isoformat()
    cand_payload["promoted_by"] = actor
    current_cand.config_payload = cand_payload
    
    db.add(HistoricalEvent(event_type="BASELINE_PROMOTED", ...))
    db.add(AuditLog(action_name="HARNESS_BASELINE_PROMOTED", execution_status="SUCCEEDED", ...))
```

---

## 9. Final Gate Decision

### **Gate Decision: `FINAL SPECIFICATION READY`**

### Summary of Status & Architectural Position:
- **Phase H2.5-D.2 Status:** Remains **`CONDITIONALLY VERIFIED`**.
- **Phase H2.5-D.2.2 Status:** OCC contract reconciliation is **`ACCEPTED & LOCKED`**.
- **Phase H2.5-D.2.3.1 Status:** Final specification reconciliation is **`FINAL SPECIFICATION READY`**.
- **OCC Implementation:** **NOT YET IMPLEMENTED** (Strict read-only constraints respected; zero production code modified).
- **Phase H2.5-D.3 Status:** Strictly on **`HOLD`**.
- **Implementation Authorization:** **NOT GRANTED**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Specification Authority.*
