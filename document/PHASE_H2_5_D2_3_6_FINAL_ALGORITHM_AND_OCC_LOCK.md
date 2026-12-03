# Phase H2.5-D.2.3.6 — Final Integrated Algorithm Correction & OCC Specification Lock Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.6  
**Mode:** STRICT READ-ONLY FINAL SPECIFICATION RECONCILIATION  
**Predecessor:** H2.5-D.2.3.5  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND FINAL ALGORITHM RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Executive Summary & Inspected Source Evidence

Phase H2.5-D.2.3.6 conducts the final, adversarial reconciliation of the Domain G Optimistic Concurrency Control (OCC) baseline promotion specification. It closes all remaining specification contradictions, rectifies the temporal boundary transition, establishes a uniform best-effort failure audit error-preservation contract, proves driver-level SQLite busy/locked classification from live runtime evidence, and eliminates inventory enumeration discrepancies.

### 1.1 Direct Source Evidence & Inspected File Paths
1. `backend/app/domains/governance/baseline_service.py` ([baseline_service.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L183-L248)):
   - Inspected `atomic_promotion_transaction()` (L183–248): Verified SQLite `BEGIN IMMEDIATE` invocation, exception catching, session rollback, and connection invalidation semantics.
   - Inspected `promote_candidate_baseline()` (L300–380): Analyzed mutex acquisition, phase separation, exception propagation, and existing failure audit calls.
   - Inspected `log_promotion_failure_out_of_band()` (L520–565): Analyzed isolated session creation, error catalog formatting, and current error suppression.
2. `backend/app/domains/governance/baseline_schemas.py` ([baseline_schemas.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_schemas.py)):
   - Inspected baseline schemas, validation models, and candidate payload structure.
3. `backend/app/api/v1/router.py` ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py)):
   - Inspected baseline promotion endpoint `/workspaces/{workspace_id}/baselines/promote`, error mapping, and HTTP status handling.
4. Python 3.14.6 Environment & Driver Inspection:
   - Python: `3.14.6 (tags/v3.14.6:c63aec6, Jun 10 2026, 10:26:10) [MSC v.1944 64 bit (AMD64)]`
   - SQLite Library: `3.50.4`
   - SQLAlchemy: `2.1.8`
   - Proved that `sqlite3.OperationalError` directly exposes `sqlite_errorcode` (int) and `sqlite_errorname` (str) via SQLAlchemy's `OperationalError.orig`.

---

## 2. Reconciliation A — Final Temporal Boundary Ordering & Transition

### 2.1 The Defect in Predecessor Algorithm
In the H2.5-D.2.3.5 draft algorithm (Step 13), non-temporal gating invariant assertions:
```python
# Gating Invariant Check
if snapshot.gating_status != "PASSED" or not snapshot.can_promote:
    raise BaselineConflictError("Gating status ineligible for promotion.", "E_GATING_INELIGIBLE")
```
were positioned *after* the temporal calculations (`evidence_age` and `parsed_acceptances` loop). This created an architectural violation of the invariant that Stage E (the first lifecycle mutation) must proceed *immediately* following the final temporal authorization check.

### 2.2 Corrected Definitive Operation Ordering
The five stages inside the write transaction are strictly sequential, deterministic, and closed:

```
┌─────────────────────────────────────────────────────────────────────────────────────────────────┐
│ WRITE TRANSACTION OPERATION ORDERING                                                            │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ STAGE A: COMPLETE NON-TEMPORAL ASSERTIONS                                                       │
│ 1. Candidate row existence in DB (`current_cand is not None`).                                  │
│ 2. Candidate workspace and anchor scope (`candidate.resource_id == snapshot.anchor_id`).        │
│ 3. Candidate current inactive state (`current_cand.is_active is False`).                        │
│ 4. Candidate revision number match (`current_cand.revision_number == snapshot.cand_rev`).       │
│ 5. Candidate payload status (`cand_payload.status == 'CANDIDATE'`).                             │
│ 6. Candidate config_type (`cand_payload.config_type == 'HARNESS_BASELINE'`).                    │
│ 7. Candidate CCBH-1 recomputed hash == stored hash == snapshot.candidate_snapshot_hash.         │
│ 8. Active baseline cardinality query & assertion ($|\mathcal{B}_{\text{active}}| \le 1$).       │
│ 9. Active baseline identity CAS (snapshot active ID/rev vs current active ID/rev).             │
│ 10. Active baseline CCBH-1 recomputed hash or Option B legacy check (`E_LEGACY_UNVERIFIABLE`). │
│ 11. Three-way evidence digest binding ($D_{\text{expected}} = D_{\text{live}} = D_{\text{cand}}$)│
│ 12. Drift acceptance canonical digest and live evidence digest binding.                         │
│ 13. Covered finding URN-set canonical hash verification.                                        │
│ 14. Evidence acknowledgments canonical digest and live evidence digest binding.                 │
│ 15. Gating eligibility assertion (`snapshot.gating_status == 'PASSED'` & `can_promote is True`).│
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ STAGE B: TIMESTAMP PRE-PARSING & STRICT VALIDATION                                              │
│ 1. Parse `snapshot.evaluated_at` via `parse_and_validate_iso_timestamp`.                        │
│ 2. Parse every acceptance `expires_at` via `parse_and_validate_iso_timestamp`.                  │
│    - Rejects naive timestamps with `E_ACCEPTANCE_TIMESTAMP_NAIVE` (HTTP 400).                   │
│    - Rejects malformed timestamps with `E_ACCEPTANCE_TIMESTAMP_MALFORMED` (HTTP 400).           │
│    - Converts aware timestamps to UTC via `.astimezone(timezone.utc)` (never `.replace()`).     │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ STAGE C: SAMPLE ONE FRESH UTC INSTANT                                                           │
│ now_cas = datetime.now(timezone.utc)                                                            │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ STAGE D: FINAL TEMPORAL AUTHORIZATION CHECKS                                                    │
│ 1. Future timestamp check: $\Delta t = (\text{now\_cas} - \text{eval\_dt}).\text{total\_seconds}()$│
│    - If $\Delta t < 0$: Fail closed with `E_EVIDENCE_TIMESTAMP_IN_FUTURE` (HTTP 409).           │
│ 2. Evidence TTL freshness check:                                                                │
│    - If $\Delta t > 3600$: Fail closed with `E_EVIDENCE_VALIDATION_STALE` (HTTP 409).            │
│ 3. Pre-commit acceptance expiration check:                                                      │
│    - For each `(acc, exp_dt)`: if $\text{exp\_dt} \le \text{now\_cas}$:                         │
│      Fail closed with `E_ACCEPTANCE_EXPIRED_PRE_COMMIT` (HTTP 409).                              │
├─────────────────────────────────────────────────────────────────────────────────────────────────┤
│ STAGE E: IMMEDIATE FIRST LIFECYCLE MUTATION                                                     │
│ -> ZERO intervening checks, queries, audit writes, or business rule evaluations.               │
│ 1. If `current_active`: `current_active.is_active = False` & emit BASELINE_SUPERSEDED event.    │
│ 2. Activate candidate: `current_cand.is_active = True`, status='VALIDATED', promoted_at=now_cas│
│ 3. Emit BASELINE_PROMOTED historical event.                                                     │
│ 4. Emit HARNESS_BASELINE_PROMOTED audit log.                                                    │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

### 2.3 Transition Pseudocode (Stage A through Stage E)

```python
# ── STAGE A: Non-Temporal Invariant Assertions ──
# (Steps 5 through 12 execute candidate CAS, active CAS, hash, digests, URNs)
...
# Final Non-Temporal Assertion: Gating Eligibility
if snapshot.gating_status != "PASSED" or not snapshot.can_promote:
    raise BaselineConflictError(
        "Candidate baseline gating status is ineligible for promotion.",
        "E_GATING_INELIGIBLE",
    )

# ── STAGE B: Timestamp Pre-Parsing & Strict Validation ──
eval_dt = parse_and_validate_iso_timestamp(snapshot.evaluated_at, "evaluated_at")

parsed_acceptances = []
for acc in cand_acceptances:
    exp_dt = parse_and_validate_iso_timestamp(
        acc.get("expires_at"),
        f"acceptance record '{acc.get('record_id')}' expires_at",
    )
    parsed_acceptances.append((acc, exp_dt))

# ── STAGE C: Sample Exactly One Fresh Atomic UTC Instant ──
now_cas = datetime.now(timezone.utc)

# ── STAGE D: Final Temporal Authorization Checks ──
evidence_age_seconds = (now_cas - eval_dt).total_seconds()

# 1. Zero tolerance for future timestamp
if evidence_age_seconds < 0:
    raise BaselineConflictError(
        f"Validation snapshot timestamp is in the future ({snapshot.evaluated_at}); clock desynchronization or tampering detected.",
        "E_EVIDENCE_TIMESTAMP_IN_FUTURE",
        conflict_details={"evaluated_at": snapshot.evaluated_at, "current_time": now_cas.isoformat(), "delta_seconds": evidence_age_seconds},
    )

# 2. Strict 3600-second validation TTL boundary
if evidence_age_seconds > MAX_EVIDENCE_VALIDATION_AGE_SECONDS:
    raise BaselineConflictError(
        f"Validation snapshot expired: evaluated {evidence_age_seconds:.0f}s ago (max: {MAX_EVIDENCE_VALIDATION_AGE_SECONDS}s); re-validation required.",
        "E_EVIDENCE_VALIDATION_STALE",
        conflict_details={"evidence_age_seconds": evidence_age_seconds, "max_allowed_seconds": MAX_EVIDENCE_VALIDATION_AGE_SECONDS},
    )

# 3. Acceptance pre-commit expiration check
for acc, exp_dt in parsed_acceptances:
    if exp_dt <= now_cas:
        raise BaselineConflictError(
            f"Acceptance record '{acc.get('record_id')}' expired at {acc.get('expires_at')} prior to commit.",
            "E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
            conflict_details={"record_id": acc.get("record_id"), "expired_at": acc.get("expires_at"), "current_time": now_cas.isoformat()},
        )

# ── STAGE E: Immediate First Lifecycle Mutation ──
# (ZERO intervening statements, checks, queries, or calls)
superseded_id = None
superseded_rev = None
if current_active:
    superseded_id = current_active.id
    superseded_rev = current_active.revision_number
    current_active.is_active = False
    db.add(HistoricalEvent(
        resource_id=snapshot.anchor_resource_id,
        workspace_id=snapshot.workspace_id,
        event_type="BASELINE_SUPERSEDED",
        severity="INFO",
        summary=f"Baseline revision #{superseded_rev} superseded by #{current_cand.revision_number}",
        payload={
            "superseded_baseline_id": superseded_id,
            "superseded_revision": superseded_rev,
            "new_baseline_id": current_cand.id,
            "new_revision": current_cand.revision_number,
            "actor": actor,
        },
        occurred_at=now_cas,
    ))

current_cand.is_active = True
cand_payload["status"] = "VALIDATED"
cand_payload["promoted_at"] = now_cas.isoformat()
cand_payload["promoted_by"] = actor
cand_payload["change_reason"] = change_reason or f"Promoted candidate baseline #{current_cand.revision_number}"
current_cand.config_payload = cand_payload
current_cand.change_reason = cand_payload["change_reason"]
```

---

## 3. Reconciliation B — Best-Effort Failure Audit Isolation

### 3.1 Uniform Error-Preservation Invariant
The primary promotion exception is unconditionally authoritative. An audit logging failure—whether caused by SQLite write contention, connection timeouts, or database exceptions—must **never replace, mutate, suppress, or mask the primary error**, nor change its HTTP status code, nor convert it into a successful response.

### 3.2 Centralized Audit Helper Specification

```python
def attempt_failure_audit_safely(
    workspace_id: str,
    anchor_id: str | None,
    actor: str,
    candidate_id: str,
    expected_digest: str,
    error_code: str,
    detail_msg: str = "",
) -> None:
    """
    Safely record a promotion failure out-of-band in a best-effort manner.
    
    Guarantees:
    - Never raises an exception; all errors during audit recording are swallowed and logged.
    - If anchor_id is None (insufficient context), audit attempt is safely bypassed.
    - Under external SQLite write contention, does not block the caller beyond audit timeout.
    - Primary promotion error remains 100% authoritative and unaltered.
    """
    if not anchor_id:
        logger.warning(
            "Skipping out-of-band failure audit: anchor_resource_id is unknown (workspace=%s, candidate=%s, error=%s)",
            workspace_id,
            candidate_id,
            error_code,
        )
        return

    try:
        log_promotion_failure_out_of_band(
            workspace_id=workspace_id,
            anchor_id=anchor_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_digest,
            error_code=error_code,
            detail_msg=detail_msg,
        )
    except Exception:
        logger.exception(
            "Best-effort baseline promotion failure audit could not be persisted (workspace=%s, anchor=%s, error=%s)",
            workspace_id,
            anchor_id,
            error_code,
        )
```

### 3.3 Failure Path Audit Matrix

| Failure Path | Exception Type Raised | Primary HTTP | Error Code | Out-of-Band Audit Action |
|---|---|---|---|---|
| **Step 1: Read-Only Gating Blocked** | `BaselineGatingError` | 400 | `E_GATING_*` | `attempt_failure_audit_safely` called; audit persisted. Primary 400 raised. |
| **Step 3: Process Mutex Busy** | `BaselineBusyError` | 409 | `E_SQLITE_BUSY_TIMEOUT` | `attempt_failure_audit_safely` called; audit persisted. Primary 409 raised. |
| **Step 4: SQLite Lock Timeout** | `BaselineBusyError` | 409 | `E_SQLITE_BUSY_TIMEOUT` | Context manager exits; `attempt_failure_audit_safely` called. Primary 409 raised. |
| **Steps 5–12: CAS Invariant Failure** | `BaselineConflictError` | 409 | `E_CANDIDATE_*` / `E_ACTIVE_*` / `E_DIGEST_*` | Context manager rolls back; `attempt_failure_audit_safely` called. Primary 409 raised. |
| **Step 13: Temporal Failure (Future/Stale/Expired)** | `BaselineConflictError` | 409 | `E_EVIDENCE_*` / `E_ACCEPTANCE_*` | Context manager rolls back; `attempt_failure_audit_safely` called. Primary 409 raised. |
| **Step 13: Timestamp Syntax (Naive/Malformed)** | `BaselineConflictError` | 400 | `E_ACCEPTANCE_TIMESTAMP_*` | Context manager rolls back; `attempt_failure_audit_safely` called. Primary 400 raised. |
| **Step 18: Unhandled Operational Failure** | `OperationalError` / `Exception` | 500 | `E_INTERNAL_TRANSACTION_FAILURE` | Context manager rolls back; `attempt_failure_audit_safely` called. Primary 500 re-raised. |
| **Any Path: External Writer Contention during Audit** | Primary Exception | (Preserved) | (Preserved) | Audit times out in `SessionLocal()`; error caught & logged. **Primary error unchanged**. |

### 3.4 Context Boundary for Failure Auditing
1. **Pre-Audit Failures:** If `workspace_id` or `candidate_id` is invalid at route validation time, FastAPI returns HTTP 404 or 422 before `promote_candidate_baseline` is called.
2. **Pre-Anchor Resolution Failures:** If `validate_candidate_baseline` fails before resolving `anchor_resource_id` (e.g., candidate does not exist in DB), `anchor_id` is `None`. `attempt_failure_audit_safely` safely logs a warning and bypasses the audit table, preserving the primary `BaselineConflictError("E_CANDIDATE_NOT_FOUND")`.
3. **Post-Validation Failures:** Across all subsequent steps (Steps 2 through 19), `snapshot.anchor_resource_id` is immutably established, ensuring every failure can be linked to its governance anchor.

---

## 4. Reconciliation C — SQLite Exception Classification from Runtime Evidence

### 4.1 Live Runtime Inspection Evidence
Execution within the active Python 3.14.6 environment confirms:
1. SQLAlchemy's `OperationalError` wraps the underlying DBAPI driver exception in its `.orig` attribute.
2. The standard library `sqlite3.OperationalError` exposes:
   - `sqlite_errorcode` (`int`): Primary SQLite return code (e.g., 5 for `SQLITE_BUSY`, 6 for `SQLITE_LOCKED`, 10 for `SQLITE_IOERR`, 11 for `SQLITE_CORRUPT`).
   - `sqlite_errorname` (`str`): Official symbolic identifier (e.g., `'SQLITE_BUSY'`, `'SQLITE_BUSY_SNAPSHOT'`, `'SQLITE_LOCKED'`).
3. For extended error codes (e.g., `SQLITE_BUSY_SNAPSHOT = 517`), the primary code is obtained via bitmask:
   $$\text{primary\_code} = \text{sqlite\_errorcode} \ \& \ \text{0xFF}$$

### 4.2 Robust Classification Helper Specification

```python
def is_sqlite_busy_or_locked_error(exc: Exception) -> bool:
    """
    Deterministically classify whether an exception represents an SQLite concurrency conflict
    (SQLITE_BUSY or SQLITE_LOCKED), using driver-level error codes first.
    
    Prevents false positives where unrelated operational errors (I/O, corruption, disk full)
    are misclassified due to generic substring collisions.
    """
    orig = getattr(exc, "orig", exc)

    # 1. Primary check: Numeric SQLite errorcode on DBAPI exception
    errorcode = getattr(orig, "sqlite_errorcode", None)
    if isinstance(errorcode, int):
        primary_code = errorcode & 0xFF
        # 5 = SQLITE_BUSY, 6 = SQLITE_LOCKED
        return primary_code in (5, 6)

    # 2. Secondary check: Symbolic SQLite errorname
    errorname = getattr(orig, "sqlite_errorname", None)
    if isinstance(errorname, str):
        return errorname.startswith("SQLITE_BUSY") or errorname.startswith("SQLITE_LOCKED")

    # 3. Narrow Fallback: Specific exact phrases only when driver metadata is unavailable (e.g. test mocks)
    msg = str(orig).lower()
    return (
        "database is locked" in msg
        or "database table is locked" in msg
        or "database is busy" in msg
    )
```

### 4.3 Transaction Context Manager Integration

```python
@contextmanager
def atomic_promotion_transaction(db: Session) -> Generator[Connection, None, None]:
    conn = None
    committed = False
    try:
        # 1. Reset any implicit deferred read transaction open on the session
        if db.in_transaction():
            db.rollback()

        # 2. Obtain connection directly from session
        conn = db.connection()

        # 3. Acquire SQLite write reservation lock
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        except OperationalError as exc:
            if is_sqlite_busy_or_locked_error(exc):
                raise BaselineBusyError(
                    "SQLite write reservation lock busy/timeout after 15000ms"
                ) from exc
            # Genuine operational failure (e.g. disk I/O, corrupted DB) propagates unaltered as HTTP 500
            raise

        yield conn

        # 4. Commit closes ORM dirty state and underlying DBAPI transaction
        db.commit()
        committed = True
    finally:
        # 5. Guaranteed rollback and cleanup on any failure
        if not committed:
            if conn is not None:
                try:
                    db.rollback()
                except Exception as rb_exc:
                    logger.warning(
                        "Rollback failed during promotion cleanup: %s. Invalidating connection.",
                        rb_exc,
                    )
                    try:
                        conn.invalidate()
                    except Exception:
                        pass
```

---

## 5. Reconciliation D — Consolidated Integrated 19-Step Promotion Algorithm

```python
# ============================================================================
# CONSOLIDATED INTEGRATED BASELINE PROMOTION ALGORITHM
# Ratified for Phase H2.5-D.2.3.6 (Domain G Autonomous Engineering Governance)
# ============================================================================

def promote_candidate_baseline(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    expected_evidence_digest: str,
    actor: str,
    change_reason: str = "",
) -> dict[str, Any]:
    """
    Atomically promote a candidate baseline to active status using Optimistic Concurrency Control.
    
    19-Step Deterministic Sequence:
    1. Read-only audit & gating evaluation (Phase 1, no locks held).
    2. Capture immutable ValidationSnapshot via validated factory.
    3. Acquire process mutex (_BASELINE_PROMOTION_LOCK).
    4. Enter SQLite BEGIN IMMEDIATE exclusive write transaction.
    5. Re-read candidate & assert non-temporal invariants under write reservation.
    6. Candidate CCBH-1 recomputation & 3-way hash assertion.
    7. Active baseline query & cardinality verification (|B_active| <= 1).
    8. Active baseline identity CAS (matches snapshot active ID/rev).
    9. Active baseline integrity check (modern CCBH-1 or Option B legacy rejection).
    10. Three-way evidence digest binding assertions.
    11. Drift acceptance structure & covered finding URN-set verification.
    12. Evidence acknowledgments canonical digest verification.
    13. Gating eligibility assertion (can_promote is True, gating_status == PASSED).
    14. Timestamp pre-parsing & strict timezone validation.
    15. Sample single fresh atomic UTC instant (now_cas = datetime.now(timezone.utc)).
    16. Final temporal authorization checks (future rejection, TTL <= 3600s, pre-commit expiry).
    17. Immediate lifecycle mutations (deactivate old active, activate candidate, emit events).
    18. Append successful AuditLog & commit transaction.
    19. Release process mutex in outer finally block.
    """
    # ── STEP 1: Complete Read-Only Validation (Phase 1, No Locks Held) ──
    validation = validate_candidate_baseline(
        db,
        workspace_id=workspace_id,
        candidate_id=candidate_id,
        expected_evidence_digest=expected_evidence_digest,
    )
    if not validation["can_promote"]:
        code = validation.get("error_code", "E_GATING_BLOCKED")
        reasons = "; ".join(validation["gating_reasons"])
        attempt_failure_audit_safely(
            workspace_id=workspace_id,
            anchor_id=validation.get("anchor_resource_id"),
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code=code,
            detail_msg=reasons,
        )
        raise BaselineGatingError(
            message=f"Candidate baseline promotion blocked: {reasons}",
            gating_reasons=validation["gating_reasons"],
            error_code=code,
        )

    # ── STEP 2: Capture Immutable ValidationSnapshot via Validated Factory ──
    snapshot = create_validation_snapshot(
        workspace_id=workspace_id,
        anchor_resource_id=validation["anchor_resource_id"],
        candidate_id=candidate_id,
        candidate_revision_number=validation["revision_number"],
        candidate_snapshot_hash=validation["snapshot_hash"],
        active_baseline_id=validation.get("active_baseline_id"),
        active_baseline_revision=validation.get("active_baseline_revision"),
        active_baseline_snapshot_hash=validation.get("active_baseline_snapshot_hash"),
        expected_evidence_digest=expected_evidence_digest,
        live_evidence_digest=validation["live_evidence_digest"],
        candidate_bound_evidence_digest=validation["candidate_evidence_digest"],
        approved_drift_count=validation.get("approved_drift_count", 0),
        unapproved_drift_count=validation.get("unapproved_drift_count", 0),
        acknowledged_evidence_count=validation.get("acknowledged_evidence_count", 0),
        acceptance_records_digest=validation["acceptance_records_digest"],
        acknowledgments_digest=validation["acknowledgments_digest"],
        gating_status=validation["gating_status"],
        can_promote=validation["can_promote"],
        evaluated_at=validation["evaluated_at"],
    )

    # ── STEP 3: Acquire Process Mutex (_BASELINE_PROMOTION_LOCK) ──
    if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False):
        attempt_failure_audit_safely(
            workspace_id=workspace_id,
            anchor_id=snapshot.anchor_resource_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code="E_SQLITE_BUSY_TIMEOUT",
            detail_msg="Concurrent baseline promotion in progress within this process.",
        )
        raise BaselineBusyError("Another baseline promotion is currently in progress.")

    try:
        # ── STEP 4: Enter SQLite BEGIN IMMEDIATE Exclusive Write Transaction ──
        with atomic_promotion_transaction(db) as conn:

            # ── STEP 5: Re-read Candidate & Assert Non-Temporal Invariants ──
            current_cand = (
                db.query(ResourceConfig)
                .filter(
                    ResourceConfig.id == snapshot.candidate_id,
                    ResourceConfig.workspace_id == snapshot.workspace_id,
                )
                .first()
            )
            if not current_cand:
                raise BaselineConflictError("Candidate baseline disappeared.", "E_CANDIDATE_NOT_FOUND")
            if current_cand.resource_id != snapshot.anchor_resource_id:
                raise BaselineConflictError("Candidate anchor mutated.", "E_CANDIDATE_SCOPE_MUTATED")
            if current_cand.is_active is not False:
                raise BaselineConflictError("Candidate is already active.", "E_CANDIDATE_ALREADY_ACTIVE")
            if current_cand.revision_number != snapshot.candidate_revision_number:
                raise BaselineConflictError("Candidate revision shifted.", "E_CANDIDATE_REVISION_MUTATED")

            cand_payload = current_cand.config_payload or {}
            if cand_payload.get("status") != "CANDIDATE":
                raise BaselineConflictError("Candidate status shifted.", "E_CANDIDATE_STATUS_MUTATED")
            if cand_payload.get("config_type") != "HARNESS_BASELINE":
                raise BaselineConflictError("Candidate config_type invalid.", "E_CANDIDATE_CONFIG_TYPE_MUTATED")

            # ── STEP 6: Candidate CCBH-1 Recomputation & 3-Way Assertion ──
            recomputed_cand_hash = compute_ccbh1_snapshot_hash(cand_payload)
            if recomputed_cand_hash != cand_payload.get("snapshot_hash"):
                raise BaselineConflictError("Candidate stored snapshot_hash corrupted.", "E_CANDIDATE_HASH_MUTATED")
            if recomputed_cand_hash != snapshot.candidate_snapshot_hash:
                raise BaselineConflictError("Candidate payload shifted after validation.", "E_CANDIDATE_HASH_MUTATED")

            # ── STEP 7: Active Baseline Query & Cardinality Verification ──
            active_rows = (
                db.query(ResourceConfig)
                .filter(
                    ResourceConfig.workspace_id == snapshot.workspace_id,
                    ResourceConfig.resource_id == snapshot.anchor_resource_id,
                    ResourceConfig.is_active == True,
                )
                .all()
            )
            if len(active_rows) > 1:
                raise BaselineConflictError(
                    f"Active cardinality invariant violated: {len(active_rows)} active rows found.",
                    "E_ACTIVE_BASELINE_CARDINALITY_VIOLATION",
                )
            current_active = active_rows[0] if active_rows else None

            # ── STEP 8: Active Baseline Identity CAS ──
            if snapshot.active_baseline_id is None:
                if current_active is not None:
                    raise BaselineConflictError("Active baseline appeared concurrently.", "E_ACTIVE_BASELINE_APPEARED")
            else:
                if current_active is None:
                    raise BaselineConflictError("Active baseline disappeared.", "E_ACTIVE_BASELINE_DISAPPEARED")
                if (
                    current_active.id != snapshot.active_baseline_id
                    or current_active.revision_number != snapshot.active_baseline_revision
                ):
                    raise BaselineConflictError("Active baseline revision shifted.", "E_ACTIVE_BASELINE_SHIFTED")

                # ── STEP 9: Active Baseline Integrity & Option B Legacy Check ──
                active_payload = current_active.config_payload or {}
                if is_legacy_h1_baseline(current_active):
                    raise BaselineConflictError(
                        "Active baseline is legacy H1; cryptographic payload verification unavailable.",
                        "E_LEGACY_BASELINE_UNVERIFIABLE",
                    )
                else:
                    recomputed_active = compute_ccbh1_snapshot_hash(active_payload)
                    stored_active = active_payload.get("snapshot_hash")
                    if (
                        recomputed_active != stored_active
                        or recomputed_active != snapshot.active_baseline_snapshot_hash
                    ):
                        raise BaselineConflictError("Active baseline payload mutated.", "E_ACTIVE_BASELINE_HASH_MUTATED")

            # ── STEP 10: Three-Way Evidence Binding Assertions ──
            if snapshot.expected_evidence_digest != snapshot.live_evidence_digest:
                raise BaselineConflictError("Operator expected digest mismatch.", "E_DIGEST_DESYNCHRONIZED")
            if snapshot.candidate_bound_evidence_digest != snapshot.live_evidence_digest:
                raise BaselineConflictError("Candidate bound digest mismatch.", "E_CANDIDATE_EVIDENCE_DESYNCHRONIZED")
            if cand_payload.get("unified_evidence_digest") != snapshot.candidate_bound_evidence_digest:
                raise BaselineConflictError("Candidate payload evidence digest shifted.", "E_CANDIDATE_EVIDENCE_DESYNCHRONIZED")

            # ── STEP 11: Drift Acceptance Structure & Covered URN Verification ──
            cand_acceptances = cand_payload.get("drift_acceptance_records", [])
            if compute_canonical_acceptance_digest(cand_acceptances) != snapshot.acceptance_records_digest:
                raise BaselineConflictError("Drift acceptance records mutated.", "E_ACCEPTANCE_BINDING_MUTATED")
            for acc in cand_acceptances:
                if acc.get("evidence_digest_bound") != snapshot.live_evidence_digest:
                    raise BaselineConflictError("Acceptance record bound digest mismatch.", "E_ACCEPTANCE_EVIDENCE_DESYNCHRONIZED")
                if compute_urn_set_digest(acc.get("covered_findings", [])) != acc.get("urn_set_digest"):
                    raise BaselineConflictError("Acceptance record URN set digest mismatch.", "E_URN_SET_DIGEST_MISMATCH")

            # ── STEP 12: Evidence Acknowledgments Verification ──
            cand_acks = cand_payload.get("evidence_acknowledgments", [])
            if compute_canonical_acknowledgment_digest(cand_acks) != snapshot.acknowledgments_digest:
                raise BaselineConflictError("Evidence acknowledgments mutated.", "E_ACKNOWLEDGMENT_BINDING_MUTATED")
            for ack in cand_acks:
                if ack.get("evidence_digest_bound") != snapshot.live_evidence_digest:
                    raise BaselineConflictError("Acknowledgment bound digest mismatch.", "E_ACKNOWLEDGMENT_EVIDENCE_DESYNCHRONIZED")

            # ── STEP 13: Gating Eligibility Invariant Check (Stage A Final Check) ──
            if snapshot.gating_status != "PASSED" or not snapshot.can_promote:
                raise BaselineConflictError("Candidate baseline gating status ineligible for promotion.", "E_GATING_INELIGIBLE")

            # ── STEP 14: Timestamp Pre-Parsing & Strict Validation (Stage B) ──
            eval_dt = parse_and_validate_iso_timestamp(snapshot.evaluated_at, "evaluated_at")
            parsed_acceptances = []
            for acc in cand_acceptances:
                exp_dt = parse_and_validate_iso_timestamp(
                    acc.get("expires_at"),
                    f"acceptance '{acc.get('record_id')}' expires_at",
                )
                parsed_acceptances.append((acc, exp_dt))

            # ── STEP 15: Single Fresh Atomic UTC Instant Sampling (Stage C) ──
            now_cas = datetime.now(timezone.utc)

            # ── STEP 16: Final Temporal Authorization Checks (Stage D) ──
            evidence_age = (now_cas - eval_dt).total_seconds()
            if evidence_age < 0:
                raise BaselineConflictError(
                    f"Validation snapshot timestamp is in the future ({snapshot.evaluated_at}); clock desynchronization or tampering detected.",
                    "E_EVIDENCE_TIMESTAMP_IN_FUTURE",
                    conflict_details={"evaluated_at": snapshot.evaluated_at, "current_time": now_cas.isoformat(), "delta_seconds": evidence_age},
                )
            if evidence_age > MAX_EVIDENCE_VALIDATION_AGE_SECONDS:
                raise BaselineConflictError(
                    f"Validation snapshot expired: evaluated {evidence_age:.0f}s ago (max: {MAX_EVIDENCE_VALIDATION_AGE_SECONDS}s); re-validation required.",
                    "E_EVIDENCE_VALIDATION_STALE",
                    conflict_details={"evidence_age_seconds": evidence_age, "max_allowed_seconds": MAX_EVIDENCE_VALIDATION_AGE_SECONDS},
                )

            for acc, exp_dt in parsed_acceptances:
                if exp_dt <= now_cas:
                    raise BaselineConflictError(
                        f"Acceptance record '{acc.get('record_id')}' expired at {acc.get('expires_at')} prior to commit.",
                        "E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                        conflict_details={"record_id": acc.get("record_id"), "expired_at": acc.get("expires_at"), "current_time": now_cas.isoformat()},
                    )

            # ── STEP 17: Immediate Lifecycle Mutations (Stage E - Zero intervening checks) ──
            superseded_id = None
            superseded_rev = None
            if current_active:
                superseded_id = current_active.id
                superseded_rev = current_active.revision_number
                current_active.is_active = False
                db.add(HistoricalEvent(
                    resource_id=snapshot.anchor_resource_id,
                    workspace_id=snapshot.workspace_id,
                    event_type="BASELINE_SUPERSEDED",
                    severity="INFO",
                    summary=f"Baseline revision #{superseded_rev} superseded by #{current_cand.revision_number}",
                    payload={
                        "superseded_baseline_id": superseded_id,
                        "superseded_revision": superseded_rev,
                        "new_baseline_id": current_cand.id,
                        "new_revision": current_cand.revision_number,
                        "actor": actor,
                    },
                    occurred_at=now_cas,
                ))

            current_cand.is_active = True
            cand_payload["status"] = "VALIDATED"
            cand_payload["promoted_at"] = now_cas.isoformat()
            cand_payload["promoted_by"] = actor
            cand_payload["change_reason"] = change_reason or f"Promoted candidate baseline #{current_cand.revision_number}"
            current_cand.config_payload = cand_payload
            current_cand.change_reason = cand_payload["change_reason"]

            db.add(HistoricalEvent(
                resource_id=snapshot.anchor_resource_id,
                workspace_id=snapshot.workspace_id,
                event_type="BASELINE_PROMOTED",
                severity="INFO",
                summary=f"Candidate baseline #{current_cand.revision_number} promoted to VALIDATED active status",
                payload={
                    "baseline_id": current_cand.id,
                    "revision_number": current_cand.revision_number,
                    "snapshot_hash": cand_payload.get("snapshot_hash"),
                    "actor": actor,
                    "superseded_revision": superseded_rev,
                },
                occurred_at=now_cas,
            ))

            # ── STEP 18: Append Success AuditLog & Commit Transaction ──
            db.add(AuditLog(
                workspace_id=snapshot.workspace_id,
                resource_id=snapshot.anchor_resource_id,
                actor=actor,
                action_name="HARNESS_BASELINE_PROMOTED",
                risk_level="CONFIRMED",
                execution_status="SUCCEEDED",
                sanitized_params={
                    "candidate_id": current_cand.id,
                    "revision_number": current_cand.revision_number,
                    "snapshot_hash": cand_payload.get("snapshot_hash"),
                    "superseded_id": superseded_id,
                },
                outcome_summary=f"Baseline #{current_cand.revision_number} successfully promoted to active state.",
                duration_ms=0,
                executed_at=now_cas,
            ))

    except BaselineConflictError as exc:
        attempt_failure_audit_safely(
            workspace_id=workspace_id,
            anchor_id=snapshot.anchor_resource_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code=exc.error_code,
            detail_msg=exc.message,
        )
        raise
    except BaselineBusyError as exc:
        attempt_failure_audit_safely(
            workspace_id=workspace_id,
            anchor_id=snapshot.anchor_resource_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code="E_SQLITE_BUSY_TIMEOUT",
            detail_msg=str(exc),
        )
        raise
    except Exception as exc:
        attempt_failure_audit_safely(
            workspace_id=workspace_id,
            anchor_id=snapshot.anchor_resource_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code="E_INTERNAL_TRANSACTION_FAILURE",
            detail_msg=f"Unexpected internal failure: {type(exc).__name__}",
        )
        raise
    finally:
        # ── STEP 19: Release Process Mutex ──
        _BASELINE_PROMOTION_LOCK.release()

    return {
        "baseline_id": snapshot.candidate_id,
        "workspace_id": snapshot.workspace_id,
        "anchor_resource_id": snapshot.anchor_resource_id,
        "revision_number": snapshot.candidate_revision_number,
        "status": "VALIDATED",
        "is_active": True,
        "snapshot_hash": snapshot.candidate_snapshot_hash,
        "promoted_at": now_cas.isoformat(),
        "promoted_by": actor,
        "change_reason": change_reason,
        "superseded_baseline_id": superseded_id,
        "superseded_revision_number": superseded_rev,
    }
```

---

## 6. Reconciliation E — Comprehensive Reconciled OCC Test Inventory

The OCC test suite is structured into three mutually exclusive categories, with zero ID gaps, zero count mismatches, and complete coverage of all 17 mandatory criteria.

```
Total Test Inventory: 56 Entries
  ├── Class 1: Executable Single-Process Tests:  49 Tests
  ├── Class 2: Multi-Process Specification Contracts: 5 Contracts
  └── Class 3: Policy & Architecture Assertions:      2 Assertions
```

### Class 1: Executable Single-Process Runtime Tests (49 Tests)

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
| **OCC-13** | Non-Baseline Immunity | PHP toolchain config marked active in DB | *Success* | 200 |
| **OCC-14A**| Reconciled Same-Process Contention | WS-A promotes while WS-B holds mutex | `BaselineBusyError` | 409 |
| **OCC-15** | Out-of-Band Audit on Failure | Injected CAS failure during Phase 3 | `BaselineConflictError` (Audit logged) | 409 |
| **OCC-16** | Modern Active Payload Mutated | Active payload changed; hash unchanged | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 |
| **OCC-17** | Modern Active Hash Mutated | Active stored hash edited; payload intact | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 |
| **OCC-18** | Legacy H1 Active Boundary | Active baseline is Legacy H1 Rev 2 | `E_LEGACY_BASELINE_UNVERIFIABLE` | 409 |
| **OCC-19** | Candidate Evidence Mismatch | Candidate bound digest $\neq$ live digest | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-20** | Acceptance Record Altered | Acceptance rationale edited in candidate | `E_ACCEPTANCE_BINDING_MUTATED` | 409 |
| **OCC-21** | Acknowledgment Altered | Ack limitation category altered in DB | `E_ACKNOWLEDGMENT_BINDING_MUTATED` | 409 |
| **OCC-22** | Acceptance Digest Mismatch | Acceptance bound to old evidence digest | `E_ACCEPTANCE_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-23** | Acknowledgment Digest Mismatch | Ack bound to foreign evidence digest | `E_ACKNOWLEDGMENT_EVIDENCE_DESYNCHRONIZED` | 409 |
| **OCC-24** | URN-Set Digest Tampered | Covered finding modified; digest untouched | `E_URN_SET_DIGEST_MISMATCH` | 409 |
| **OCC-25** | Duplicate Active Rows Detected | 2 active rows seeded for anchor | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 |
| **OCC-26** | Duplicate Active (One Matching) | 2 active rows seeded; 1 matches snapshot | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 |
| **OCC-27** | Zero Lifecycle Mutation on CAS Failure | Inspect DB after any failed promotion step | Zero DB mutation; primary 409 | 409 |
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
| **OCC-38** | Naive Timestamp Rejected | `expires_at` lacks timezone offset | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 |
| **OCC-39** | Malformed Timestamp Rejected | `expires_at` is invalid string `not-a-date` | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 |
| **OCC-40** | Snapshot Immutability Integrity | Test attempts `snapshot.candidate_id = "x"` | `FrozenInstanceError` | N/A |
| **OCC-41** | Same-Process Different-Anchor | Anchor 1 holds mutex; Anchor 2 attempts | `BaselineBusyError` | 409 |
| **OCC-44** | Guaranteed Mutex Release | Inject exception during Phase 3 | `BaselineConflictError`; mutex released | 409 |
| **OCC-45** | Unrelated OperationalError Propagation | Injected disk I/O error (`SQLITE_IOERR`) | `OperationalError` re-raised (not 409) | 500 |
| **OCC-46A**| Evidence Snapshot Age Boundary Valid | Elapsed time since validation is exactly 3600s | *Success* | 200 |
| **OCC-46B**| Evidence Snapshot Age Stale Rejection | Elapsed time since validation is 3601s | `E_EVIDENCE_VALIDATION_STALE` | 409 |
| **OCC-47** | Future Snapshot Timestamp Rejected | `evaluated_at` is 60s in the future | `E_EVIDENCE_TIMESTAMP_IN_FUTURE` | 409 |
| **OCC-48** | Factory Active Baseline Consistency | Invalid nullable active baseline combinations | `ValueError` | N/A |
| **OCC-49** | Factory Scalar Type Enforcement | Non-scalar or boolean passed for integer | `TypeError` | N/A |
| **OCC-50** | Gating Rejection Failure Audit | Promotion blocked by gating reasons | `BaselineGatingError` (Audit logged) | 400 |
| **OCC-51** | Audit Logger Exception Non-Masking | Audit table raises exception during logging | Primary `BaselineConflictError` intact | 409 |

### Class 2: Multi-Process Specification Contracts (5 Contracts)

| Contract ID | Objective | Injected Condition | Expected Behavior |
|---|---|---|---|
| **OCC-03** | Multi-Process Stale Snapshot Race | P1 & P2 sync at mp.Barrier; P1 commits | P1 commits; P2 fails CAS with `E_ACTIVE_BASELINE_SHIFTED` |
| **OCC-04** | Multi-Process Empty-Set First Baseline | 2 processes promote on 0 active baselines | Exactly 1 active baseline created; P2 fails CAS with `E_ACTIVE_BASELINE_APPEARED` |
| **OCC-14B**| Multi-Process Sequential Commit | Process 1 (WS-A) & Process 2 (WS-B) write DB | Both commit sequentially via SQLite `BEGIN IMMEDIATE` |
| **OCC-42** | Multi-Process Writer Lock Timeout | Process 1 holds write lock $> 15000\text{ms}$ | SQLite busy_timeout triggers in P2; P2 raises `BaselineBusyError` |
| **OCC-43** | External Writer Audit Contention | Writer lock held while failure audit runs | Primary 409 preserved; audit failure swallowed & logged |

### Class 3: Policy & Architecture Assertions (2 Assertions)

- **OCC-POLICY-01:** Formal operator ratification of Option D: Baseline promotion guarantees consistency against the evidence evaluated at $T_{\text{eval}}$, bounded by `MAX_EVIDENCE_VALIDATION_AGE_SECONDS = 3600`.
- **OCC-POLICY-02:** Future PostgreSQL Migration Concurrency Strategy: Anchor-row serialization (`SELECT ... FROM resources FOR UPDATE`) combined with partial unique index constraint.

---

## 7. Repository and Safety Boundaries

### 7.1 Preservation Evidence
1. **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Strictly unmodified).
2. **Working Tree State:** All 11 pre-existing modified tracked files and all untracked artifacts remain completely undisturbed.
3. **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never accessed, opened, queried, or connected to.
4. **Strict Read-Only Execution:** Zero production source files, tests, configurations, ADRs, or database schemas were modified during Phase H2.5-D.2.3.6.

---

## 8. Remaining Risks and Implementation Assumptions

1. **Test Execution Scope:** When implementation authorization is granted, the 49 unit tests and 5 multi-process test specifications must be implemented in `backend/tests/test_phase_h2_5_occ_remediation.py` and executed strictly against disposable isolated SQLite instances.
2. **Phase H1 Legacy Active Baselines:** In workspaces anchored to an active Phase H1 baseline, promoting a candidate without a prior migration ceremony will fail closed with `E_LEGACY_BASELINE_UNVERIFIABLE`. This is a deliberate, fail-closed security boundary.

---

## 9. Final Gate Recommendation

### **Gate Recommendation: `OCC CONTRACT LOCKED & IMPLEMENTATION-READY`**

**Grounds for Final Gate Lock:**
- **Temporal Boundary Closed:** Stage A non-temporal assertions (including gating status) are completely evaluated before Stage B timestamp parsing and Stage C atomic timestamp sampling. Stage E immediate mutation proceeds with zero intervening checks.
- **Audit Isolation Guaranteed:** The `attempt_failure_audit_safely` helper guarantees that audit logging failures never alter or mask the authoritative primary error code, HTTP status, or conflict diagnostics.
- **SQLite Classification Proved:** Driver inspection confirms `sqlite_errorcode` (5, 6) and `sqlite_errorname` on `OperationalError.orig`, preventing false positives from unrelated operational failures.
- **Inventory Meticulously Reconciled:** The test inventory contains exactly 49 Executable Single-Process Tests, 5 Multi-Process Specification Contracts, and 2 Policy Assertions (56 total items) with zero enumeration gaps.
- **Implementation Allowlist Strictly Locked:**
  1. `backend/app/domains/governance/baseline_service.py`
  2. `backend/app/domains/governance/baseline_schemas.py`
  3. `backend/app/api/v1/router.py`
  4. `backend/tests/test_phase_h2_5_occ_remediation.py`

**Implementation Authorization:** Strictly **NOT GRANTED**.  
**Phase H2.5-D.3:** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
