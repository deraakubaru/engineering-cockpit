# Phase H2.5-D.2.3.8 — Final Legacy Identity, Query Symmetry & OCC Inventory Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.8  
**Mode:** STRICT READ-ONLY FINAL RECONCILIATION  
**Predecessors:** H2.5-D.2 through H2.5-D.2.3.7  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND FINAL RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Safety Boundary & Git Preservation Evidence

Direct inspection immediately prior to report compilation confirms:
- **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Strictly unmodified).
- **Working Tree State:** All 11 pre-existing modified tracked files from predecessor phases and all untracked artifacts remain completely undisturbed (`git status --short` verified).
- **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never connected to, opened, queried, or modified. Zero queries and zero transactions were executed against persistent data.
- **Strict Read-Only Execution:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified during Phase H2.5-D.2.3.8.

---

## 2. Executive Summary & Inspected Source Evidence

Phase H2.5-D.2.3.8 establishes the final, unambiguous reconciliation of Domain G baseline concurrency and identity governance:
1. **Legacy H1 Predicate Exclusivity:** Evaluated historical creation paths; officially ratifies **`LEGACY PREDICATE NOT PROVEN — FAIL CLOSED`**. The heuristic predicate cannot be proven exclusive by database schema; therefore, encountering any active baseline that satisfies the legacy predicate strictly fails closed with `E_LEGACY_BASELINE_UNVERIFIABLE` (HTTP 409).
2. **Phase 1 / Phase 3 Query Symmetry:** Proves complete semantic alignment between read-only audit lookup (`validate_candidate_baseline`) and in-transaction CAS lookup (`promote_candidate_baseline`). Both enforce identical workspace, anchor, `is_active`, and `is_harness_baseline` filtering.
3. **Mutation Boundary & Supersession:** Traces every database write path under `BEGIN IMMEDIATE`. Proves that supersession and deactivation operate exclusively on the single filtered active baseline (`current_active`), with zero bulk updates, zero non-baseline mutation, and guaranteed transaction rollback on failure.
4. **Failure Audit Timeout Semantics:** Establishes that the SQLite driver timeout is 15 seconds (`connect_args={"timeout": 15}` $\implies$ `PRAGMA busy_timeout = 15000;`). Confirms that no separate 2-second audit timeout currently exists in code. Clarifies that the 15s timeout bounds SQLite lock waits, not overall function execution.
5. **Exact OCC Inventory Arithmetic:** Fully reconciles the test inventory into 57 Single-Process Test Specifications, 5 Multi-Process Test Specifications, and 2 Policy Assertions (64 total unique entries) with exact arithmetic:
   $$\mathbf{57 + 5 + 2 = 64}$$
6. **Rigorous Evidence Classification:** Explicitly labels every major finding as `MODEL_INSPECTION`, `SOURCE_INSPECTION`, `DISPOSABLE_EXPERIMENT`, `TEST_SPECIFICATION`, `POLICY_ASSERTION`, or `UNVERIFIED`.

---

## 3. Reconciliation A — Legacy H1 Predicate Exclusivity

### 3.1 Historical H1 Creation Path & Payload Structure
- **Source Inspection:** `backend/app/domains/governance/harness_mapper.py` ([harness_mapper.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/harness_mapper.py#L460-L483)):
  ```python
  candidate_payload = {
      "status": "CANDIDATE",
      "snapshot_hash": snapshot_hash,
      "integrity_score": integrity_score,
      "actor": actor,
      "captured_at": now.isoformat(),
      "summary": graph["summary"],
      "note": note or "Initial candidate baseline captured via Phase H1 discovery",
      "consumers_mapped": [c["canonical_name"] for c in graph["consumers"] if not c["is_unassigned"]],
      "unassigned_consumers": [c["canonical_name"] for c in graph["unassigned_consumers"]],
  }
  ```
- **Payload Shape:**
  1. `config_type` was omitted (evaluates to `None`).
  2. `schema_version` was omitted (evaluates to `None`).
  3. `status` was `"CANDIDATE"` (or `"VALIDATED"` post-promotion).
  4. `snapshot_hash` was a 64-char hex SHA-256 string.
  5. `summary` was a non-null dictionary.
  6. `revision_number` was sequential starting from 1 (typically 1 or 2).

### 3.2 Exclusivity Analysis across All System Paths
- **Inspection of Non-Baseline Creators:**
  - `scanner.py` (L684): Creates PHP toolchain `ResourceConfig(revision_number=1, config_payload={"toolchain_binary_path": ..., "framework": "Laravel", "read_only_git": True})`. Does not have `status`, `snapshot_hash`, or `summary`.
  - `manager.py` (L609): Creates generic resource configurations via `create_config_revision()`. Allows arbitrary JSON dictionaries.
- **Vulnerability / Non-Exclusivity Surface:** While existing scanner code does not emit `status` or `snapshot_hash`, `ResourceConfig` lacks a database-level column discriminator. An arbitrary runtime configuration created via `create_config_revision()` could structurally resemble a legacy H1 record if revision is $\le 2$ and keys match.
- **Cryptographic Absence:** Legacy H1 baselines did not persist the cryptographic preimage required to independently recompute CCBH-1.

### 3.3 Authoritative Decision
**Decision: `LEGACY PREDICATE NOT PROVEN — FAIL CLOSED`**

**Governance Rules:**
1. The predicate `is_legacy_h1_baseline_predicate()` is a structural heuristic, not an exclusive cryptographic identity.
2. Because exclusivity cannot be proven by relational schema or cryptographic preimage, any promotion encountering an active baseline matching `is_legacy_h1_baseline()` **strictly fails closed with `E_LEGACY_BASELINE_UNVERIFIABLE` (HTTP 409)**.
3. Modern baselines are immune from this failure because modern baselines require explicit `config_type == "HARNESS_BASELINE"` and verified CCBH-1 recomputed hashes.
4. Active workspaces anchored to legacy H1 baselines (such as `anyar-retail-daily-app` Revision 2) cannot be automatically superseded; they require an explicit operator migration ceremony before a modern baseline can be promoted.

---

## 4. Reconciliation B — Phase 1 / Phase 3 Query Symmetry

A side-by-side comparison of active baseline retrieval demonstrates 100% semantic symmetry between Phase 1 (read-only audit) and Phase 3 (write transaction CAS):

| Dimension | Phase 1 (`validate_candidate_baseline`) | Phase 3 (`promote_candidate_baseline`) | Evidence Class | Symmetry Assessment |
|---|---|---|---|---|
| **Workspace Scope** | `ResourceConfig.workspace_id == workspace_id` | `ResourceConfig.workspace_id == snapshot.workspace_id` | `SOURCE_INSPECTION` | Perfectly Identical |
| **Anchor Resource Scope** | `ResourceConfig.resource_id == anchor_id` | `ResourceConfig.resource_id == snapshot.anchor_resource_id` | `SOURCE_INSPECTION` | Perfectly Identical |
| **`is_active` Condition** | `ResourceConfig.is_active == True` | `ResourceConfig.is_active == True` | `SOURCE_INSPECTION` | Perfectly Identical |
| **Active Query Execution** | `.all()` (fetches all active rows for anchor) | `.all()` (fetches all active rows under lock) | `SOURCE_INSPECTION` | Symmetrical |
| **Baseline Discriminator** | `[c for c in rows if is_harness_baseline(c)]` | `[c for c in rows if is_harness_baseline(c)]` | `SOURCE_INSPECTION` | Identical Helper Function |
| **Legacy H1 Handling** | Identified via `is_legacy_h1_baseline(c)` | Re-verified via `is_legacy_h1_baseline(c)` $\implies$ fails closed with `E_LEGACY_BASELINE_UNVERIFIABLE` | `SOURCE_INSPECTION` | Symmetrical Fail-Closed |
| **Cardinality Enforcement** | `len(active_baselines) > 1 \implies \text{BLOCKED}` (`E_ACTIVE_BASELINE_CARDINALITY_VIOLATION`) | `len(active_baselines) > 1 \implies \text{raise 409}` (`E_ACTIVE_BASELINE_CARDINALITY_VIOLATION`) | `SOURCE_INSPECTION` | Symmetrical Boundary |
| **Identity Capture & Check** | Captures `active_baseline_id` & `active_baseline_revision` in snapshot (or `None` if empty) | Asserts `current_active.id == snapshot.active_baseline_id` and revision match (or both `None`) | `SOURCE_INSPECTION` | Symmetrical CAS |

### First-Baseline Verification:
- **Phase 1:** If 0 active `HARNESS_BASELINE` records exist (even if active non-baseline records exist), `active_baseline_rows` evaluates to `[]`. Snapshot records `active_baseline_id = None`, `active_baseline_revision = None`.
- **Phase 3:** Re-evaluates `active_baseline_rows`. Finds `[]`. `current_active = None`. Compares: `snapshot.active_baseline_id is None` and `current_active is None` $\implies$ Success. Candidate is promoted as Revision 1.
- **Race Protection:** If a concurrent worker activates a baseline before lock acquisition, `current_active is not None`, triggering `E_ACTIVE_BASELINE_APPEARED` (HTTP 409). Unrelated active configurations do not trigger this conflict.

---

## 5. Reconciliation C — Mutation Boundary & Supersession Trace

All database mutations occur strictly inside `atomic_promotion_transaction(db)` under SQLite `BEGIN IMMEDIATE`:

```
[Write Reservation BEGIN IMMEDIATE Acquired]
   │
   ├── Step 14: Supersession (ONLY if current_active is not None)
   │     ├── current_active.is_active = False           [Mutates ONLY filtered active baseline]
   │     └── db.add(HistoricalEvent(BASELINE_SUPERSEDED)) [Payload explicitly links superseded_id]
   │
   ├── Step 15: Candidate Activation
   │     ├── current_cand.is_active = True             [Mutates ONLY candidate record]
   │     ├── cand_payload["status"] = "VALIDATED"       [Transitions candidate status]
   │     ├── cand_payload["promoted_at"] = now_cas      [Records promotion timestamp]
   │     └── current_cand.config_payload = cand_payload
   │
   ├── Step 16: Promotion Historical Event
   │     └── db.add(HistoricalEvent(BASELINE_PROMOTED))  [Payload links new baseline ID/hash]
   │
   ├── Step 17: Success Audit Log
   │     └── db.add(AuditLog(HARNESS_BASELINE_PROMOTED)) [Records execution_status="SUCCEEDED"]
   │
   └── Step 18: Commit OR Step 19 Rollback
         ├── On Success: Transaction commits atomically.
         └── On Failure: context manager triggers db.rollback(); ALL in-memory mutations discarded.
```

### Invariant Proofs:
1. **Exclusivity of Superseded Record:** Line 512 (`current_active.is_active = False`) executes exclusively on `current_active`, which was extracted from `active_baseline_rows[0]`. Zero bulk `UPDATE` statements exist.
2. **Immunity of Non-Baseline Rows:** Active non-baseline configurations (e.g., PHP runtime configs) are filtered out prior to Step 14. Their `is_active` remains `True` and their payloads remain completely untouched.
3. **First-Baseline Invariant:** If `current_active is None`, Step 14 is skipped entirely. No deactivation occurs and no `BASELINE_SUPERSEDED` event is emitted.
4. **Failure Rollback:** If any CAS assertion, temporal check, or flush fails during Steps 5–17, `atomic_promotion_transaction` executes `db.rollback()` in its `finally:` block. The database returns to its pre-transaction state with zero lifecycle mutations.

---

## 6. Reconciliation D — Failure Audit Timeout Semantics

### 6.1 Engine & Connection Analysis (`SOURCE_INSPECTION`)
- Inspection of `backend/app/db/session.py`:
  `engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 15}, future=True)`
- Python's standard library `sqlite3` driver maps `timeout: 15` directly to SQLite's internal busy handler (`sqlite3_busy_timeout(15000)`).
- `log_promotion_failure_out_of_band()` executes inside `with SessionLocal() as audit_db:`, which allocates an independent connection outside the main transaction.

### 6.2 Binding Timeout Contract
1. **Scope of SQLite Driver Timeout:** The 15-second driver timeout bounds **SQLite lock contention** during `audit_db.commit()`. It does *not* represent a guaranteed bound on total function duration, connection pool checkout, process scheduling, or external logging handlers.
2. **No Existing 2-Second Timeout:** Source inspection proves that **no 2-second audit timeout currently exists in the codebase**. Any claim of an existing 2-second timeout is unsupported.
3. **Future Implementation Optimization:** During the authorized implementation phase, bounding failure audit latency under contention to 2 seconds by executing `audit_db.connection().exec_driver_sql("PRAGMA busy_timeout = 2000;")` is documented as an implementation requirement, not an existing guarantee.
4. **Authoritative Error Preservation:** Failure audit is strictly best-effort. Whether the audit succeeds, times out after 15s, or raises an exception, the failure is caught and logged (`logger.error` / `logger.exception`). **The primary promotion error (`BaselineConflictError`, `BaselineBusyError`, `BaselineGatingError`, or raw `OperationalError`) is re-raised completely unmasked and unaltered.**

---

## 7. Reconciliation E — Comprehensive OCC Test Inventory & Arithmetic

The OCC test inventory is cataloged into three distinct classes with unique identifiers, exact arithmetic, and explicit execution statuses.

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ RECONCILED OCC TEST INVENTORY ARITHMETIC                                        │
├───────────────────────────────────────────────────────────────────┬─────────────┤
│ Class 1: Executable Single-Process Runtime Test Specifications    │ 57 Tests    │
│ Class 2: Multi-Process Specification Contracts                    │ 5 Contracts │
│ Class 3: Policy & Architecture Assertions                         │ 2 Assertions│
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ TOTAL UNIQUE INVENTORY ENTRIES                                    │ 64 Entries  │
└───────────────────────────────────────────────────────────────────┴─────────────┘
                              57 + 5 + 2 = 64
```

### Class 1: Executable Single-Process Runtime Test Specifications (57 Tests)
*Status: `TEST_SPECIFICATION` — Unexecuted during Read-Only Phase; To Be Executed in Authorized Implementation*

| Test ID | Objective | Injected Condition | Expected Code / Outcome | HTTP | Evidence Class |
|---|---|---|---|---|---|
| **OCC-01** | Uncontended Promotion | Clean Rev 1 active; valid Candidate A | *Success* | 200 | `TEST_SPECIFICATION` |
| **OCC-02A**| Same-Process Mutex Contention | Worker 2 invokes while Worker 1 holds mutex | `BaselineBusyError` | 409 | `TEST_SPECIFICATION` |
| **OCC-02B**| Same-Process Stale Snapshot | Worker 2 promotes with stale snapshot post-commit | `E_ACTIVE_BASELINE_SHIFTED` | 409 | `TEST_SPECIFICATION` |
| **OCC-05** | Candidate Vanished | Candidate deleted during Phase 2 pause | `E_CANDIDATE_NOT_FOUND` | 409 | `TEST_SPECIFICATION` |
| **OCC-06** | Candidate Status Shifted | Candidate status updated to `REJECTED` | `E_CANDIDATE_STATUS_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-07** | Candidate Revision Mutated | Candidate `revision_number` edited in DB | `E_CANDIDATE_REVISION_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-08** | Candidate Anchor Mutated | Candidate `resource_id` re-pointed to other | `E_CANDIDATE_SCOPE_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-09** | Candidate Already Active | Candidate marked `is_active=True` externally | `E_CANDIDATE_ALREADY_ACTIVE` | 409 | `TEST_SPECIFICATION` |
| **OCC-10** | Candidate Payload Tampered | Payload key edited; stored hash unchanged | `E_CANDIDATE_HASH_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-11** | Active Baseline Deleted | Active baseline deleted during Phase 2 pause | `E_ACTIVE_BASELINE_DISAPPEARED` | 409 | `TEST_SPECIFICATION` |
| **OCC-12** | Active Baseline Superseded | Another promotion commits Revision 2 | `E_ACTIVE_BASELINE_SHIFTED` | 409 | `TEST_SPECIFICATION` |
| **OCC-13A**| Non-Baseline Mutation Immunity | Active baseline + active non-baseline on anchor | *Success*; non-baseline stays active | 200 | `TEST_SPECIFICATION` |
| **OCC-13B**| First-Baseline with Non-Baseline| Zero active baselines; active non-baseline present| *Success*; candidate promoted as Rev 1 | 200 | `TEST_SPECIFICATION` |
| **OCC-13C**| Cardinality Immunity Non-Baseline| Multiple active non-baselines + 1 active baseline | *Success*; no cardinality error | 200 | `TEST_SPECIFICATION` |
| **OCC-14A**| Reconciled Same-Process Contention| WS-A promotes while WS-B holds mutex | `BaselineBusyError` | 409 | `TEST_SPECIFICATION` |
| **OCC-15A**| CAS Failure Audit Persistence | Injected CAS failure; audit DB uncontended | `BaselineConflictError`; audit row written | 409 | `TEST_SPECIFICATION` |
| **OCC-15B**| CAS Failure Audit Contention | Injected CAS failure; audit DB write error | Primary `BaselineConflictError` intact | 409 | `TEST_SPECIFICATION` |
| **OCC-16** | Modern Active Payload Mutated | Active payload changed; hash unchanged | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-17** | Modern Active Hash Mutated | Active stored hash edited; payload intact | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-18** | Legacy H1 Active Boundary | Active baseline is Legacy H1 Rev 2 | `E_LEGACY_BASELINE_UNVERIFIABLE` | 409 | `TEST_SPECIFICATION` |
| **OCC-19** | Candidate Evidence Mismatch | Candidate bound digest $\neq$ live digest | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 | `TEST_SPECIFICATION` |
| **OCC-20** | Acceptance Record Altered | Acceptance rationale edited in candidate | `E_ACCEPTANCE_BINDING_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-21** | Acknowledgment Altered | Ack limitation category altered in DB | `E_ACKNOWLEDGMENT_BINDING_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-22** | Acceptance Digest Mismatch | Acceptance bound to old evidence digest | `E_ACCEPTANCE_EVIDENCE_DESYNCHRONIZED` | 409 | `TEST_SPECIFICATION` |
| **OCC-23** | Acknowledgment Digest Mismatch| Ack bound to foreign evidence digest | `E_ACKNOWLEDGMENT_EVIDENCE_DESYNCHRONIZED` | 409 | `TEST_SPECIFICATION` |
| **OCC-24** | URN-Set Digest Tampered | Covered finding modified; digest untouched | `E_URN_SET_DIGEST_MISMATCH` | 409 | `TEST_SPECIFICATION` |
| **OCC-25** | Duplicate Active Rows Detected | 2 active `HARNESS_BASELINE` rows seeded | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 | `TEST_SPECIFICATION` |
| **OCC-26** | Duplicate Active (One Matching)| 2 active baselines seeded; 1 matches snapshot | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 | `TEST_SPECIFICATION` |
| **OCC-27** | Zero Lifecycle Mutation Invariant| Inspect DB state after failed promotion | Zero baseline/event mutations; primary 409 | 409 | `TEST_SPECIFICATION` |
| **OCC-28** | Candidate Hash & Payload Shifted| Both altered consistently after Phase 1 | `E_CANDIDATE_HASH_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-29** | Malformed Payload Types | Raw float injected into candidate payload | `E_CANDIDATE_HASH_MUTATED` | 409 | `TEST_SPECIFICATION` |
| **OCC-30** | Fresh Validation After Conflict | Re-run validation after OCC-02B conflict | *Success* | 200 | `TEST_SPECIFICATION` |
| **OCC-31** | Option D: Live Evidence Shifted | Route modified on disk post-Phase 1 | *Option D Ratified* ($T_{\text{eval}}$ bound) | 200 | `TEST_SPECIFICATION` |
| **OCC-32** | Option D: Evidence Shift in Mutex| Route modified on disk during mutex hold | *Option D Ratified* ($T_{\text{eval}}$ bound) | 200 | `TEST_SPECIFICATION` |
| **OCC-33** | Candidate Bound Digest Altered | Candidate bound digest $\neq$ snapshot | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 | `TEST_SPECIFICATION` |
| **OCC-34** | Expected Digest Desynchronized | Operator sends expected $\neq$ live digest | `E_DIGEST_DESYNCHRONIZED` | 409 | `TEST_SPECIFICATION` |
| **OCC-35** | Acceptance Expired at Audit | `expires_at` past timestamp during Phase 1 | `E_ACCEPTANCE_EXPIRED_VALIDATION` | 409 | `TEST_SPECIFICATION` |
| **OCC-36** | Acceptance Expired in Mutex Queue| `expires_at` passes while waiting for lock | `E_ACCEPTANCE_EXPIRED_PRE_COMMIT` | 409 | `TEST_SPECIFICATION` |
| **OCC-37** | Non-UTC Valid Offset Handled | `expires_at` has valid `+07:00` offset | *Success* (Normalized to UTC) | 200 | `TEST_SPECIFICATION` |
| **OCC-38** | Naive Timestamp (Acceptance) | `expires_at` lacks timezone offset | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 | `TEST_SPECIFICATION` |
| **OCC-39** | Malformed Timestamp (Acceptance)| `expires_at` is invalid string `not-a-date` | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 | `TEST_SPECIFICATION` |
| **OCC-40** | Snapshot Immutability Integrity | Test attempts `snapshot.candidate_id = "x"` | `FrozenInstanceError` | N/A | `TEST_SPECIFICATION` |
| **OCC-41** | Same-Process Different-Anchor | Anchor 1 holds mutex; Anchor 2 attempts | `BaselineBusyError` | 409 | `TEST_SPECIFICATION` |
| **OCC-44** | Guaranteed Mutex Release | Inject exception during Phase 3 | `BaselineConflictError`; mutex released | 409 | `TEST_SPECIFICATION` |
| **OCC-45** | OperationalError Propagation | Injected disk I/O error (`SQLITE_IOERR`) | `OperationalError` re-raised (not 409) | 500 | `TEST_SPECIFICATION` |
| **OCC-46A**| Evidence Age Boundary Valid | Elapsed time since validation is exactly 3600s | *Success* | 200 | `TEST_SPECIFICATION` |
| **OCC-46B**| Evidence Age Stale Rejection | Elapsed time since validation is 3601s | `E_EVIDENCE_VALIDATION_STALE` | 409 | `TEST_SPECIFICATION` |
| **OCC-47** | Future Snapshot Timestamp Rejected| `evaluated_at` is 60s in the future | `E_EVIDENCE_TIMESTAMP_IN_FUTURE` | 409 | `TEST_SPECIFICATION` |
| **OCC-48** | Factory Active Baseline Consistency| Invalid nullable active baseline combinations | `ValueError` | N/A | `TEST_SPECIFICATION` |
| **OCC-49** | Factory Scalar Type Enforcement | Non-scalar or boolean passed for integer | `TypeError` | N/A | `TEST_SPECIFICATION` |
| **OCC-50A**| Gating Rejection Audit Success | Gating blocked; audit DB uncontended | `BaselineGatingError`; audit row written | 400 | `TEST_SPECIFICATION` |
| **OCC-50B**| Gating Rejection Audit Contention| Gating blocked; audit DB write error | Primary `BaselineGatingError` intact | 400 | `TEST_SPECIFICATION` |
| **OCC-51** | Audit Logger Exception Non-Masking| Audit helper raises unexpected exception | Primary `BaselineConflictError` intact | 409 | `TEST_SPECIFICATION` |
| **OCC-52A**| Malformed Evaluated_at Rejected | `evaluated_at` is invalid string | `E_EVIDENCE_TIMESTAMP_MALFORMED` | 400 | `TEST_SPECIFICATION` |
| **OCC-52B**| Naive Evaluated_at Rejected | `evaluated_at` lacks timezone offset | `E_EVIDENCE_TIMESTAMP_NAIVE` | 400 | `TEST_SPECIFICATION` |
| **OCC-53A**| Malformed Expires_at Rejected | `expires_at` is invalid string | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 | `TEST_SPECIFICATION` |
| **OCC-53B**| Naive Expires_at Rejected | `expires_at` lacks timezone offset | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 | `TEST_SPECIFICATION` |

### Class 2: Multi-Process Specification Contracts (5 Contracts)
*Status: `TEST_SPECIFICATION` — Multi-Process Simulation Contract*

| Contract ID | Objective | Injected Condition | Expected Behavior | Evidence Class |
|---|---|---|---|---|
| **OCC-03** | Multi-Process Stale Snapshot Race | P1 & P2 sync at mp.Barrier; P1 commits | P1 commits; P2 fails CAS with `E_ACTIVE_BASELINE_SHIFTED` | `TEST_SPECIFICATION` |
| **OCC-04** | Multi-Process Empty-Set First Baseline | 2 processes promote on 0 active baselines | Exactly 1 active baseline created; P2 fails CAS with `E_ACTIVE_BASELINE_APPEARED` | `TEST_SPECIFICATION` |
| **OCC-14B**| Multi-Process Sequential Commit | Process 1 (WS-A) & Process 2 (WS-B) write DB | Both commit sequentially via SQLite `BEGIN IMMEDIATE` if acquired within 15s | `TEST_SPECIFICATION` |
| **OCC-42** | Multi-Process Writer Lock Timeout | Process 1 holds write lock $> 15000\text{ms}$ | SQLite busy_timeout triggers in P2; P2 raises `BaselineBusyError` (409) | `TEST_SPECIFICATION` |
| **OCC-43** | External Writer Audit Contention | Writer lock held while failure audit runs | Primary 409 preserved; audit failure swallowed & logged | `TEST_SPECIFICATION` |

### Class 3: Policy & Architecture Assertions (2 Assertions)
*Status: `POLICY_ASSERTION` — Binding Domain Governance Rule*

| Policy ID | Topic | Invariant & Scope | Evidence Class |
|---|---|---|---|
| **OCC-POLICY-01** | Option D Ratification | Baseline promotion guarantees consistency against evidence evaluated at $T_{\text{eval}}$, bounded by `MAX_EVIDENCE_VALIDATION_AGE_SECONDS = 3600`. Zero live disk rescans at commit. | `POLICY_ASSERTION` |
| **OCC-POLICY-02** | PostgreSQL Concurrency Target | Anchor-row serialization (`SELECT ... FROM resources FOR UPDATE`) combined with partial unique index constraint (`is_active = True`). | `POLICY_ASSERTION` |

---

## 8. Reconciliation F — Evidence Classification Summary

| Major Finding / Architectural Claim | Evidence Class | Justification / Source Evidence |
|---|---|---|
| Absence of `config_type` column on `ResourceConfig` | `MODEL_INSPECTION` | Inspected SQLAlchemy `ResourceConfig.__table__.columns` in `models.py`. |
| Historical H1 snapshot shape & missing discriminator | `SOURCE_INSPECTION` | Inspected `harness_mapper.py` L460–483 and `test_phase_h1_harness_mapping.py`. |
| Exclusivity decision (`LEGACY PREDICATE NOT PROVEN`) | `SOURCE_INSPECTION` / `POLICY_ASSERTION` | Rigorous architectural deduction from multi-module creation paths. |
| Phase 1 vs Phase 3 query symmetry matrix | `SOURCE_INSPECTION` | Line-by-line comparison of `validate_candidate_baseline` & `promote_candidate_baseline`. |
| Mutation boundary & single-record supersession | `SOURCE_INSPECTION` | Step-by-step code trace of write transaction under `BEGIN IMMEDIATE`. |
| `is_harness_baseline` Python predicate logic | `DISPOSABLE_EXPERIMENT` | Executed ephemeral classification script on test instances. |
| SQLite driver 15s timeout & `busy_timeout=15000` | `SOURCE_INSPECTION` + `DISPOSABLE_EXPERIMENT` | Verified engine connect_args in `session.py` and SQLite pragma query. |
| Absence of 2-second audit timeout in code | `SOURCE_INSPECTION` | Grep across repository confirmed 2s timeout does not exist. |
| Python 3.14 `sqlite_errorcode` (5, 6) & `sqlite_errorname` | `DISPOSABLE_EXPERIMENT` | Direct inspection of `sqlite3.OperationalError` attributes in active venv. |
| Unit Test Inventory (OCC-01 to OCC-53B) | `TEST_SPECIFICATION` | Formally specified test cases; unexecuted during read-only phase. |
| Multi-Process Contracts (OCC-03, 04, 14B, 42, 43) | `TEST_SPECIFICATION` | Multi-process specifications; unexecuted during read-only phase. |
| Option D 3600s TTL Policy | `POLICY_ASSERTION` | Binding operator ratification recorded in H2.5-D.2.3.5. |
| PostgreSQL Target Concurrency Design | `POLICY_ASSERTION` | Ratified architecture blueprint for future database migration. |
| Bounded 2s Audit Timeout Latency Guarantee | `UNVERIFIED` | Documented as an implementation requirement, not an existing guarantee. |

---

## 9. Remaining Implementation Risks and Assumptions

1. **Implementation Execution Scope:** The 57 unit tests and 5 multi-process test specifications must be implemented in `backend/tests/test_phase_h2_5_occ_remediation.py` and executed against disposable SQLite databases during the authorized implementation phase.
2. **Phase H1 Legacy Active Baselines:** In workspaces anchored to an active Phase H1 baseline, promoting a modern candidate without an operator migration ceremony will fail closed with `E_LEGACY_BASELINE_UNVERIFIABLE`. This is a deliberate, fail-closed security boundary.
3. **Four-File Implementation Allowlist:** Implementation remains strictly restricted to the 4 approved files:
   1. `backend/app/domains/governance/baseline_service.py`
   2. `backend/app/domains/governance/baseline_schemas.py`
   3. `backend/app/api/v1/router.py`
   4. `backend/tests/test_phase_h2_5_occ_remediation.py`

---

## 10. Final Gate Decision

### **Gate Recommendation: `OCC CONTRACT LOCKED & IMPLEMENTATION-READY`**

**Grounds for Final Gate Lock:**
- **Legacy H1 Exclusivity Resolved:** Concluded `LEGACY PREDICATE NOT PROVEN — FAIL CLOSED`. The fail-closed boundary protects historical integrity without heuristics.
- **Query Symmetry Proved:** Phase 1 and Phase 3 active baseline queries use semantically identical filters (`is_harness_baseline`).
- **Mutation Boundary Sealed:** Supersession operates exclusively on `current_active`; non-baseline configurations are completely immune.
- **Audit Timeout Reconciled:** Explicitly grounded on actual 15s engine driver timeout without unsupported claims.
- **Inventory Arithmetic Verified:** Exactly 57 Unit Tests + 5 MP Contracts + 2 Policy Assertions = 64 unique entries, with 100% unique IDs and transparent evidence classification.

**Implementation Authorization:** Strictly **NOT GRANTED**.  
**Phase H2.5-D.3:** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
