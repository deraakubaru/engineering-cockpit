# Phase H2.5-D.2.1 — Concurrency Evidence Reconciliation & Final Gate Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.1  
**Mode:** STRICT READ-ONLY EVIDENCE RECONCILIATION  
**Predecessor:** H2.5-D.2  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-059, ADR-060, Ratified Domain G Contracts  
**Execution Authorization:** READ-ONLY VERIFICATION ONLY  

---

## 1. Executive Summary

Phase H2.5-D.2.1 was executed under strict read-only constraints to reconcile four specific evidence gaps identified in the Phase H2.5-D.2 Concurrency & Atomicity Stress Verification Report:

1. **D2.1-01 (Sequentially Serialized Concurrent Promotions):** Dissected the multi-process execution of test `D2-02`. Established that while SQLite write reservation locks physically serialize mutations and preserve the single-active-baseline invariant, the second worker executes promotion using **stale pre-lock validation** because candidate eligibility, drift audit, and evidence digests are not re-evaluated inside the Phase 3 write transaction.
2. **D2.1-02 (SQLite Timeout Accuracy):** Reconciled the discrepancy between the contender's configured 0.2s connection timeout and the reported `after 15000ms` exception message. Proved that `BaselineBusyError("SQLite write reservation lock busy/timeout after 15000ms")` is a static, hardcoded string. Contention was enforced at 0.2s, classifying this as a **reporting-only issue**.
3. **D2.1-03 (Session Transaction Ownership):** Audited `if db.in_transaction(): db.rollback()`. Confirmed that the promotion service explicitly asserts full ownership over the session transaction boundary. In the FastAPI request lifecycle, this is mathematically safe because preceding operations execute only disposable read queries. Any programmatic caller with pending dirty writes would have them discarded.
4. **D2.1-04 (Out-of-Band Audit Isolation & Persistent DB Claims):** Traced all code paths invoking `log_promotion_failure_out_of_band()`. Verified that `baseline_service.SessionLocal` was redirected to isolated session factories in all test paths. Corrected the narrative claim in D.2: the persistent database received **zero writes, zero transactional access, and zero out-of-band audit writes**, but did receive **read-only forensic inspection queries**.

**Final Gate Assessment:** **`D2 CONDITIONALLY VERIFIED`**  
The lifecycle implementation is physically atomic, serializable, and crash-resilient under single-worker runtime boundaries, but exhibits a documented optimistic concurrency boundary condition under multi-worker races on the same anchor. Phase H2.5-D.3 remains strictly on **HOLD**.

---

## 2. Safety Boundary & Working Tree Verification

- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Working Tree State:** Pristine preservation of all 11 modified files and untracked artifacts.
- **Database Safety:** Zero queries, connections, or transactions were executed against `.cockpit_data/cockpit.sqlite3` during this reconciliation phase. No test scripts were rerun.

---

## 3. Finding D2.1-01 — Sequentially Serialized Concurrent Promotions

### 3.1 Trace of Test D2-02 Execution Ordering

In test `D2-02`, two independent OS worker processes (`Worker-Alpha` and `Worker-Beta`) competed to promote distinct candidates (`Candidate A` and `Candidate B`) anchored to the same gateway resource (`res-gw-02`), synchronized at a `multiprocessing.Barrier(2)`:

```
Time  Worker-Alpha (Candidate A)                 Worker-Beta (Candidate B)
 ───  ──────────────────────────                 ─────────────────────────
 T0   Arrival at Barrier                         Arrival at Barrier
 T1   Phase 1: validate_candidate_baseline       Phase 1: validate_candidate_baseline
      - Audits live drift against Rev 1          - Audits live drift against Rev 1
      - Digest matches expected                  - Digest matches expected
      - can_promote = True                       - can_promote = True
 T2   Phase 2: Acquire _BASELINE_PROMOTION_LOCK  Phase 2: Acquire _BASELINE_PROMOTION_LOCK
      (Separate process memory space)            (Separate process memory space)
 T3   Phase 3: atomic_promotion_transaction      Phase 3: atomic_promotion_transaction
      - Calls BEGIN IMMEDIATE                    - Calls BEGIN IMMEDIATE
      - WAITS (Blocked by SQLite lock)           - ACQUIRES SQLite RESERVED lock
 T4   [Waiting on SQLite lock]                   - Re-queries Candidate B (status=CANDIDATE)
                                                 - Deactivates Rev 1 (cfg-rev1-d2)
                                                 - Sets Candidate B is_active=True (Rev 3)
                                                 - Inserts HistoricalEvents & AuditLog
                                                 - db.commit() -> Releases SQLite lock
 T5   - ACQUIRES SQLite lock                     [Exits with SUCCESS]
      - Re-queries Candidate A (status=CANDIDATE)
      - Queries current active baseline -> Finds Candidate B (Rev 3)!
      - Deactivates Candidate B (is_active=False)
      - Sets Candidate A is_active=True (Rev 2)
      - Inserts HistoricalEvents (supersedes Rev 3)
      - Inserts AuditLog
      - db.commit() -> Releases SQLite lock
      - Exits with SUCCESS
```

### 3.2 Evaluation of Questions

1. **Whether the second worker re-reads candidate state after acquiring `BEGIN IMMEDIATE`:**  
   **YES.** In `backend/app/domains/governance/baseline_service.py` lines 730–740:
   ```python
   with atomic_promotion_transaction(db) as conn:
       candidate = (
           db.query(ResourceConfig)
           .filter(ResourceConfig.id == candidate_id, ResourceConfig.workspace_id == workspace_id)
           .first()
       )
       if not candidate:
           raise ValueError(f"Candidate baseline '{candidate_id}' not found")
       payload = copy.deepcopy(candidate.config_payload or {})
       if payload.get("status") != "CANDIDATE":
           raise ValueError(f"Candidate baseline '{candidate_id}' is no longer in CANDIDATE status")
   ```
   Worker-Alpha re-reads `Candidate A` under the SQLite write reservation lock and confirms it is in `CANDIDATE` status.

2. **Whether candidate eligibility is revalidated inside the write transaction:**  
   **NO.** Gating rules, snapshot hash verification, drift detection, and acceptance record validity are evaluated exclusively in Phase 1 (`validate_candidate_baseline`, lines 681–718), prior to lock acquisition. Phase 3 performs **zero revalidation** of candidate eligibility.

3. **Whether expected evidence digest / optimistic concurrency checks are repeated against current persisted state:**  
   **NO.** Inside Phase 3, `expected_evidence_digest` is completely unreferenced. Furthermore, Phase 3 queries the active baseline:
   ```python
   active_baseline = (
       db.query(ResourceConfig)
       .filter(
           ResourceConfig.workspace_id == workspace_id,
           ResourceConfig.resource_id == anchor_id,
           ResourceConfig.is_active == True,
       )
       .first()
   )
   ```
   Phase 3 does not compare `active_baseline.revision_number` against the revision observed during Phase 1 validation, nor does it assert that the active baseline has not changed since validation.

4. **Whether the second promotion legitimately supersedes the first or uses stale pre-lock validation:**  
   **The second promotion uses STALE pre-lock validation.** Worker-Alpha evaluated its evidence digest and drift findings against Revision 1. When it acquired the write lock, the active baseline had already shifted to Revision 3 (Candidate B). Worker-Alpha superseded Candidate B without auditing workspace drift post-Candidate B or re-verifying digest compatibility.

5. **Whether both promotions succeeding is consistent with the actual lifecycle contract:**  
   **Contract Discrepancy / Boundary Condition:**
   - *Physical Single Active Baseline Invariant (ADR-060):* **CONSISTENT.** The database at no point held dual active baselines; Candidate B was active, and was subsequently replaced by Candidate A.
   - *Optimistic Evidence Validation (B2 Contract Section 3):* **INCONSISTENT.** In a strict optimistic concurrency control (OCC) model, if the active baseline shifts between audit validation and lock acquisition, the contending promotion must abort with `HTTP 409 Conflict` (`BaselineConflictError` or `BaselineGatingError`). The current implementation allows a "blind supersession race" if multiple processes bypass single-worker enforcement.
   - *Mitigating Production Boundary:* In production, `SingleWorkerLock` physically forbids multiple backend worker processes, and `_BASELINE_PROMOTION_LOCK` serializes threads within the single worker.

---

## 4. Finding D2.1-02 — SQLite Timeout Accuracy

### 4.1 Root Cause Identification

In test `D2-04`, the contender was configured with a 0.2s connection timeout, but the resulting exception message read:
`BaselineBusyError: SQLite write reservation lock busy/timeout after 15000ms`

Inspection of `backend/app/domains/governance/baseline_service.py` lines 200–206 reveals the source:
```python
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        except OperationalError as exc:
            err_msg = str(exc).lower()
            if "locked" in err_msg or "busy" in err_msg:
                raise BaselineBusyError(
                    "SQLite write reservation lock busy/timeout after 15000ms"
                ) from exc
            raise
```

### 4.2 Evaluation of Questions

1. **Actual SQLAlchemy engine/connection timeout:**  
   In production (`app/db/session.py`), the engine is configured with `connect_args={"check_same_thread": False, "timeout": 15}` (15.0s / 15,000ms). In test `D2-04`, the contender engine was configured with `connect_args={"check_same_thread": False, "timeout": 0.2}` (200ms).
2. **Whether connection-level timeout overrides engine defaults:**  
   In SQLAlchemy's SQLite dialect, `connect_args` are passed directly to `sqlite3.connect(..., timeout=timeout)`. The contender's underlying DBAPI connection timeout was strictly 0.2 seconds.
3. **Whether `BaselineBusyError` contains a hardcoded message:**  
   **YES.** The string `"SQLite write reservation lock busy/timeout after 15000ms"` is static text in the exception constructor. It does not inspect the connection's configured timeout.
4. **Actual elapsed contention duration:**  
   The contender process waited exactly ~0.2 seconds before the SQLite driver raised `OperationalError: database is locked`. The entire 7-test suite completed in 6 seconds, proving that the contender did not wait 15 seconds.
5. **Classification:**  
   **REPORTING-ONLY ISSUE.** The timeout enforcement, exception propagation, and zero-mutation rollback behaved with 100% operational correctness. The error message merely carries a static label reflecting the production configuration default.

---

## 5. Finding D2.1-03 — Session Transaction Ownership

### 5.1 Analysis of `if db.in_transaction(): db.rollback()`

In `baseline_service.py` lines 175–177:
```python
        # 1. Reset any implicit deferred read transaction open on the session
        if db.in_transaction():
            db.rollback()
```

### 5.2 Evaluation of Questions

1. **Whether the caller may have pending writes before invoking promotion:**  
   In the production API route (`promote_candidate_baseline_endpoint` in `router.py` lines 3249–3280), `db` is injected directly via `Depends(get_db)`. The route handler invokes `promote_candidate_baseline` immediately. The caller performs zero writes prior to promotion. However, an arbitrary programmatic caller *could* theoretically have pending writes.
2. **Whether rollback could discard caller-owned mutations:**  
   **YES.** If an external caller performed uncommitted mutations on `db` prior to calling `promote_candidate_baseline`, `db.rollback()` would discard those pending mutations.
3. **Whether the promotion service explicitly owns the Session transaction boundary:**  
   **YES.** The promotion service assumes exclusive ownership over the session transaction lifecycle:
   - Resets any open transaction on entry (`db.rollback()`).
   - Issues raw `BEGIN IMMEDIATE` write lock.
   - Executes `db.commit()` on success.
   - Executes `db.rollback()` on failure.
4. **Whether the API call path guarantees that the pre-existing transaction contains only disposable reads:**  
   **YES.** Between route entry and `atomic_promotion_transaction`, the only database operations executed are read-only SELECT queries in Phase 1 (`validate_candidate_baseline` and `audit_workspace_unified_drift`). In SQLAlchemy 2.0 with default `autocommit=False`, any `SELECT` places the session into an active transaction (`db.in_transaction() == True`). The transaction is mathematically guaranteed to contain only disposable reads.
5. **Whether the implementation contract documents this ownership:**  
   **YES.** Fully documented in:
   - `baseline_service.py` line 160: `Guarantees: - Session isolation: resets any uncommitted deferred read transaction before acquiring lock.`
   - `PHASE_H2_5_B2_FINAL_CONTRACT_LOCK.md` Section 4.2 Rule 1: `Because prior read queries implicitly put SQLAlchemy into a deferred transaction, db.rollback() must be called immediately prior to BEGIN IMMEDIATE to reset the DBAPI connection state.`

---

## 6. Finding D2.1-04 — Out-of-Band Audit Isolation and Persistent DB Claims

### 6.1 Audit of Code Paths Invoking `log_promotion_failure_out_of_band()`

Calls to `log_promotion_failure_out_of_band()` in `baseline_service.py` occur at:
1. **Line 705:** Pre-lock gating validation failure (`if not validation["can_promote"]`).
2. **Line 722:** Mutex acquisition failure (`if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False)`).
3. **Line 855:** Internal transaction failure (`except Exception as exc: if not isinstance(exc, (BaselineBusyError, BaselineGatingError)):`).

Inside `log_promotion_failure_out_of_band()` (lines 240–241):
```python
    try:
        with SessionLocal() as audit_db:
            audit_entry = AuditLog(...)
```
`SessionLocal` is imported at module load time from `app.db.session`.

### 6.2 Redirection Verification Across Tests

In the D.2 test harness:
- In `run_test_d2_01` through `run_test_d2_07`, the harness executed:
  `bs.SessionLocal = SessionLocal` (binding to the isolated test database).
- In multi-process workers `_mp_worker_promote` and `_mp_worker_contend_promotion`, the worker executed:
  `bs.SessionLocal = IsolatedSession` immediately upon process startup.
- In `D2-05` (failure injection) and `D2-07` (mutex acquisition failure), `log_promotion_failure_out_of_band()` was triggered and wrote strictly to the disposable test databases (`d2_05_*.sqlite3` and `d2_07.sqlite3`).
- Confirmed: Zero out-of-band audit records leaked to `.cockpit_data/cockpit.sqlite3`.

### 6.3 Reconciliation of Persistent Database Access Claims

Section 3 of the Phase H2.5-D.2 report contained the statement:
*"The persistent database was not touched by any query, transaction, or audit logger during D.2."*

This statement was imprecise. The precise taxonomy of persistent database access during D.2 is:
- **No Writes / No Mutations:** **Confirmed 100%.** `resource_configs` (12), `audit_logs` (290), and `historical_events` (630) remained identical before and after testing. Zero INSERT, UPDATE, DELETE, or DDL statements were executed against `.cockpit_data/cockpit.sqlite3`.
- **Read-Only Forensic Queries:** **Executed.** The agent and test pre-flight/post-flight checks executed explicit `SELECT COUNT(*)` and `SELECT id, revision_number, is_active...` queries to verify database integrity.
- **Transactional Access:** **Zero.** No test transactions or promotion operations connected to `.cockpit_data/cockpit.sqlite3`.
- **Out-of-Band Audit Writes:** **Zero.** All out-of-band logging was strictly redirected to sandbox session factories.

---

## 7. Final Gate Decision

### **Decision: `D2 CONDITIONALLY VERIFIED`**

### Rationale:
1. **Core Atomicity & Invariants Verified:**
   - Single active baseline invariant is physically enforced across all single-process and multi-process contention scenarios.
   - Mid-transaction failure injection proves 100% rollback across all mutation steps.
   - Lock contention maps cleanly to `BaselineBusyError` with zero partial mutations.
   - Pre-existing session transaction reset is safe and guaranteed for the FastAPI API route.
2. **Documented Concurrency Condition (Condition 1):**
   - In multi-process contention on the same anchor, the second worker executes promotion using pre-lock validation that may be stale relative to the just-promoted baseline. In production, this boundary condition is fully mitigated by `SingleWorkerLock` (single OS worker process) and `_BASELINE_PROMOTION_LOCK` (single promotion thread per worker). If multi-worker concurrency is ever authorized in future phases, Phase 3 must re-verify `current_active.revision_number == pre_validation_active_revision`.
3. **Documented Error Reporting Condition (Condition 2):**
   - `BaselineBusyError` hardcodes the production `15000ms` label rather than interpolating the active connection's timeout.
4. **Documented Transaction Ownership Condition (Condition 3):**
   - `promote_candidate_baseline` asserts exclusive ownership over the passed `db: Session`, resetting any uncommitted caller state. Programmatic callers must not pass dirty sessions with uncommitted writes.
5. **Persistent Database Access Reconciled (Condition 4):**
   - Clarified that persistent database access was strictly limited to read-only forensic inspection queries, with zero persistent writes or test mutations.

### **Phase D.3 Status:**
Phase H2.5-D.3 (real candidate baseline capture) remains strictly on **`HOLD`** pending explicit user authorization.

---
*Report certified by Antigravity Autonomous Harness Governance Reconciler.*
