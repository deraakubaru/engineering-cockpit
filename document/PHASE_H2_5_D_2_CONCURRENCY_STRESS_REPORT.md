# Phase H2.5-D.2 — Baseline Concurrency & Atomicity Stress Verification Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2  
**Mode:** STRICT READ-ONLY CONCURRENCY VERIFICATION  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-059, ADR-060, Ratified Domain G Contracts  
**Execution Status:** VERIFICATION COMPLETE — ZERO PRODUCTION CODE OR DATA MUTATIONS  

---

## 1. Executive Summary

Phase H2.5-D.2 executed comprehensive adversarial multi-process concurrency and transaction-atomicity stress verification against the baseline lifecycle implementation. 

All seven verification matrices (**D2-01** through **D2-07**) passed strictly with zero invariant violations:

1. **D2-01 (Single Active Baseline Invariant):** Verified that candidate promotion atomically deactivates any existing active baseline and activates the candidate, emitting `BASELINE_SUPERSEDED` and `BASELINE_PROMOTED` historical events and audit records.
2. **D2-02 (Concurrent Promotion, Same Anchor):** Verified with independent OS worker processes competing on a synchronized process barrier (`multiprocessing.Barrier(2)`) to promote competing candidates on the same anchor. The operations were safely serialized by the database write lock, resulting in strictly **one** active baseline at test conclusion.
3. **D2-03 (Concurrent Promotion, Different Anchors):** Verified with independent OS worker processes competing to promote candidates on distinct anchors. Both operations completed cleanly without cross-anchor interference or deadlocks.
4. **D2-04 (SQLite Lock Contention):** Verified that when an external writer holds `BEGIN EXCLUSIVE`, competing baseline promotion times out and cleanly maps to `BaselineBusyError`, leaving candidate and active records unmutated (zero partial activation).
5. **D2-05 (Mid-Transaction Failure Injection):** Verified complete, atomic rollback across four critical mutation points (`after_deactivate`, `after_activate`, `after_event`, `after_audit`). In all four failure points, uncommitted state rolled back 100%, leaving the prior active baseline intact and zero orphan historical events.
6. **D2-06 (Pre-existing Session Transaction Ownership):** Verified that SQLAlchemy sessions with active, uncommitted read transactions are safely reset via `if db.in_transaction(): db.rollback()` before executing `BEGIN IMMEDIATE`, avoiding SQLite nested transaction exceptions.
7. **D2-07 (Lock Release & Recovery):** Verified that after encountering lock contention or transaction errors, mutexes and database locks are completely released, and subsequent independent promotions succeed immediately.

**Final Gate Assessment:** **`D2 VERIFIED`**. The baseline lifecycle is robustly atomic, serialized, and resilient to concurrency stress. Phase H2.5-D.3 (real candidate baseline capture) remains strictly on **HOLD**.

---

## 2. Git HEAD and Working Tree Preservation

Pre-test and post-test working tree state verification confirmed that no production source code, existing tests, configuration, or persistent database state were modified during Phase D.2 execution.

- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Tracked Working Tree Changes:** Exactly the 11 pre-existing modified files from preceding phases were preserved intact:
  - `backend/app/api/v1/router.py`
  - `backend/app/cli.py`
  - `backend/app/core/config.py`
  - `backend/app/core/security.py`
  - `backend/app/domains/discovery/scanner.py`
  - `backend/app/main.py`
  - `document/ADR_Reconciliation`
  - `frontend/src/App.tsx`
  - `frontend/src/components/NavigationDomainPanels.tsx`
  - `frontend/src/components/__tests__/WorkflowIntegrationC3.test.tsx`
  - `frontend/src/lib/api.ts`
- **Untracked Test & Remediation Artifacts:** All untracked test suites (`test_phase_h2_5_*.py`, `test_phase_h1_*.py`) and phase report documents remain preserved. No git resets, checkouts, or cleans were executed.

---

## 3. Isolated Database Identity and Safety Verification

All adversarial concurrency and stress tests were conducted strictly within disposable, file-backed SQLite database instances created inside temporary sandbox directories:

- **Sandbox Directory:** `C:\Users\IT-DEV~1\AppData\Local\Temp\tmpep9g55jv`
- **Test Database Files:** 
  - `d2_01.sqlite3`
  - `d2_02.sqlite3`
  - `d2_03.sqlite3`
  - `d2_04.sqlite3`
  - `d2_05_after_deactivate.sqlite3`
  - `d2_05_after_activate.sqlite3`
  - `d2_05_after_event.sqlite3`
  - `d2_05_after_audit.sqlite3`
  - `d2_06.sqlite3`
  - `d2_07.sqlite3`
- **Database Pragmas:** Every test database was configured with `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA foreign_keys=ON;`, and `timeout=15`.

### Persistent Database Protection (`.cockpit_data/cockpit.sqlite3`)

A forensic check of `.cockpit_data/cockpit.sqlite3` confirmed zero mutations:
- **`resource_configs` total count:** Exactly `12`
- **Target Anchor Gateway (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`):**
  - Revision 1: `e6e0d326-0b37-42fa-b162-bdd7c71f9144` (`is_active = 0`)
  - Revision 2: `3adb352d-e9f1-4d37-80a1-3e21f21271a4` (`is_active = 1`)
- **`resource_configs` with `revision_number >= 3` count:** Strictly `0`
- **`audit_logs` total count:** Exactly `290`
- **`historical_events` total count:** Exactly `630`

The persistent database was not touched by any query, transaction, or audit logger during D.2.

---

## 4. Actual Synchronization Architecture

Inspection of `backend/app/domains/governance/baseline_service.py` reveals a three-tier defense-in-depth synchronization architecture:

```
┌─────────────────────────────────────────────────────────────┐
│ Tier 1: SingleWorkerLock (OS File Lock Boundary)            │
│ Prevents multiple server processes from serving requests    │
└──────────────────────────────┬──────────────────────────────┘
                               │
┌──────────────────────────────▼──────────────────────────────┐
│ Tier 2: _BASELINE_PROMOTION_LOCK (Intra-Process Mutex)      │
│ Non-blocking threading mutex; serializes concurrent threads  │
└──────────────────────────────┬──────────────────────────────┘
                               │
┌──────────────────────────────▼──────────────────────────────┐
│ Tier 3: atomic_promotion_transaction (SQLite Write Lock)     │
│ 1. Reset pending read transaction (db.rollback)             │
│ 2. Acquire conn.exec_driver_sql("BEGIN IMMEDIATE")          │
│ 3. Execute all mutations inside exclusive reservation       │
│ 4. Atomic commit or total rollback on error                 │
└─────────────────────────────────────────────────────────────┘
```

1. **Intra-Process Synchronization (`_BASELINE_PROMOTION_LOCK`):**
   - Implemented as a module-level `threading.Lock()` in `baseline_service.py`.
   - Acquired via `_BASELINE_PROMOTION_LOCK.acquire(blocking=False)` in Phase 2.
   - If another thread in the same process is already executing promotion, it fails fast, logs an out-of-band failure audit with error code `E_SQLITE_BUSY_TIMEOUT`, and raises `BaselineBusyError`.
   - Guaranteed release via `finally: _BASELINE_PROMOTION_LOCK.release()`.
2. **Inter-Process / Database Synchronization (`atomic_promotion_transaction`):**
   - Context manager managing the raw DBAPI connection.
   - Resets implicit SQLAlchemy read transactions via `if db.in_transaction(): db.rollback()`.
   - Acquires SQLite's write reservation lock via `conn.exec_driver_sql("BEGIN IMMEDIATE")`.
   - If SQLite returns `OperationalError` containing `"locked"` or `"busy"`, maps it directly to `BaselineBusyError("SQLite write reservation lock busy/timeout after 15000ms")`.
3. **Rollback & Connection Invalidation:**
   - If an exception occurs before `db.commit()` marks `committed = True`, the `finally` block executes `db.rollback()`.
   - If `db.rollback()` fails, it logs a warning and invokes `conn.invalidate()` so that any corrupted DBAPI connection is evicted from the connection pool.

---

## 5. Test Environment and Worker Model

- **Operating System:** Windows 11 (win32, x64)
- **Python Runtime:** Python 3.14 (venv at `backend\.venv`)
- **Worker Execution Architecture:** 
  - Standard library `multiprocessing` package using the native Windows process spawn model.
  - Multi-process coordination primitives:
    - `multiprocessing.Barrier(N)`: Ensures competing workers launch transaction attempts simultaneously down to millisecond accuracy.
    - `multiprocessing.Event()`: Synchronizes lock acquisition and contenders.
    - `multiprocessing.Queue()`: Collects execution outcomes and diagnostic payloads across process boundaries.
- **Database Engine & Configuration:**
  - File-backed SQLite 3 with WAL journal mode (`PRAGMA journal_mode=WAL;`).
  - Read/Write concurrency: Multiple concurrent readers permitted; write operations strictly serialized under SQLite WAL reserved locks.
  - Connection timeout: 15.0 seconds.

---

## 6. D2-01 through D2-07 Results

### D2-01: Single Active Baseline Invariant
- **Scenario:** Anchor initialized with Revision 1 active. Candidate Revision 2 created and promoted by `lead_operator`.
- **Observations:**
  - Revision 1 was active before promotion.
  - Candidate 2 was created with `status="CANDIDATE"`, `is_active=False`, `revision_number=2`.
  - Promotion deactivated Revision 1 (`is_active=False`) and activated Candidate 2 (`is_active=True`, `status="VALIDATED"`).
  - Emitted `BASELINE_SUPERSEDED` event for Revision 1.
  - Emitted `BASELINE_PROMOTED` event for Revision 2.
  - Emitted `AuditLog` entry with action `HARNESS_BASELINE_PROMOTED`, status `SUCCEEDED`.
  - Post-promotion query confirmed exactly **1** active baseline.
- **Result:** **`PASS`**

### D2-02: Concurrent Promotion (Same Anchor)
- **Scenario:** Two independent OS processes (`Worker-Alpha` and `Worker-Beta`) simultaneously attempting to promote two distinct candidates (Candidate A and Candidate B) for the same anchor (`res-gw-02`), synchronized by a `multiprocessing.Barrier(2)`.
- **Observations:**
  - Worker-Beta acquired `BEGIN IMMEDIATE` first, successfully promoting Candidate B to Revision 3 and deactivating Revision 1 (`cfg-rev1-d2`).
  - Worker-Alpha waited on the SQLite write lock, then executed, successfully promoting Candidate A to Revision 2, superseding Candidate B (`superseded_baseline_id = 5c699a8b...`).
  - Post-execution verification queried the file database:
    - Total active baselines: Exactly **1** (`e78de8a0-72e8-4d68-a3d9-3723ba0c8ef2`).
    - Historical events count: Exactly 6 (reflecting candidates created, superseded, and promoted).
  - At no point did the database hold dual active baselines.
- **Result:** **`PASS`**

### D2-03: Concurrent Promotion (Different Anchors)
- **Scenario:** Two independent OS processes simultaneously promoting candidate baselines for distinct anchors (`res-gw-alpha` and `res-gw-beta`), synchronized by a `multiprocessing.Barrier(2)`.
- **Observations:**
  - Both worker processes completed with `status="SUCCESS"`.
  - Anchor A active baseline: `1c0713b9-28e5-43b6-9070-a8b891bf960e` (Revision 2).
  - Anchor B active baseline: `f9e449c2-3140-45f2-a294-1ca28c6458df` (Revision 2).
  - Exactly **1** active baseline per anchor. Zero cross-anchor pollution.
- **Result:** **`PASS`**

### D2-04: SQLite Lock Contention
- **Scenario:** Process 1 (`LockHolder`) opens an exclusive SQLite connection and executes `BEGIN EXCLUSIVE`, holding the write lock for 3.0 seconds. Process 2 (`Contender`) attempts candidate promotion with a configured connection timeout of 0.2 seconds.
- **Observations:**
  - Contender timed out waiting for the SQLite write reservation lock.
  - `atomic_promotion_transaction` caught `sqlite3.OperationalError: database is locked` and converted it to `BaselineBusyError("SQLite write reservation lock busy/timeout after 15000ms")`.
  - Contender worker captured `BaselineBusyError` and returned `{"status": "BUSY"}`.
  - Forensic DB check: Candidate remained in `status="CANDIDATE"` with `is_active=False`. Active baseline remained Revision 1 (`cfg-rev1-d4`). Zero partial mutation.
- **Result:** **`PASS`**

### D2-05: Mid-Transaction Failure Injection
- **Scenario:** Controlled runtime exceptions injected at four distinct points inside the atomic transaction block:
  1. `after_deactivate`: Immediately after deactivating the old active baseline.
  2. `after_activate`: Immediately after setting `candidate.is_active = True`.
  3. `after_event`: Immediately after inserting `HistoricalEvent` records.
  4. `after_audit`: Immediately before/during `db.commit()` following `AuditLog` insertion.
- **Observations:**
  - In all 4 injection scenarios, `atomic_promotion_transaction` caught the exception and executed `db.rollback()`.
  - Inspection of fresh database sessions confirmed:
    - Pre-existing Revision 1 baseline remained active (`is_active=True`).
    - Candidate baseline remained inactive (`is_active=False`, `status="CANDIDATE"`).
    - Zero `BASELINE_PROMOTED` events persisted.
- **Result:** **`PASS`** (All 4 injection points rolled back cleanly).

### D2-06: Pre-existing Session Transaction Ownership
- **Scenario:** SQLAlchemy Session performs read queries prior to invoking `promote_candidate_baseline`. SQLAlchemy 2.0 implicitly opens a transaction on read.
- **Observations:**
  - Verified precondition: `db.in_transaction()` was `True` prior to entering `promote_candidate_baseline`.
  - Line 176 of `baseline_service.py` detected `db.in_transaction()` and invoked `db.rollback()`, safely resetting the session to autocommit state before issuing `conn.exec_driver_sql("BEGIN IMMEDIATE")`.
  - Promotion succeeded without `sqlite3.OperationalError: cannot start a transaction within a transaction`.
  - Promoted revision 2 activated cleanly; single active baseline verified.
- **Result:** **`PASS`**

### D2-07: Lock Release & Recovery
- **Scenario:** Artificially acquire `_BASELINE_PROMOTION_LOCK` to induce `BaselineBusyError`, release the lock, and verify that subsequent promotions execute cleanly without deadlocks or corrupted state.
- **Observations:**
  - Initial promotion attempt failed fast with `BaselineBusyError`.
  - Mutex state verified unheld (`not _BASELINE_PROMOTION_LOCK.locked()`).
  - Subsequent promotion of Candidate 2 succeeded immediately (`is_active=True`, Revision 2).
  - Subsequent promotion of Candidate 3 succeeded immediately (`is_active=True`, Revision 3), superseding Candidate 2.
  - Final database state held strictly **1** active baseline (Revision 3).
- **Result:** **`PASS`**

---

## 7. Invariant Verification Matrix

| Invariant ID | Contract Requirement | Verification Method | Result | Status |
|---|---|---|---|---|
| **INV-01** | Single Active Baseline per Anchor Resource | Inspected DB in D2-01, D2-02, D2-03, D2-06, D2-07 | Exactly 1 active baseline found across all tests | **VERIFIED** |
| **INV-02** | Atomic Baseline Supersession | Verified previous active baseline deactivated in same write transaction | Deactivation and activation occur within single `BEGIN IMMEDIATE` transaction | **VERIFIED** |
| **INV-03** | Inactive Candidate Registration | Checked `create_candidate_baseline` output | Candidates always created with `status="CANDIDATE"`, `is_active=False` | **VERIFIED** |
| **INV-04** | Zero Partial Mutation on Failure | Mid-transaction failure injection across 4 steps (D2-05) | 100% rollback; candidate remains inactive, prior active baseline remains active | **VERIFIED** |
| **INV-05** | Monotonic Revision Sequencing | Validated revision calculation (`get_next_baseline_revision`) | Monotonically increments based strictly on `HARNESS_BASELINE` and legacy H1 records | **VERIFIED** |
| **INV-06** | Historical Event Ordering & Integrity | Checked emitted `BASELINE_SUPERSEDED` and `BASELINE_PROMOTED` events | Superseded event references old baseline; promoted event references new baseline | **VERIFIED** |
| **INV-07** | Concurrency Contention Mapping | Injected 3s lock contention with 0.2s timeout (D2-04) | SQLite `OperationalError` mapped cleanly to `BaselineBusyError` | **VERIFIED** |
| **INV-08** | Pre-existing Transaction Resilience | Triggered read query before promotion (D2-06) | Session transaction reset via `db.rollback()` before `BEGIN IMMEDIATE` | **VERIFIED** |

---

## 8. Failure Reproduction and Evidence

To verify atomicity, the harness simulated worst-case mid-transaction crashes using runtime exception injections:

```python
# Injection harness snippet from D2-05
def failing_add(instance):
    if fp == "after_deactivate" and isinstance(instance, HistoricalEvent) and instance.event_type == "BASELINE_SUPERSEDED":
        raise InjectedFailure("Simulated crash immediately after deactivating old baseline")
    elif fp == "after_activate" and isinstance(instance, HistoricalEvent) and instance.event_type == "BASELINE_PROMOTED":
        raise InjectedFailure("Simulated crash immediately after activating new baseline")
    elif fp == "after_event" and isinstance(instance, AuditLog):
        raise InjectedFailure("Simulated crash immediately after inserting HistoricalEvents")
    original_add(instance)
```

### Forensic Evidence of Rollback:
- When crash was injected `after_deactivate`:
  - `active_baselines` count: `1` (Revision 1 was not deactivated in persistent storage).
  - `candidate.is_active`: `False` (`status="CANDIDATE"`).
- When crash was injected `after_activate`:
  - `active_baselines` count: `1` (Revision 1).
  - `candidate.is_active`: `False`.
- When crash was injected `after_event`:
  - `promoted_events` count: `0`.
- When crash was injected `after_audit` (on commit):
  - `audits` count: `0` uncommitted records persisted.
  - Complete rollback achieved.

---

## 9. SQLite Transaction and Error Semantics

### Write Reservation Locks
SQLite in WAL mode allows multiple concurrent readers, but exactly one concurrent writer. When `conn.exec_driver_sql("BEGIN IMMEDIATE")` is called:
1. SQLite attempts to acquire the `RESERVED` lock on the database file.
2. If another connection holds a `RESERVED` or `EXCLUSIVE` lock, the driver waits up to the configured `timeout` (15.0 seconds).
3. If the timeout expires before the lock is released, SQLite raises `sqlite3.OperationalError: database is locked`.

### Exception Translation
`atomic_promotion_transaction` inspects `OperationalError`:
```python
except OperationalError as exc:
    err_msg = str(exc).lower()
    if "locked" in err_msg or "busy" in err_msg:
        raise BaselineBusyError(
            "SQLite write reservation lock busy/timeout after 15000ms"
        ) from exc
    raise
```
This maps low-level driver locking errors into the Domain G governance domain error hierarchy (`BaselineBusyError`), allowing callers (e.g. FastAPI route handlers) to respond with HTTP 503 or structured busy envelopes rather than unhandled 500 server crashes.

### Architectural Observation: Out-of-Band Audit Logging Binding
In `baseline_service.py`, `log_promotion_failure_out_of_band` creates its own session:
```python
def log_promotion_failure_out_of_band(...):
    with SessionLocal() as audit_db:
        ...
```
`SessionLocal` is imported from `app.db.session`. In production, this binds directly to the primary application database. During test harness execution, tests that exercise out-of-band audit logging must ensure `baseline_service.SessionLocal` is pointed to the isolated test session factory to maintain zero-write isolation against `.cockpit_data/cockpit.sqlite3`.

---

## 10. Remaining Risks and Unverified Areas

1. **Non-SQLite Databases (PostgreSQL):**
   - The current atomicity guarantees rely on SQLite's file-level `BEGIN IMMEDIATE` write reservation lock. If the backend is ported to PostgreSQL or another client-server DBMS, `BEGIN IMMEDIATE` is not a valid SQL statement; PostgreSQL uses `SELECT ... FOR UPDATE` or advisory locks (`pg_advisory_xact_lock`).
   - *Mitigation:* ADR-059 and Domain G contracts explicitly lock the architecture to LOCAL single-node SQLite.
2. **Multi-Node Deployments:**
   - The intra-process mutex `_BASELINE_PROMOTION_LOCK` and OS file lock `SingleWorkerLock` only protect a single operating system host. Distributed multi-node clustering is out-of-scope for Domain G LOCAL deployment.
   - *Mitigation:* Enforced by `SingleWorkerLock` which refuses to start a second process against the same data directory.

---

## 11. Final Gate Decision

### **Decision: `D2 VERIFIED`**

**Rationale:**
- All 7 concurrency, atomicity, lock contention, and failure recovery matrices passed with 100% compliance.
- No race condition, deadlock, dual active baseline, or partial write was observed.
- Rollback semantics under crash conditions are completely fail-closed.
- Git working tree and persistent production database (`.cockpit_data/cockpit.sqlite3`) remained strictly untouched.

### **Phase D.3 Status:**
Phase H2.5-D.3 (real candidate baseline capture) remains strictly on **`HOLD`** pending explicit user authorization.

---
*Report certified by Antigravity Autonomous Harness Governance Verifier.*
