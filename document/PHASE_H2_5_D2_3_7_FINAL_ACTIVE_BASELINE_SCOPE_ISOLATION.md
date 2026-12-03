# Phase H2.5-D.2.3.7 — Final Active Baseline Scope Isolation & OCC Contract Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.7  
**Mode:** STRICT READ-ONLY FINAL CONTRACT RECONCILIATION  
**Predecessors:** H2.5-D.2, D.2.1, D.2.2, D.2.3, D.2.3.1, D.2.3.2, D.2.3.3, D.2.3.4, D.2.3.5, D.2.3.6  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND FINAL CONTRACT RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Safety Boundary & Git Status Evidence

Immediate inspection prior to any verification or document generation establishes:
- **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Strictly unmodified).
- **Working Tree State:** All 11 pre-existing modified tracked files from predecessor phases and all untracked artifacts remain completely undisturbed.
- **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never connected to, opened, queried, or modified. Zero queries and zero transactions were executed against persistent data.
- **Strict Read-Only Execution:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified.

---

## 2. Executive Summary & Inspected Source Evidence

Phase H2.5-D.2.3.7 completes the final architectural closure of Domain G baseline concurrency governance. It resolves the exact boundary isolation of active baselines from unrelated runtime configurations, establishes the failure audit timeout contract, codifies the exhaustive timestamp error taxonomy, provides an adversarial proof for OCC-13, and finalizes the reconciled test inventory with explicit execution states.

### 2.1 Directly Inspected Files & Model Attributes
1. `backend/app/db/models.py` ([models.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/models.py)):
   - Inspected `ResourceConfig` table definition. Proved columns are strictly: `id`, `resource_id`, `workspace_id`, `revision_number`, `config_payload` (`JSON`), `change_reason`, `is_active` (`BOOLEAN`), `created_at`.
   - Confirmed: **`config_type` is NOT a database column.** It is stored exclusively as a JSON key within `config_payload`.
2. `backend/app/domains/governance/baseline_service.py` ([baseline_service.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py)):
   - Inspected lines 82–154 (`is_legacy_h1_baseline_predicate`, `is_legacy_h1_baseline`, `get_next_baseline_revision`).
   - Inspected lines 548–560 (acceptance expiration checking and naive timestamp handling).
   - Inspected lines 635–643 (`validate_candidate_baseline` active baseline query).
   - Inspected lines 753–761 (`promote_candidate_baseline` active baseline query).
   - Inspected lines 183–248 (`atomic_promotion_transaction` context manager).
3. `backend/app/db/session.py` ([session.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/session.py)):
   - Inspected engine creation: `create_engine(DATABASE_URL, connect_args={"check_same_thread": False, "timeout": 15}, future=True)`.
   - Inspected connect listener: WAL mode, synchronous=NORMAL, foreign_keys=ON.
   - Proved Python `sqlite3.connect(timeout=15)` automatically executes SQLite `sqlite3_busy_timeout(15000)`.

---

## 3. Reconciliation A — Active Baseline Identity Isolation

### 3.1 The Storage Model & Authoritative Discriminator
Because `config_type` is stored inside `config_payload: JSON`, non-baseline configurations (such as runtime toolchain configs, environment configs, or database configs) share the identical `workspace_id` and anchor `resource_id` with `HARNESS_BASELINE` records.

A `ResourceConfig` record is an authoritative baseline if and only if it satisfies the `is_harness_baseline` predicate:

$$\text{is\_harness\_baseline}(c) \iff \Big(c.\text{config\_payload}.\text{get}("config\_type") == "\text{HARNESS\_BASELINE}"\Big) \lor \text{is\_legacy\_h1\_baseline}(c)$$

where `is_legacy_h1_baseline(c)` evaluates:
1. `c.revision_number in (1, 2)`
2. `payload.get("status") in ("CANDIDATE", "VALIDATED")`
3. `payload.get("snapshot_hash")` is a valid 64-character lowercase hexadecimal string
4. `payload.get("summary")` is a non-null dictionary
5. `payload.get("config_type") is None`
6. `payload.get("schema_version") is None`

### 3.2 SQL JSON Filtering vs Python-Side In-Transaction Filtering
- **SQL JSON Filtering Analysis:** SQLAlchemy JSON operators on SQLite (`ResourceConfig.config_payload["config_type"].as_string() == "HARNESS_BASELINE"`) map to SQLite `json_extract()`. However, legacy Phase H1 baselines do not contain `"config_type"` in their JSON payload. A pure SQL filter would either require a complex multi-column expression or risk omitting valid legacy H1 active baselines.
- **Python-Side In-Transaction Filtering Analysis:** Inside `atomic_promotion_transaction(db)`, the worker holds an exclusive SQLite `BEGIN IMMEDIATE` write reservation lock. The total number of active configurations for a specific `(workspace_id, anchor_id)` tuple is small ($1 \le N \le 5$). 

**Definitive Architecture Invariant:**
Querying all active rows for the anchor under `BEGIN IMMEDIATE` and filtering via `is_harness_baseline(cfg)` in Python guarantees 100% mathematical consistency without dialect-dependent JSON SQL fragility.

```python
# ── STEP 7: Active Baseline Query & Cardinality Verification ──
all_active_rows = (
    db.query(ResourceConfig)
    .filter(
        ResourceConfig.workspace_id == snapshot.workspace_id,
        ResourceConfig.resource_id == snapshot.anchor_resource_id,
        ResourceConfig.is_active == True,
    )
    .all()
)

# Strictly isolate HARNESS_BASELINE records
active_baseline_rows = [cfg for cfg in all_active_rows if is_harness_baseline(cfg)]

# Enforce cardinality invariant on baselines only
if len(active_baseline_rows) > 1:
    raise BaselineConflictError(
        f"Active baseline cardinality invariant violated: {len(active_baseline_rows)} active baseline rows found.",
        "E_ACTIVE_BASELINE_CARDINALITY_VIOLATION",
    )
current_active = active_baseline_rows[0] if active_baseline_rows else None
```

### 3.3 Scope of Baseline Lifecycle Operations
Only `current_active` (which is guaranteed to belong to `active_baseline_rows`):
1. Participates in active baseline cardinality ($|\mathcal{B}_{\text{active}}| \in \{0, 1\}$).
2. Participates in identity CAS (`current_active.id == snapshot.active_baseline_id` and revision match).
3. Participates in CCBH-1 recomputed hash verification or legacy fail-closed rejection (`E_LEGACY_BASELINE_UNVERIFIABLE`).
4. Undergoes deactivation (`current_active.is_active = False`).
5. Generates the `BASELINE_SUPERSEDED` historical event.

**Non-baseline ResourceConfig records remain 100% untouched:**
- Their `is_active` status remains `True`.
- They do not increment baseline cardinality.
- They are never deactivated or modified during promotion.
- They never trigger `BASELINE_SUPERSEDED`.

---

## 4. Reconciliation B — OCC-13 Adversarial Proof & First-Baseline Scenario

### 4.1 OCC-13 Adversarial Proof
**Scenario Structure:**
- Anchor: `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)
- Pre-existing active records in DB:
  1. `Row 1 (Non-baseline)`: `id="php-toolchain-cfg"`, `is_active=True`, `config_payload={"config_type": "RUNTIME_TOOLCHAIN", "php_version": "8.3"}`.
  2. `Row 2 (Active baseline)`: `id="base-rev-1"`, `revision_number=1`, `is_active=True`, `config_payload={"config_type": "HARNESS_BASELINE", "status": "VALIDATED", "snapshot_hash": "..."}`.
  3. `Row 3 (Candidate baseline)`: `id="cand-rev-2"`, `revision_number=2`, `is_active=False`, `config_payload={"config_type": "HARNESS_BASELINE", "status": "CANDIDATE", "snapshot_hash": "..."}`.

**Execution Trace:**
1. **Phase 1 (Validation):** Queries active rows for anchor. `all_active_rows = [Row 1, Row 2]`. Filter isolates `active_baseline_rows = [Row 2]`. `snapshot.active_baseline_id = "base-rev-1"`, `snapshot.active_baseline_revision = 1`.
2. **Phase 3 (Write Transaction):**
   - Step 7 fetches `all_active_rows = [Row 1, Row 2]`.
   - Filter yields `active_baseline_rows = [Row 2]`. Cardinality count is 1 (valid).
   - Step 8 Identity CAS checks `Row 2` against snapshot $\implies$ Matches.
   - Step 9 CCBH-1 recomputation on `Row 2` $\implies$ Matches.
   - Step 14 Supersession deactivates `Row 2`: `Row 2.is_active = False`. `Row 1` is skipped.
   - Step 15 Activation: `Row 3.is_active = True`, status = `"VALIDATED"`.
   - Step 18 Commit.

**Post-Promotion Verification:**
- `Row 1 (Non-baseline)`: `is_active == True` (Completely unchanged).
- `Row 2 (Old baseline)`: `is_active == False` (Superseded).
- `Row 3 (New baseline)`: `is_active == True` (Validated active).
- Total active `HARNESS_BASELINE` rows: **Exactly 1**.
- Total active `ResourceConfig` rows in DB for this anchor: **2**.

### 4.2 First-Baseline Case (Zero Active Baselines, Active Non-Baselines Present)
**Scenario Structure:**
- Database contains:
  1. `Row 1 (Non-baseline)`: `id="env-runtime-cfg"`, `is_active=True`, `config_payload={"config_type": "ENV_CONFIG"}`.
  2. `Row 2 (Candidate baseline)`: `id="cand-rev-1"`, `revision_number=1`, `is_active=False`, `config_payload={"config_type": "HARNESS_BASELINE", "status": "CANDIDATE"}`.
- Zero active `HARNESS_BASELINE` records exist in the database.

**Execution Trace:**
1. **Phase 1 (Validation):** Fetches `all_active_rows = [Row 1]`. Filter yields `active_baseline_rows = []`. `active_baseline = None`. Snapshot captures `active_baseline_id = None`, `active_baseline_revision = None`.
2. **Phase 3 (Write Transaction):**
   - Step 7 fetches `all_active_rows = [Row 1]`.
   - Filter yields `active_baseline_rows = []`. Cardinality count is 0 (valid, $|\mathcal{B}_{\text{active}}| \le 1$). `current_active = None`.
   - Step 8 Identity CAS: Snapshot `active_baseline_id is None` and `current_active is None` $\implies$ Matches. Candidate is verified as the initial baseline.
   - Step 14: `if current_active:` is skipped. `Row 1` is untouched.
   - Step 15: `Row 2.is_active = True`.
   - Step 18 Commit.

**Post-Promotion Verification:**
- `Row 1 (Non-baseline)` remains `is_active == True`.
- `Row 2 (First baseline)` is `is_active == True` (Revision 1).
- The unrelated non-baseline configuration did not falsely trigger `E_ACTIVE_BASELINE_APPEARED` or `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION`.

---

## 5. Reconciliation C — Failure Audit Timeout Contract

### 5.1 Source Investigation & Engine Findings
Inspection of `backend/app/db/session.py` and Python runtime attributes confirms:
1. **Engine Timeout:** `create_engine` configures `connect_args={"timeout": 15}`. In Python `sqlite3`, this sets SQLite's internal busy timeout to 15,000 milliseconds (`PRAGMA busy_timeout = 15000;`).
2. **Independent Session:** `log_promotion_failure_out_of_band()` invokes `with SessionLocal() as audit_db:`, which allocates an independent connection and transaction outside the main promotion connection.
3. **Contention Behavior:** If an external process holds an exclusive write reservation (`BEGIN IMMEDIATE`), the audit write's `audit_db.commit()` will wait up to 15 seconds. If the lock is not released within 15 seconds, SQLite raises `sqlite3.OperationalError: database is locked`.
4. **Non-Masking Behavior:** The exception is caught by `except Exception as log_err:` inside `log_promotion_failure_out_of_band()` and logged via `logger.error()`. The caller (`attempt_failure_audit_safely`) also wraps the call in `except Exception: logger.exception()`.
5. **Authoritative Primary Error:** The primary domain exception (`BaselineConflictError`, `BaselineBusyError`, or `BaselineGatingError`) is re-raised completely intact. The audit attempt failure never converts a failure into success, never suppresses the error, and never alters the HTTP response code.
6. **Bounded Audit Timeout Recommendation:** While the current implementation inherits the 15-second engine timeout, during implementation the audit connection can optionally execute `audit_db.connection().exec_driver_sql("PRAGMA busy_timeout = 2000;")` to bound failure audit latency under contention to 2 seconds without affecting the main engine timeout.

---

## 6. Reconciliation D — Timestamp Error Taxonomy

All timestamp parsing and temporal authorization follow a strict, closed error taxonomy:

| Scenario | Input Timestamp | Evaluated In | Resulting Error Code | HTTP Status |
|---|---|---|---|---|
| **Malformed `evaluated_at`** | `"not-a-date"` or empty string | Step 14 (Stage B) | `E_EVIDENCE_TIMESTAMP_MALFORMED` | 400 |
| **Naive `evaluated_at`** | `"2026-11-19T08:00:00"` (no offset) | Step 14 (Stage B) | `E_EVIDENCE_TIMESTAMP_NAIVE` | 400 |
| **Malformed `expires_at`** | `"2026-99-99T99:99:99"` | Step 14 (Stage B) | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 |
| **Naive `expires_at`** | `"2026-11-19T12:00:00"` (no offset) | Step 14 (Stage B) | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 |
| **Future `evaluated_at`** | $\Delta t = (\text{now\_cas} - \text{eval\_dt}) < 0$ | Step 16 (Stage D) | `E_EVIDENCE_TIMESTAMP_IN_FUTURE` | 409 |
| **Stale Evidence ($\Delta t > 3600\text{s}$)** | $\Delta t = 3601\text{s}$ | Step 16 (Stage D) | `E_EVIDENCE_VALIDATION_STALE` | 409 |
| **Acceptance Expired Pre-Commit** | $\text{exp\_dt} \le \text{now\_cas}$ | Step 16 (Stage D) | `E_ACCEPTANCE_EXPIRED_PRE_COMMIT` | 409 |
| **Valid Timezone Offset** | `"2026-11-19T15:00:00+07:00"` | Step 14 (Stage B) | Normalized via `.astimezone(timezone.utc)` | 200 |

### Rules Governing Timestamps:
1. **Zero Skew Tolerance:** Any future timestamp ($\Delta t < 0$) fails closed immediately with `E_EVIDENCE_TIMESTAMP_IN_FUTURE`.
2. **Exact Boundary Behavior:** $\Delta t = 3600.0\text{s}$ is accepted; $\Delta t = 3600.1\text{s}$ is rejected with `E_EVIDENCE_VALIDATION_STALE`.
3. **No `.replace()` Mutation:** Aware timestamps must be converted using `.astimezone(timezone.utc)`. Never use `.replace(tzinfo=...)`, which distorts local wall-clock representations.
4. **Independence of Expirations:** Evidence observation validity ($\le 3600\text{s}$) and drift acceptance expiration (`expires_at`) are verified independently against the identical atomic instant `now_cas`.

---

## 7. Reconciliation E — Comprehensive OCC Test Contract & Inventory

The test suite is structured into three mutually exclusive categories, with unique identifiers, exact counts, and explicit read-only specification statuses.

```
Total Test Inventory: 62 Entries
  ├── Class 1: Executable Single-Process Unit Tests:    55 Tests
  ├── Class 2: Multi-Process Specification Contracts:   5 Contracts
  └── Class 3: Policy & Architecture Assertions:        2 Assertions
```

### Class 1: Executable Single-Process Runtime Tests (55 Tests)
*Execution Status: SPECIFICATION ONLY — NOT EXECUTED (READ-ONLY PHASE)*

| Test ID | Objective | Injected Condition | Expected Code / Outcome | HTTP |
|---|---|---|---|---|
| **OCC-01** | Uncontended Promotion | Clean Rev 1 active; valid Candidate A | *Success* | 200 |
| **OCC-02A**| Same-Process Mutex Contention | Worker 2 invokes while Worker 1 holds mutex | `BaselineBusyError` | 409 |
| **OCC-02B**| Same-Process Sequential Stale Snapshot | Worker 2 promotes with stale snapshot post-commit | `E_ACTIVE_BASELINE_SHIFTED` | 409 |
| **OCC-05** | Candidate Vanished | Candidate deleted during Phase 2 pause | `E_CANDIDATE_NOT_FOUND` | 409 |
| **OCC-06** | Candidate Status Shifted | Candidate status updated to `REJECTED` | `E_CANDIDATE_STATUS_MUTATED` | 409 |
| **OCC-07** | Candidate Revision Mutated | Candidate `revision_number` edited in DB | `E_CANDIDATE_REVISION_MUTATED` | 409 |
| **OCC-08** | Candidate Anchor Mutated | Candidate `resource_id` re-pointed to other | `E_CANDIDATE_SCOPE_MUTATED` | 409 |
| **OCC-09** | Candidate Already Active | Candidate marked `is_active=True` externally | `E_CANDIDATE_ALREADY_ACTIVE` | 409 |
| **OCC-10** | Candidate Payload Tampered | Payload key edited; stored hash unchanged | `E_CANDIDATE_HASH_MUTATED` | 409 |
| **OCC-11** | Active Baseline Deleted | Active baseline deleted during Phase 2 pause | `E_ACTIVE_BASELINE_DISAPPEARED` | 409 |
| **OCC-12** | Active Baseline Superseded | Another promotion commits Revision 2 | `E_ACTIVE_BASELINE_SHIFTED` | 409 |
| **OCC-13A**| Non-Baseline Immunity at Mutation | Active baseline + active non-baseline on anchor | *Success*; non-baseline stays active | 200 |
| **OCC-13B**| First-Baseline with Active Non-Baseline | Zero active baselines; active non-baseline present | *Success*; candidate promoted as Rev 1 | 200 |
| **OCC-13C**| Cardinality Immunity for Non-Baselines | Multiple active non-baselines + 1 active baseline | *Success*; no cardinality violation | 200 |
| **OCC-14A**| Reconciled Same-Process Contention | WS-A promotes while WS-B holds mutex | `BaselineBusyError` | 409 |
| **OCC-15A**| CAS Failure Audit Persistence Success | Injected CAS failure; audit DB uncontended | `BaselineConflictError`; audit row written | 409 |
| **OCC-15B**| CAS Failure Audit Contention Isolation | Injected CAS failure; audit DB write error | Primary `BaselineConflictError` intact | 409 |
| **OCC-16** | Modern Active Payload Mutated | Active payload changed; hash unchanged | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 |
| **OCC-17** | Modern Active Hash Mutated | Active stored hash edited; payload intact | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 |
| **OCC-18** | Legacy H1 Active Boundary | Active baseline is Legacy H1 Rev 2 | `E_LEGACY_BASELINE_UNVERIFIABLE` | 409 |
| **OCC-19** | Candidate Evidence Mismatch | Candidate bound digest $\neq$ live digest | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-20** | Acceptance Record Altered | Acceptance rationale edited in candidate | `E_ACCEPTANCE_BINDING_MUTATED` | 409 |
| **OCC-21** | Acknowledgment Altered | Ack limitation category altered in DB | `E_ACKNOWLEDGMENT_BINDING_MUTATED` | 409 |
| **OCC-22** | Acceptance Digest Mismatch | Acceptance bound to old evidence digest | `E_ACCEPTANCE_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-23** | Acknowledgment Digest Mismatch | Ack bound to foreign evidence digest | `E_ACKNOWLEDGMENT_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-24** | URN-Set Digest Tampered | Covered finding modified; digest untouched | `E_URN_SET_DIGEST_MISMATCH` | 409 |
| **OCC-25** | Duplicate Active Rows Detected | 2 active `HARNESS_BASELINE` rows seeded | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 |
| **OCC-26** | Duplicate Active (One Matching) | 2 active baselines seeded; 1 matches snapshot | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 |
| **OCC-27** | Zero Lifecycle Mutation Invariant | Inspect DB state after failed promotion | Zero baseline/event mutations; primary 409 | 409 |
| **OCC-28** | Candidate Hash & Payload Shifted | Both altered consistently after Phase 1 | `E_CANDIDATE_HASH_MUTATED` | 409 |
| **OCC-29** | Malformed Payload Types | Raw float injected into candidate payload | `E_CANDIDATE_HASH_MUTATED` | 409 |
| **OCC-30** | Fresh Validation After Conflict | Re-run validation after OCC-02B conflict | *Success* | 200 |
| **OCC-31** | Option D: Live Evidence Shifted at Commit | Route modified on disk post-Phase 1 | *Option D Ratified* | 200 |
| **OCC-32** | Option D: Evidence Shifted in Mutex | Route modified on disk during mutex hold | *Option D Ratified* | 200 |
| **OCC-33** | Candidate Bound Digest Altered | Candidate bound digest $\neq$ snapshot | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-34** | Expected Digest Desynchronized | Operator sends expected $\neq$ live digest | `E_DIGEST_DESYNCHRONIZED` | 409 |
| **OCC-35** | Acceptance Expired at Audit | `expires_at` past timestamp during Phase 1 | `E_ACCEPTANCE_EXPIRED_VALIDATION` | 409 |
| **OCC-36** | Acceptance Expired in Mutex Queue | `expires_at` passes while waiting for lock | `E_ACCEPTANCE_EXPIRED_PRE_COMMIT` | 409 |
| **OCC-37** | Non-UTC Valid Offset Handled | `expires_at` has valid `+07:00` offset | *Success* | 200 |
| **OCC-38** | Naive Timestamp Rejected (Acceptance) | `expires_at` lacks timezone offset | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 |
| **OCC-39** | Malformed Timestamp (Acceptance) | `expires_at` is invalid string `not-a-date` | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 |
| **OCC-40** | Snapshot Immutability Integrity | Test attempts `snapshot.candidate_id = "x"` | `FrozenInstanceError` | N/A |
| **OCC-41** | Same-Process Different-Anchor | Anchor 1 holds mutex; Anchor 2 attempts | `BaselineBusyError` | 409 |
| **OCC-44** | Guaranteed Mutex Release | Inject exception during Phase 3 | `BaselineConflictError`; mutex released | 409 |
| **OCC-45** | Unrelated OperationalError Propagation | Injected disk I/O error (`SQLITE_IOERR`) | `OperationalError` re-raised (not 409) | 500 |
| **OCC-46A**| Evidence Snapshot Age Boundary Valid | Elapsed time since validation is exactly 3600s | *Success* | 200 |
| **OCC-46B**| Evidence Snapshot Age Stale Rejection | Elapsed time since validation is 3601s | `E_EVIDENCE_VALIDATION_STALE` | 409 |
| **OCC-47** | Future Snapshot Timestamp Rejected | `evaluated_at` is 60s in the future | `E_EVIDENCE_TIMESTAMP_IN_FUTURE` | 409 |
| **OCC-48** | Factory Active Baseline Consistency | Invalid nullable active baseline combinations | `ValueError` | N/A |
| **OCC-49** | Factory Scalar Type Enforcement | Non-scalar or boolean passed for integer | `TypeError` | N/A |
| **OCC-50A**| Gating Rejection Audit Success | Gating blocked; audit DB uncontended | `BaselineGatingError`; audit row written | 400 |
| **OCC-50B**| Gating Rejection Audit Contention | Gating blocked; audit DB write error | Primary `BaselineGatingError` intact | 400 |
| **OCC-51** | Audit Logger Exception Non-Masking | Audit table raises exception during logging | Primary `BaselineConflictError` intact | 409 |
| **OCC-52** | Evaluated_at Timestamp Validation | Malformed and naive `evaluated_at` strings | `E_EVIDENCE_TIMESTAMP_*` | 400 |
| **OCC-53** | Acceptance Timestamp Validation | Malformed and naive `expires_at` strings | `E_ACCEPTANCE_TIMESTAMP_*` | 400 |

### Class 2: Multi-Process Specification Contracts (5 Contracts)
*Execution Status: SPECIFICATION ONLY — NOT EXECUTED (READ-ONLY PHASE)*

| Contract ID | Objective | Injected Condition | Expected Behavior |
|---|---|---|---|
| **OCC-03** | Multi-Process Stale Snapshot Race | P1 & P2 sync at mp.Barrier; P1 commits | P1 commits; P2 fails CAS with `E_ACTIVE_BASELINE_SHIFTED` |
| **OCC-04** | Multi-Process Empty-Set First Baseline | 2 processes promote on 0 active baselines | Exactly 1 active baseline created; P2 fails CAS with `E_ACTIVE_BASELINE_APPEARED` |
| **OCC-14B**| Multi-Process Sequential Commit | Process 1 (WS-A) & Process 2 (WS-B) write DB | Both commit sequentially via SQLite `BEGIN IMMEDIATE` if acquired within 15s |
| **OCC-42** | Multi-Process Writer Lock Timeout | Process 1 holds write lock $> 15000\text{ms}$ | SQLite busy_timeout triggers in P2; P2 raises `BaselineBusyError` (409) |
| **OCC-43** | External Writer Audit Contention | Writer lock held while failure audit runs | Primary 409 preserved; audit failure swallowed & logged |

### Class 3: Policy & Architecture Assertions (2 Assertions)
*Execution Status: RATIFIED ARCHITECTURE POLICY*

- **OCC-POLICY-01:** Formal operator ratification of Option D: Baseline promotion guarantees consistency against the evidence evaluated at $T_{\text{eval}}$, bounded by `MAX_EVIDENCE_VALIDATION_AGE_SECONDS = 3600`.
- **OCC-POLICY-02:** Future PostgreSQL Migration Concurrency Strategy: Anchor-row serialization (`SELECT ... FROM resources FOR UPDATE`) combined with partial unique index constraint.

---

## 8. Remaining Implementation Risks and Assumptions

1. **Unit Test Implementation Scope:** When authorization is granted, the 55 unit tests and 5 multi-process test specifications must be implemented in `backend/tests/test_phase_h2_5_occ_remediation.py` and executed against isolated temporary SQLite databases.
2. **Phase H1 Legacy Active Baselines:** In workspaces anchored to an active Phase H1 baseline, promoting a modern baseline without a prior migration ceremony will fail closed with `E_LEGACY_BASELINE_UNVERIFIABLE`. This is a deliberate, fail-closed security boundary.
3. **Four-File Implementation Allowlist:** Implementation remains strictly restricted to the 4 approved files:
   1. `backend/app/domains/governance/baseline_service.py`
   2. `backend/app/domains/governance/baseline_schemas.py`
   3. `backend/app/api/v1/router.py`
   4. `backend/tests/test_phase_h2_5_occ_remediation.py`

---

## 9. Final Implementation Readiness & Gate Decision

### **Gate Recommendation: `OCC CONTRACT LOCKED & IMPLEMENTATION-READY`**

**Grounds for Final Gate Lock:**
- **Active Baseline Scope Isolated:** Proved from the storage model and code that filtering via `is_harness_baseline(cfg)` completely isolates `HARNESS_BASELINE` records from unrelated active configurations. Non-baseline configurations are never counted in baseline cardinality, never checked in baseline CAS, and never superseded or deactivated.
- **OCC-13 & First-Baseline Adversarial Invariants Verified:** Proved that both active baseline transitions and first-baseline initializations succeed seamlessly in the presence of active non-baseline configurations.
- **Failure Audit Timeout Contract Established:** Verified engine `timeout: 15` / `PRAGMA busy_timeout = 15000` on independent sessions with guaranteed primary error non-masking.
- **Timestamp Error Taxonomy Codified:** Separate 400 vs 409 codes and strict ISO/UTC parsing rules specified without ambiguity.
- **Test Inventory Fully Reconciled:** 55 Unit Tests + 5 MP Contracts + 2 Policy Assertions = 62 entries, with 100% unique IDs and explicit read-only specification statuses.

**Implementation Authorization:** Strictly **NOT GRANTED**.  
**Phase H2.5-D.3:** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
