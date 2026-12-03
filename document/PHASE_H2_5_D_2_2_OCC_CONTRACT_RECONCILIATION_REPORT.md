# Phase H2.5-D.2.2 — OCC Contract & Deployment Boundary Reconciliation Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.2  
**Mode:** STRICT READ-ONLY CONTRACT & BOUNDARY RECONCILIATION  
**Predecessor:** H2.5-D.2 & H2.5-D.2.1  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Execution Authorization:** READ-ONLY CONTRACT RECONCILIATION ONLY (NO REMEDIATION)  

---

## 1. Executive Summary

Phase H2.5-D.2.2 establishes the definitive architectural reconciliation for the three core questions identified during the Phase H2.5-D.2.1 gate closure:

1. **OCC Ground Truth & Evidence Binding:** The contract **does** require that the active baseline revision remain unchanged between validation and promotion. An immutable candidate baseline is validated as a relative delta against a specific active baseline state. Promoting a candidate when the active baseline has shifted breaks epistemic evidence consistency.
2. **Deployment Boundary vs Service Boundary:** Single-worker deployment via `SingleWorkerLock` is a **runtime daemon constraint**, not an inherent service-layer invariant. A governance service cannot rely on host process topology to preserve transaction consistency.
3. **Stale Validation in Single-Worker Topology:** Critical architectural finding: **The stale validation race exists even within a single-worker server.** Because Phase 1 (`validate_candidate_baseline`) executes *before* acquiring `_BASELINE_PROMOTION_LOCK`, two interleaved requests within the same process can both validate against Revision 1, with the second request blindly superseding the first request's commit based on stale validation.

**Gate Closure:** This report formally specifies the OCC contract requirements to close the condition on `D2 CONDITIONALLY VERIFIED`. Implementation remediation is deferred to an authorized future step. Phase H2.5-D.3 remains strictly on **HOLD**.

---

## 2. Safety Boundary Verification

- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Working Tree:** All 11 modified files and untracked artifacts remain completely intact.
- **Database Safety:** Zero connections, transactions, or mutations were executed against `.cockpit_data/cockpit.sqlite3`. Zero test reruns were executed.

---

## 3. Question 1 — Does OCC Require Active Baseline Revision to Remain Constant?

### 3.1 Architectural Contract Authority (ADR-060 & B2 Contract Section 3)

ADR-060 Section 1 explicitly decouples:
- **`Last Known Good Baseline` (`VALIDATED`):** The ground truth reference against which all consumer drift is evaluated.
- **`Audit Snapshot` (`CANDIDATE`):** The captured state of the workspace at a specific point in time ($T_{\text{capture}}$).
- **`Drift Evidence`:** The cryptographic delta between the snapshot and the current active baseline.

In `PHASE_H2_5_B2_FINAL_CONTRACT_LOCK.md` Section 3, Cockpit ratified **Option A — Optimistic Evidence Validation**:
> *"When an operator submits a promotion request with `expected_evidence_digest`, the service re-verifies that the live audit digest at promotion time matches `expected_evidence_digest`... Digest matching proves that at the moment the verification audit ran, the workspace matched the operator's approved state."*

### 3.2 Epistemic Consequence of Baseline Shift

When Candidate A is evaluated in Phase 1:
- The drift audit evaluates which findings exist relative to the *currently active baseline* (e.g. Revision 1).
- The integrity score, gating rules, and drift acceptance records are validated against that specific baseline state.
- If another process or thread promotes Candidate B (Revision 2) before Candidate A commits, the ground truth of the workspace has materially shifted:
  1. The active baseline revision is now Revision 2, not Revision 1.
  2. The findings, dependencies, and evidence digest computed in Phase 1 were calculated against Revision 1.
  3. Promoting Candidate A without verifying that the active baseline has not shifted results in a **blind supersession**: Candidate A supersedes Revision 2, even though Candidate A was never evaluated against Revision 2.

### 3.3 Contract Conclusion

**Yes, the OCC contract strictly requires that the active baseline revision remain unchanged between validation and promotion.** 

Promoting a candidate when the active baseline has changed violates the core epistemic guarantee of Domain G: *A validated baseline must accurately reflect verified, non-stale workspace ground truth.*

---

## 4. Question 2 — Is Single-Worker Deployment an Enforceable Invariant or Runtime Constraint?

### 4.1 Topology Inspection

In the current implementation:
- `SingleWorkerLock` (in `backend/app/main.py` and `cli.py`) utilizes Windows `msvcrt.locking` on `.cockpit_data/cockpit.lock` to ensure only one Uvicorn HTTP server process runs at a time.
- If a second Uvicorn process starts, it encounters `SingleWorkerLockError` and exits during lifespan startup (`ABORT STARTUP`).

### 4.2 Architectural Limits of Process-Level Locking

1. **Non-HTTP Execution Paths:**  
   The domain service `promote_candidate_baseline` can be called from non-web contexts:
   - CLI administrative tools (`app/cli.py`).
   - Background automation scripts and harness scheduled runners.
   - Automated integration test suites.  
   `SingleWorkerLock` protects the web process lifespan, but does not prevent direct invocation of the service functions across distinct processes.
2. **Evolution Towards Phase 6 (ADR-056):**  
   ADR-056 establishes a migration path from SQLite to PostgreSQL repository abstractions in Phase 6. In a client-server database architecture, multiple backend instances are the norm. Relying on an OS-level file lock to prevent data inconsistency violates the repository abstraction boundary.
3. **Defense-in-Depth Principle:**  
   A core domain service in Domain G must be self-protecting. Transaction atomicity and optimistic concurrency must be enforced by the data model and transaction boundaries, not delegated entirely to the process supervisor.

### 4.3 Contract Conclusion

**Single-worker deployment is a runtime configuration constraint of the local HTTP daemon, NOT an inherent invariant of the Domain G governance service.**

The baseline lifecycle contract must provide optimistic concurrency protection at the database/service layer.

---

## 5. Question 3 — Must Stale Validation Be Rejected Even in Single-Worker Topologies?

### 5.1 Discovery of Intra-Worker Stale Validation Race

A critical insight emerges from examining the transaction structure of `promote_candidate_baseline()` in `baseline_service.py` ([baseline_service.py#L681-L730](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L681-L730)):

```python
def promote_candidate_baseline(...):
    # Phase 1: Read-Only Audit & Gating Evaluation (NO LOCKS HELD!)
    validation = validate_candidate_baseline(...)

    # Phase 2: Acquire Mutex
    if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False):
        raise BaselineBusyError(...)

    # Phase 3: Atomic Promotion Transaction under SQLite BEGIN IMMEDIATE
    with atomic_promotion_transaction(db) as conn:
        ...
```

Notice the critical ordering:
- **Phase 1 runs WITHOUT holding `_BASELINE_PROMOTION_LOCK`!**
- The mutex is acquired only in **Phase 2**.

### 5.2 The Interleaved Single-Worker Race Sequence

Even in a deployment with strictly **one** OS worker process, FastAPI processes concurrent requests asynchronously using threadpools or asyncio worker threads:

```
Thread 1 (Operator 1: Promote Cand A)        Thread 2 (Operator 2: Promote Cand B)
─────────────────────────────────────        ─────────────────────────────────────
T1: Enters Phase 1: validate_candidate_baseline
    - Reads active baseline: Revision 1
    - Computes drift audit (takes 300ms)
                                             T2: Enters Phase 1: validate_candidate_baseline
                                                 - Reads active baseline: Revision 1
                                                 - Computes drift audit (takes 300ms)
T3: Finishes Phase 1 (valid against Rev 1)
T4: Enters Phase 2: Acquires _BASELINE_PROMOTION_LOCK
T5: Enters Phase 3: atomic_promotion_transaction
    - BEGIN IMMEDIATE acquired
    - Deactivates Rev 1
    - Promotes Cand A -> Revision 2 (ACTIVE)
    - Commits & releases write lock
T6: Releases _BASELINE_PROMOTION_LOCK
                                             T7: Finishes Phase 1 (validated against Rev 1!)
                                             T8: Enters Phase 2: Acquires _BASELINE_PROMOTION_LOCK!
                                                 (Lock is now FREE because Thread 1 released it!)
                                             T9: Enters Phase 3: atomic_promotion_transaction
                                                 - BEGIN IMMEDIATE acquired
                                                 - Re-queries Cand B (still CANDIDATE)
                                                 - Queries active baseline -> Finds Revision 2!
                                                 - Deactivates Revision 2!
                                                 - Promotes Cand B -> Revision 3 (ACTIVE)!
                                                 - Commits & releases write lock
```

### 5.3 Forensic Analysis of the Race

In the trace above:
- Both requests executed on the **same server process**.
- Both requests acquired the mutex sequentially (no deadlock, no `BaselineBusyError`).
- At $T_7$, Thread 2 completed validation against **Revision 1**.
- At $T_9$, Thread 2 superseded **Revision 2**, which it **never evaluated**!
- Thread 2 promoted Candidate B based entirely on stale Phase 1 validation!

### 5.4 Contract Conclusion

**Yes, stale validation MUST be rejected fail-closed at the service layer.** 

Because Phase 1 validation runs before mutex acquisition, single-worker deployment does NOT prevent stale validation supersession. An explicit OCC verification gate inside the Phase 3 write transaction is mandatory.

---

## 6. Target OCC Specification for Future Remediation

To close this concurrency boundary without destabilizing the system, the following bounded contract specification is ratified for future implementation:

```mermaid
flowchart TD
    A[Phase 1: validate_candidate_baseline] -->|Captures validated_active_revision| B[Phase 2: Acquire Mutex]
    B --> C[Phase 3: BEGIN IMMEDIATE Write Lock]
    C --> D[Re-query Candidate Status == CANDIDATE]
    D --> E[Re-query Current Active Baseline]
    E --> F{current_active.revision == validated_active_revision?}
    F -- No: Stale Validation Detected --> G[Rollback & Raise BaselineConflictError 409]
    F -- Yes: Ground Truth Stable --> H[Atomic Deactivate Old + Activate Candidate]
    H --> I[Insert HistoricalEvents & AuditLog]
    I --> J[Commit & Release Locks]
```

### 6.1 Required Verification Logic (Phase 3)

Inside `with atomic_promotion_transaction(db) as conn:`:

1. **Pre-Lock Capture (Phase 1):**
   `validated_active_revision = validation.get("active_baseline_revision")`
2. **Write-Lock Assertion (Phase 3):**
   ```python
   current_active_rev = active_baseline.revision_number if active_baseline else None
   if current_active_rev != validated_active_revision:
       raise BaselineConflictError(
           message=(
               f"Active baseline shifted from revision #{validated_active_revision} "
               f"to #{current_active_rev} during promotion; candidate must be re-validated."
           ),
           error_code="E_ACTIVE_BASELINE_SHIFTED",
           validated_revision=validated_active_revision,
           current_revision=current_active_rev,
       )
   ```
3. **Error Mapping:**
   `BaselineConflictError` maps to `HTTP 409 Conflict`, prompting the operator to re-audit against the newly active baseline.

---

## 7. Reconciled Status Summary

| Area | Contract Ratification | Status |
|---|---|---|
| **Single-Active Invariant** | Exactly 1 active baseline per anchor enforced under SQLite `BEGIN IMMEDIATE` | **VERIFIED** |
| **Transaction Rollback** | 100% rollback on mid-transaction crashes across all mutation points | **VERIFIED** |
| **Contention Recovery** | Mutex and database locks release cleanly; subsequent promotions succeed | **VERIFIED** |
| **Timeout Reporting** | Hardcoded `15000ms` exception message is a cosmetic reporting defect | **DOCUMENTED DEFECT** |
| **Session Ownership** | `db.rollback()` resets implicit deferred read transactions; caller must supply clean session | **DOCUMENTED CONSTRAINT** |
| **OCC Ground Truth** | Stale pre-lock validation supersession identified and formally specified | **CONTRACT RATIFIED** |
| **Deployment Boundary** | Service-layer OCC check required; cannot rely on single-worker topology | **BOUNDARY LOCKED** |

---

## 8. Final Gate Decision

### **Decision: `D2 CONDITIONALLY VERIFIED` (OCC CONTRACT RECONCILED)**

1. **Gate Acceptance:** The H2.5-D.2 physical atomicity and transaction stress verification is accepted with documented conditions.
2. **Contract Alignment:** The OCC contract and deployment boundaries are formally reconciled and locked in this document.
3. **No Implementation Authorization:** No source code was altered during this phase.
4. **Phase D.3 Status:** Phase H2.5-D.3 (real candidate baseline capture) remains strictly on **`HOLD`**.

---
*Report certified by Antigravity Autonomous Harness Governance Reconciler.*
