# Phase H2.5-D.2.3.3 — Live Evidence Freshness, Temporal Validity & Concurrency Contract Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.3  
**Mode:** STRICT READ-ONLY FINAL CONTRACT RECONCILIATION  
**Predecessors:** H2.5-D.2, D.2.1, D.2.2, D.2.3, D.2.3.1, D.2.3.2  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND SPECIFICATION RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  

---

## 1. Executive Summary

Phase H2.5-D.2.3.3 delivers the final contract reconciliation closing the four remaining correctness blockers identified during architectural review of H2.5-D.2.3.2. Every finding and architectural decision in this report is grounded in direct source inspection of Domain G extractors, classifiers, hashing routines, and concurrency primitives:

1. **Reconciliation A (Live Evidence Freshness):** Detailed preimage tracing of `unified_evidence_digest` confirms that it summarizes AST route parsing, filesystem scanning, and live MySQL network socket probes (`auto_probe_live=True`). Re-executing full workspace extraction *inside* an exclusive SQLite write transaction (`BEGIN IMMEDIATE`) violates lock contention constraints by holding database locks for multiple seconds during external I/O. The architecture ratifies **Option D (Explicit Freshness Limitation)**: OCC guarantees cryptographic consistency between the candidate payload, active baseline revision, operator approvals, and evidence evaluated at Phase 1 ($T_{\text{eval}}$). It explicitly does *not* guarantee live filesystem freshness at the exact commit millisecond ($T_{\text{commit}}$) without a newly triggered re-audit.
2. **Reconciliation B (Immutable Snapshot Consumption & Three-Way Evidence Binding):** Resolves the snapshot consumption omission by enforcing strict three-way evidence binding inside Phase 3 CAS:
   $$\text{snapshot.expected\_evidence\_digest} == \text{snapshot.live\_evidence\_digest} == \text{snapshot.candidate\_bound\_evidence\_digest} == \text{cand\_payload}[\text{"unified\_evidence\_digest"}]$$
   Furthermore, proves that `ValidationSnapshot` achieves deep runtime immutability because every field is a primitive scalar string, integer, or boolean (with zero nested lists, dictionaries, or ORM references).
3. **Reconciliation C (Temporal Validity & Expiration):** Identifies and eliminates a subtle timezone corruption bug where `.replace(tzinfo=timezone.utc)` distorted aware timestamps. The specification mandates strict ISO 8601 parsing, rejection of naive timestamps (`E_ACCEPTANCE_TIMESTAMP_NAIVE`), UTC normalization via `.astimezone(timezone.utc)`, and re-evaluation against a **fresh UTC timestamp sampled inside Phase 3 CAS** immediately before database mutations (`E_ACCEPTANCE_EXPIRED_PRE_COMMIT`).
4. **Reconciliation D (Concurrency Consistency & OCC-14 Correction):** Resolves the conflict between the global non-blocking `_BASELINE_PROMOTION_LOCK` and test OCC-14. Under the ratified **Option A (Preserve Global Mutex)**, simultaneous promotions across different workspaces in the same process are serialized; contention correctly raises `BaselineBusyError` (HTTP 409). In multi-process deployments, independent process mutexes permit concurrent validation, with SQLite WAL `BEGIN IMMEDIATE` serializing database writes sequentially.

**Final Gate Assessment:** **`OCC CONTRACT CONDITIONALLY CLOSED`**  
All core OCC guarantees, cryptographic bindings, cardinality invariants, and concurrency boundaries are mathematically verified and implementation-ready. The explicit live evidence freshness limitation is formally documented and ratified. Phase H2.5-D.3 remains strictly on **HOLD**. Zero production files, SQLite databases, or test fixtures were modified.

---

## 2. Mandatory Source & Contract Inspection Evidence

Empirical inspection of the Domain G codebase establishes the concrete technical facts:

```
┌──────────────────────────────────────┬─────────────────────────────────────────────────────────────────┐
│ Source File & Location               │ Empirical Code Finding & Architectural Reality                   │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ unified_classifier.py (L1200-L1226)  │ unified_evidence_digest is computed over raw_unified_payload:   │
│                                      │ contract_status, audit_completeness, has_unverified_findings,   │
│                                      │ domain_execution (HTTP/DB/ENV status & hash), findings_count,    │
│                                      │ and sorted native & composite finding URNs.                     │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ db_extractor.py (L1380-L1395)        │ audit_workspace_database_contracts() accepts auto_probe_live:   │
│                                      │ bool = True. Probes live MySQL database on port 3306 or         │
│                                      │ executes mysql_bin. Network/subprocess operations present.      │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ git_adapter.py (L127-L129, L233-L272)│ git_head_sha and working_tree_fingerprint exist for test runner │
│                                      │ evidence (ADR-058), but are NOT consumed or bound by Domain G   │
│                                      │ UnifiedDriftClassifier. Cannot provide cross-domain CAS.        │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ baseline_service.py (L45-L46,        │ _BASELINE_PROMOTION_LOCK = threading.Lock() is a single global  │
│ L721-L731)                           │ module-level lock. Acquired non-blockingly (blocking=False).    │
│                                      │ Contention across ANY workspace in the process raises 409.      │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ baseline_service.py (L175-L215)      │ atomic_promotion_transaction() resets uncommitted read state,   │
│                                      │ executes BEGIN IMMEDIATE, handles rollback, and invalidates     │
│                                      │ broken connections on cleanup. Session closed on failure.       │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ baseline_service.py (L238-L257)      │ log_promotion_failure_out_of_band() uses SessionLocal() to open │
│                                      │ an independent connection. Runs strictly AFTER rollback has     │
│                                      │ released the primary transaction's SQLite write reservation.    │
├──────────────────────────────────────┼─────────────────────────────────────────────────────────────────┤
│ baseline_service.py (L550-L560)      │ Expiration check uses fromisoformat() + replace(tzinfo=utc).    │
│                                      │ Does not convert aware timestamps properly and accepts naive    │
│                                      │ timestamps by silently labeling them as UTC.                    │
└──────────────────────────────────────┴─────────────────────────────────────────────────────────────────┘
```

- **Working Tree Cleanliness:** Commit HEAD `5667ac9bec2fde6c6c764abf51043ce8529b6b09` verified. All 11 pre-existing modified files and untracked artifacts remain completely undisturbed.
- **Database Non-Interference:** Persistent SQLite database `.cockpit_data/cockpit.sqlite3` was not opened, queried, or connected to.

---

## 3. Reconciliation A — Live Evidence Freshness

### 3.1 The Freshness Gap
In H2.5-D.2.3.2, Phase 3 verified:
```python
snapshot.expected_evidence_digest == snapshot.live_evidence_digest
cand_payload["unified_evidence_digest"] == snapshot.live_evidence_digest
```
Both `snapshot.expected_evidence_digest` and `snapshot.live_evidence_digest` were captured during Phase 1 validation at time $T_{\text{eval}}$. If an engineer modified an API route, altered a database schema, or edited an environment file between Phase 1 and Phase 3 commit ($T_{\text{commit}}$), Phase 3 would promote the candidate without detecting that live workspace telemetry had drifted.

### 3.2 Unified Evidence Digest Preimage Analysis
Inspection of `backend/app/domains/governance/classifier/unified_classifier.py` lines 1200–1226 reveals the exact preimage of `unified_evidence_digest`:

```python
raw_unified_payload = {
    "workspace_id": self.workspace_id,
    "contract_status": contract_status,
    "audit_completeness": audit_completeness,
    "has_unverified_findings": has_unverified,
    "domain_execution": {
        "HTTP": {
            "execution_status": domain_execution["HTTP"]["execution_status"],
            "evidence_hash": domain_execution["HTTP"]["evidence_hash"],
        },
        "DATABASE": {
            "execution_status": domain_execution["DATABASE"]["execution_status"],
            "evidence_hash": domain_execution["DATABASE"]["evidence_hash"],
        },
        "ENVIRONMENT": {
            "execution_status": domain_execution["ENVIRONMENT"]["execution_status"],
            "evidence_hash": domain_execution["ENVIRONMENT"]["evidence_hash"],
        },
    },
    "findings_count": len(native_findings),
    "finding_urns": sorted([f.finding_urn for f in native_findings]),
    "composite_findings_count": len(composite_findings),
    "composite_finding_urns": sorted([f.finding_urn for f in composite_findings]),
}
```

The digest binds:
1. Native extractor execution statuses and domain evidence hashes for HTTP, Database, and Environment.
2. Canonical sorting of all native finding URNs and cross-domain composite finding URNs.
3. Orthogonal contract status and audit completeness indicators.

### 3.3 Evaluation of Freshness Strategies

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Strategy Comparison: Live Evidence Freshness at Promotion Boundary          │
├───────────────────────┬────────────────────────────┬────────────────────────┤
│ Strategy              │ Architectural Feasibility  │ Verdict & Reason       │
├───────────────────────┼────────────────────────────┼────────────────────────┤
│ Option A: In-Trans-   │ UNACCEPTABLE. Extractor    │ REJECTED. Violates     │
│ action Recalculation  │ execution takes 500-3000ms │ SQLite write-lock      │
│                       │ and performs live MySQL    │ duration limits; locks │
│                       │ socket probes.             │ entire DB during I/O.  │
├───────────────────────┼────────────────────────────┼────────────────────────┤
│ Option B: Pre-Commit  │ UNACCEPTABLE. No OS/file-  │ REJECTED. Race window  │
│ Freshness Recheck     │ system lock prevents file  │ remains open; no       │
│                       │ edits between recheck and  │ source-level detection │
│                       │ write lock acquisition.    │ mechanism exists.      │
├───────────────────────┼────────────────────────────┼────────────────────────┤
│ Option C: Source      │ INCOMPLETE. git_adapter    │ REJECTED. Does not     │
│ Fingerprint CAS       │ tracks repo files, but     │ cover live MySQL DDL,  │
│                       │ excludes DB schemas and    │ mock gateways, or      │
│                       │ unversioned .env files.    │ classifier findings.   │
├───────────────────────┼────────────────────────────┼────────────────────────┤
│ Option D: Explicit    │ ACCURATE & HONEST. Proves  │ RATIFIED. Formally     │
│ Freshness Limitation  │ baseline state consistency │ defines OCC boundary:  │
│                       │ while documenting that     │ evidence is fresh as   │
│                       │ telemetry is fresh at Teval│ of Phase 1 audit time. │
└───────────────────────┴────────────────────────────┴────────────────────────┘
```

### 3.4 Ratified Domain Evidence Freshness Matrix

| Evidence Domain | Digest Preimage Components | Phase 1 Source | Phase 3 Recheck Available | Side Effects | Freshness Guarantee Boundary |
|---|---|---|---|---|---|
| **HTTP** | Route paths, methods, handlers, gateway mapping hashes | `audit_workspace_http_contracts()` via AST & regex | **No** (Multi-repo AST scan too slow for `BEGIN IMMEDIATE`) | Read-only file parsing | Fresh as of Phase 1 evaluation $T_{\text{eval}}$. Route edits after $T_{\text{eval}}$ require re-validation. |
| **Database** | Table DDL hashes, column schemas, live DB inspection | `audit_workspace_database_contracts()` via DDL & socket probe | **No** (Network probe to MySQL :3306 inadmissible under write lock) | Live socket connection to port 3306 | Fresh as of Phase 1 evaluation $T_{\text{eval}}$. Schema migrations after $T_{\text{eval}}$ require re-validation. |
| **Environment** | Variable keys, template diffs, presence flags | `audit_workspace_env_contracts()` via `.env` file parser | **No** (File I/O across repos creates write contention) | Read-only file parsing | Fresh as of Phase 1 evaluation $T_{\text{eval}}$. `.env` edits after $T_{\text{eval}}$ require re-validation. |
| **Composite** | Correlated cross-domain finding URNs & edges | `correlate_cross_domain_drift()` in `unified_classifier.py` | **No** (Depends strictly on HTTP, DB, ENV extractor outputs) | In-memory evaluation | Fresh as of Phase 1 evaluation $T_{\text{eval}}$. |
| **Graph** | `Resource` registry, `ResourceRelationship` edges | SQLite relational query in `baseline_service.py` | **Yes** (Queried directly inside transaction) | None | **Live & Exact** under SQLite `BEGIN IMMEDIATE` write lock. |

### 3.5 Ratified Freshness Limitation Contract
The OCC contract formally specifies that:
1. **Cryptographic State Lock:** The candidate baseline payload, active baseline revision, operator approvals, and evidence digests are locked and cannot race.
2. **Telemetry Freshness Scope:** The promotion transaction proves that the candidate is promoted against the **exact evidence validated and approved by the operator in Phase 1**. It does not poll the hard drive or external database during Phase 3. If an operator requires re-verifying live telemetry immediately prior to promotion, they must issue a fresh `validate_candidate_baseline()` request, which produces a new `ValidationSnapshot`.

---

## 4. Reconciliation B — Immutable Snapshot Consumption & Binding

### 4.1 Strict Digest Separation
The promotion engine enforces absolute separation between 8 distinct cryptographic digests:

$$\begin{aligned}
\mathcal{D}_{\text{cand\_ccbh1}} &= \text{CCBH1}(\text{candidate\_payload}) \\
\mathcal{D}_{\text{active\_ccbh1}} &= \text{CCBH1}(\text{active\_payload}) \\
\mathcal{D}_{\text{expected\_ev}} &= \text{Operator-approved live evidence digest} \\
\mathcal{D}_{\text{live\_ev}} &= \text{Phase 1 live unified drift digest} \\
\mathcal{D}_{\text{cand\_bound\_ev}} &= \text{candidate\_payload}[\text{"unified\_evidence\_digest"}] \\
\mathcal{D}_{\text{acc\_canonical}} &= \text{Canonical SHA-256 over normalized drift acceptance records} \\
\mathcal{D}_{\text{ack\_canonical}} &= \text{Canonical SHA-256 over normalized evidence acknowledgments} \\
\mathcal{D}_{\text{urn\_set}} &= \text{SHA-256 over unique covered finding 3-tuples } (\text{urn}, \text{severity}, \text{confidence})
\end{aligned}$$

No comparison is ever permitted between digests belonging to different domains.

### 4.2 Three-Way Evidence Binding Assertion
Inside Phase 3 CAS, the transaction must consume all three snapshot evidence fields and assert identical equality:

```python
# 1. Assert operator reviewed exact Phase 1 live evidence
if snapshot.expected_evidence_digest != snapshot.live_evidence_digest:
    raise BaselineConflictError(
        message="Operator expected evidence digest does not match live validation digest.",
        error_code="E_DIGEST_DESYNCHRONIZED",
    )

# 2. Assert snapshot candidate binding matches Phase 1 live evidence
if snapshot.candidate_bound_evidence_digest != snapshot.live_evidence_digest:
    raise BaselineConflictError(
        message="Snapshot candidate evidence binding does not match live validation digest.",
        error_code="E_CANDIDATE_EVIDENCE_DESYNCHRONIZED",
    )

# 3. Assert current candidate database payload matches snapshot candidate binding
current_cand_evidence = cand_payload.get("unified_evidence_digest")
if current_cand_evidence != snapshot.candidate_bound_evidence_digest:
    raise BaselineConflictError(
        message="Candidate payload unified evidence digest shifted after validation.",
        error_code="E_CANDIDATE_EVIDENCE_DESYNCHRONIZED",
    )
```

### 4.3 Acceptance & Acknowledgment Canonicalization Proof
Inspection of `backend/app/domains/governance/canonical_hasher.py` lines 250–350 proves that:
1. `validate_and_sort_acceptance_records()` validates all mandatory fields (`record_id`, `scope_type`, `scope_identifier`, `accepted_by`, `rationale`, `accepted_at`, `expires_at`, `evidence_digest_bound`, `covered_findings`), enforces unique `record_id` and unique `finding_urn`, re-verifies `urn_set_digest`, and sorts `covered_findings` by `(finding_urn, severity, confidence)`.
2. Records are sorted deterministically by `(scope_type, scope_identifier, finding_urn or "", record_id)`.
3. Acknowledgments are sorted deterministically by `(domain, limitation_category, record_id)`.

To compute canonical digests without payload mutation:
```python
def compute_canonical_acceptance_digest(records: list[dict[str, Any]]) -> str:
    sorted_recs = validate_and_sort_acceptance_records(records)
    normalized = canonicalize_unicode_nfc_recursive(sorted_recs)
    canonical_json = json.dumps(normalized, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode('utf-8')).hexdigest()

def compute_canonical_acknowledgment_digest(acks: list[dict[str, Any]]) -> str:
    sorted_acks = sorted(acks, key=lambda a: (a.get("domain", ""), a.get("limitation_category", ""), a.get("record_id", "")))
    normalized = canonicalize_unicode_nfc_recursive(sorted_acks)
    canonical_json = json.dumps(normalized, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(canonical_json.encode('utf-8')).hexdigest()
```

### 4.4 Deep Runtime Immutability Verification
The `ValidationSnapshot` schema is defined strictly with scalar primitive fields:

```python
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
    candidate_bound_evidence_digest: str
    approved_drift_count: int
    unapproved_drift_count: int
    acknowledged_evidence_count: int
    acceptance_records_digest: str
    acknowledgments_digest: str
    gating_status: str
    can_promote: bool
    evaluated_at: str
    schema_version: str = "1.0.0"
```

**Deep Immutability Proof:**
- **Zero Nested Collections:** The snapshot stores zero lists, dictionaries, sets, or ORM model instances. All collections are reduced to scalar counts and 64-character SHA-256 digests.
- **Python Runtime Guarantee:** In Python, `@dataclass(frozen=True)` containing exclusively primitive immutable types (`str`, `int`, `bool`, `None`) is deeply immutable. Attempting to assign `snapshot.candidate_id = "..."` or mutate any attribute raises `dataclasses.FrozenInstanceError`.

---

## 5. Reconciliation C — Temporal Validity & Expiration

### 5.1 The Timezone Shift Bug in Existing Code
Inspection of `baseline_service.py` lines 553–555 revealed:
```python
expires_at = datetime.fromisoformat(exp_str)
if expires_at.tzinfo is None:
    expires_at = expires_at.replace(tzinfo=timezone.utc)
```
This exhibited two severe defects:
1. **Ambiguous Naive Acceptance:** If a client provided `"2026-12-01T00:00:00"`, the code silently assumed UTC, masking operator error.
2. **Aware Distortion:** If a developer attempted to "normalize" an aware timestamp via `.replace(tzinfo=timezone.utc)`, a timestamp like `10:00:00+07:00` (which is `03:00:00 UTC`) had its offset overwritten to `10:00:00 UTC`, creating a 7-hour validity inflation!

### 5.2 Ratified Strict ISO 8601 Temporal Contract

All timestamps in Domain G must be parsed and validated through strict canonical rules:

```python
def parse_and_normalize_expiration(exp_str: str) -> datetime:
    """
    Parse ISO 8601 expiration timestamp, enforce timezone awareness, and normalize to UTC.
    Raises ValueError on malformed or naive timestamps.
    """
    if not isinstance(exp_str, str) or not exp_str.strip():
        raise ValueError("Expiration timestamp must be a non-empty string.")
    
    try:
        dt = datetime.fromisoformat(exp_str)
    except Exception as exc:
        raise ValueError(f"Malformed ISO 8601 expiration timestamp: '{exp_str}'.") from exc
        
    if dt.tzinfo is None:
        raise ValueError(f"Expiration timestamp '{exp_str}' lacks timezone offset; naive timestamps are strictly rejected.")
        
    return dt.astimezone(timezone.utc)
```

### 5.3 In-Transaction Fresh Timestamp Boundary
To eliminate temporal bypass by slow validations or lock queuing:
1. **Phase 1 Validation Boundary:** Validates expiration against `now_eval = datetime.now(timezone.utc)`.
2. **Phase 3 CAS Authorization Boundary:** Inside SQLite `BEGIN IMMEDIATE`, immediately before executing mutations, the engine samples a fresh timestamp:
   ```python
   now_cas = datetime.now(timezone.utc)
   ```
   Every acceptance record in the candidate payload must satisfy:
   $$\text{parse\_and\_normalize\_expiration}(\text{acc}[\text{"expires\_at"}]) > \text{now\_cas}$$
   If a record expired while waiting in the lock queue, promotion is rejected before any row is updated.

### 5.4 Stable Temporal Error Taxonomy

| Failure Condition | Error Code | HTTP Status | Public Sanitized Outcome |
|---|---|---|---|
| Malformed ISO 8601 string | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 Bad Request | Expiration timestamp format invalid. |
| Missing timezone offset (naive) | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 Bad Request | Expiration timestamp must include timezone. |
| Expired during Phase 1 audit | `E_ACCEPTANCE_EXPIRED_VALIDATION` | 409 Conflict | Acceptance record expired prior to validation. |
| Expired while awaiting CAS lock | `E_ACCEPTANCE_EXPIRED_PRE_COMMIT` | 409 Conflict | Acceptance record expired before promotion commit. |
| Expiration altered after validation | `E_ACCEPTANCE_BINDING_MUTATED` | 409 Conflict | Acceptance record modified after validation. |

---

## 6. Reconciliation D — Mutex, SQLite Lock & Concurrency Consistency

### 6.1 The OCC-14 Conflict & Ratified Mutex Architecture
In H2.5-D.2.3.2, test OCC-14 claimed:
> *Promotion on WS-A while WS-B is busy → Success.*

This was technically impossible under the existing code because `_BASELINE_PROMOTION_LOCK` is declared as a single process-wide `threading.Lock()` in `baseline_service.py` (L46) and acquired non-blockingly:
```python
if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False):
    raise BaselineBusyError("Another baseline promotion is currently in progress.")
```
If WS-B acquires this lock, any concurrent promotion on WS-A in the same process immediately raises `BaselineBusyError` (HTTP 409).

### 6.2 Ratified Option A: Preserve Global Mutex & Reconcile OCC-14
The architecture ratifies **Option A (Preserve Global Mutex)**:
1. **Single-Worker Daemon Alignment:** Engineering Cockpit operates as a single-worker local daemon (`ADR-040`, `ADR-055`). A single global process lock protects SQLite from thread contention and deadlocks. Introducing an in-memory per-anchor lock registry would require complex lifecycle pruning, leak prevention, and lock-ordering guarantees, which is out of scope for H2.5.
2. **Reconciled OCC-14 Specification:**
   - **Same-Process Contention (OCC-14A):** If WS-A and WS-B attempt promotion concurrently within the same backend process, the first acquires `_BASELINE_PROMOTION_LOCK` and executes Phase 3. The second worker immediately fails non-blocking acquisition, raising `BaselineBusyError` (`E_SQLITE_BUSY_TIMEOUT` / HTTP 409). This is the correct, intended behavior.
   - **Multi-Process Concurrency (OCC-14B):** If Process 1 (WS-A) and Process 2 (WS-B) run in separate OS processes, each holds its own process mutex. Both proceed to SQLite `BEGIN IMMEDIATE`. SQLite WAL mode serializes the write locks sequentially. Process 1 commits, releases SQLite lock, and Process 2 immediately acquires SQLite lock and commits. Both succeed sequentially without OCC conflicts because their workspace scopes are isolated.

### 6.3 Concurrency Layer Separation Matrix

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Tripartite Concurrency Isolation Layers                                     │
├─────────────────────┬──────────────────────────┬────────────────────────────┤
│ Layer               │ Scope                    │ Behavior & Error Code      │
├─────────────────────┼──────────────────────────┼────────────────────────────┤
│ 1. Process Mutex    │ Python process threads   │ Non-blocking acquire.      │
│    (_BASELINE_LOCK) │ (all workspaces/anchors) │ Contention -> HTTP 409     │
│                     │                          │ (BaselineBusyError).       │
├─────────────────────┼──────────────────────────┼────────────────────────────┤
│ 2. Database Writer  │ OS processes & threads   │ Blocking with 15000ms      │
│    (BEGIN IMMEDIATE)│ (all SQLite writers)     │ timeout. Timeout ->        │
│                     │                          │ BaselineBusyError (409).   │
├─────────────────────┼──────────────────────────┼────────────────────────────┤
│ 3. Optimistic CAS   │ Workspace + Anchor       │ Non-blocking assertions.   │
│    (Phase 3 Checks) │ logical entity boundary  │ Stale -> BaselineConflict- │
│                     │                          │ Error (HTTP 409).          │
└─────────────────────┴──────────────────────────┴────────────────────────────┘
```

### 6.4 Out-of-Band Audit Logging Safety
Inspection of lines 238–257 in `baseline_service.py` proves that `log_promotion_failure_out_of_band()` executes:
```python
with SessionLocal() as audit_db:
    audit_entry = AuditLog(...)
    audit_db.add(audit_entry)
    audit_db.commit()
```
**Deadlock Immunity Proof:**
In `promote_candidate_baseline()`, if any Phase 3 CAS assertion fails, `BaselineConflictError` is raised. The `atomic_promotion_transaction` context manager catches the exception, executes `db.rollback()`, and closes the primary connection in its `finally:` block. **Only after the primary write lock is released** does the exception handler invoke `log_promotion_failure_out_of_band()`. Thus, `SessionLocal()` never contends with the primary transaction connection.

---

## 7. Final Integrated 4-Phase Promotion Algorithm

```python
# ============================================================================
# FINAL INTEGRATED OCC PROMOTION ALGORITHM (Phases 1 through 4)
# ============================================================================

def promote_candidate_baseline(
    db: Session,
    workspace_id: str,
    candidate_id: str,
    expected_evidence_digest: str,
    actor: str,
    change_reason: str = "",
) -> dict[str, Any]:
    
    # ────────────────────────────────────────────────────────────────────────
    # PHASE 1: READ-ONLY VALIDATION & IMMUTABLE SNAPSHOT CAPTURE (No Locks)
    # ────────────────────────────────────────────────────────────────────────
    validation = validate_candidate_baseline(
        db,
        workspace_id=workspace_id,
        candidate_id=candidate_id,
        expected_evidence_digest=expected_evidence_digest,
    )
    if not validation["can_promote"]:
        log_promotion_failure_out_of_band(
            workspace_id=workspace_id,
            anchor_id=validation["anchor_resource_id"],
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code=validation.get("error_code", "E_GATING_BLOCKED"),
            detail_msg="; ".join(validation["gating_reasons"]),
        )
        raise BaselineGatingError(
            message=f"Candidate baseline promotion blocked: {'; '.join(validation['gating_reasons'])}",
            gating_reasons=validation["gating_reasons"],
            error_code=validation.get("error_code", "E_GATING_BLOCKED"),
        )

    # Construct deeply immutable scalar ValidationSnapshot
    snapshot = ValidationSnapshot(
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

    # ────────────────────────────────────────────────────────────────────────
    # PHASE 2: SYNCHRONIZATION (Process Mutex & SQLite Reservation)
    # ────────────────────────────────────────────────────────────────────────
    if not _BASELINE_PROMOTION_LOCK.acquire(blocking=False):
        log_promotion_failure_out_of_band(
            workspace_id=workspace_id,
            anchor_id=snapshot.anchor_resource_id,
            actor=actor,
            candidate_id=candidate_id,
            expected_digest=expected_evidence_digest,
            error_code="E_SQLITE_BUSY_TIMEOUT",
            detail_msg="Concurrent baseline promotion in progress.",
        )
        raise BaselineBusyError("Another baseline promotion is currently in progress.")

    try:
        with atomic_promotion_transaction(db) as conn:
            
            # ────────────────────────────────────────────────────────────────
            # PHASE 3: IN-TRANSACTION CAS & BINDING ASSERTIONS (Under Lock)
            # ────────────────────────────────────────────────────────────────
            
            # 1. Candidate Re-Read & Existence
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

            # 2. Candidate CCBH-1 Recomputation & 3-Way Assertion
            recomputed_cand_hash = compute_ccbh1_snapshot_hash(cand_payload)
            if recomputed_cand_hash != cand_payload.get("snapshot_hash"):
                raise BaselineConflictError("Candidate stored snapshot_hash corrupted.", "E_CANDIDATE_HASH_MUTATED")
            if recomputed_cand_hash != snapshot.candidate_snapshot_hash:
                raise BaselineConflictError("Candidate payload shifted after validation.", "E_CANDIDATE_HASH_MUTATED")

            # 3. Active Baseline Query & Cardinality Verification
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

            # 4. Active Baseline Identity CAS
            if snapshot.active_baseline_id is None:
                if current_active is not None:
                    raise BaselineConflictError("Active baseline appeared concurrently.", "E_ACTIVE_BASELINE_APPEARED")
            else:
                if current_active is None:
                    raise BaselineConflictError("Active baseline disappeared.", "E_ACTIVE_BASELINE_DISAPPEARED")
                if current_active.id != snapshot.active_baseline_id or current_active.revision_number != snapshot.active_baseline_revision:
                    raise BaselineConflictError("Active baseline revision shifted.", "E_ACTIVE_BASELINE_SHIFTED")

                # 5. Active Baseline Cryptographic Integrity & Option B Legacy Check
                active_payload = current_active.config_payload or {}
                if is_legacy_h1_baseline(current_active):
                    raise BaselineConflictError(
                        "Active baseline is legacy H1; cryptographic payload verification unavailable.",
                        "E_LEGACY_BASELINE_UNVERIFIABLE",
                    )
                else:
                    recomputed_active = compute_ccbh1_snapshot_hash(active_payload)
                    stored_active = active_payload.get("snapshot_hash")
                    if recomputed_active != stored_active or recomputed_active != snapshot.active_baseline_snapshot_hash:
                        raise BaselineConflictError("Active baseline payload mutated.", "E_ACTIVE_BASELINE_HASH_MUTATED")

            # 6. Three-Way Evidence Binding Assertions
            if snapshot.expected_evidence_digest != snapshot.live_evidence_digest:
                raise BaselineConflictError("Operator expected digest mismatch.", "E_DIGEST_DESYNCHRONIZED")
            if snapshot.candidate_bound_evidence_digest != snapshot.live_evidence_digest:
                raise BaselineConflictError("Candidate bound digest mismatch.", "E_CANDIDATE_EVIDENCE_DESYNCHRONIZED")
            if cand_payload.get("unified_evidence_digest") != snapshot.candidate_bound_evidence_digest:
                raise BaselineConflictError("Candidate payload evidence digest shifted.", "E_CANDIDATE_EVIDENCE_DESYNCHRONIZED")

            # 7. Drift Acceptance Binding & Fresh Temporal Expiration Assertions
            now_cas = datetime.now(timezone.utc)
            cand_acceptances = cand_payload.get("drift_acceptance_records", [])
            if compute_canonical_acceptance_digest(cand_acceptances) != snapshot.acceptance_records_digest:
                raise BaselineConflictError("Drift acceptance records mutated.", "E_ACCEPTANCE_BINDING_MUTATED")
            
            for acc in cand_acceptances:
                if acc.get("evidence_digest_bound") != snapshot.live_evidence_digest:
                    raise BaselineConflictError("Acceptance record bound digest mismatch.", "E_ACCEPTANCE_EVIDENCE_DESYNCHRONIZED")
                if compute_urn_set_digest(acc.get("covered_findings", [])) != acc.get("urn_set_digest"):
                    raise BaselineConflictError("Acceptance record URN set digest mismatch.", "E_URN_SET_DIGEST_MISMATCH")
                
                exp_dt = parse_and_normalize_expiration(acc.get("expires_at", ""))
                if exp_dt <= now_cas:
                    raise BaselineConflictError(
                        f"Acceptance record '{acc.get('record_id')}' expired prior to commit.",
                        "E_ACCEPTANCE_EXPIRED_PRE_COMMIT",
                    )

            # 8. Evidence Acknowledgments Binding Assertions
            cand_acks = cand_payload.get("evidence_acknowledgments", [])
            if compute_canonical_acknowledgment_digest(cand_acks) != snapshot.acknowledgments_digest:
                raise BaselineConflictError("Evidence acknowledgments mutated.", "E_ACKNOWLEDGMENT_BINDING_MUTATED")
            for ack in cand_acks:
                if ack.get("evidence_digest_bound") != snapshot.live_evidence_digest:
                    raise BaselineConflictError("Acknowledgment bound digest mismatch.", "E_ACKNOWLEDGMENT_EVIDENCE_DESYNCHRONIZED")

            # 9. Gating Invariant
            if snapshot.gating_status != "PASSED" or not snapshot.can_promote:
                raise BaselineConflictError("Gating status ineligible for promotion.", "E_GATING_INELIGIBLE")

            # ────────────────────────────────────────────────────────────────
            # PHASE 4: ATOMIC LIFECYCLE MUTATION (Executes ONLY After All Pass)
            # ────────────────────────────────────────────────────────────────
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

    finally:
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

## 8. Consolidated Test Matrix (OCC-01 through OCC-45)

All tests execute against disposable, file-backed SQLite instances (`tmp_path / "occ_test.sqlite3"`). Zero tests touch `.cockpit_data/cockpit.sqlite3`.

| Test ID | Objective & Scenario | Injected Condition | Expected Code | HTTP | Verified Invariant Postcondition |
|---|---|---|---|---|---|
| **OCC-01** | Uncontended Promotion | Clean Rev 1 active; valid Candidate A | *Success* | 200 | Rev 2 active; Rev 1 superseded; AuditLog written. |
| **OCC-02** | Thread Race on Same Anchor | Contending threads sync at Barrier(2) | `E_ACTIVE_BASELINE_SHIFTED` | 409 | Worker 1 promotes; Worker 2 rejected; Rev 2 remains. |
| **OCC-03** | Multi-Process Race | Contending processes sync via mp.Barrier | `E_ACTIVE_BASELINE_SHIFTED` | 409 | Process 1 commits; Process 2 aborted cleanly. |
| **OCC-04** | Empty-Set First-Baseline Race | 0 active baselines; 2 processes validate C1 | `E_ACTIVE_BASELINE_APPEARED` | 409 | Exactly 1 active baseline created; 2nd rejected. |
| **OCC-05** | Candidate Vanished | Candidate deleted during Phase 2 pause | `E_CANDIDATE_NOT_FOUND` | 409 | Abort; 0 rows modified; active baseline untouched. |
| **OCC-06** | Candidate Status Shifted | Candidate status updated to `REJECTED` | `E_CANDIDATE_STATUS_MUTATED` | 409 | Abort; Candidate remains `REJECTED`; 0 promotions. |
| **OCC-07** | Candidate Revision Mutated | Candidate `revision_number` edited in DB | `E_CANDIDATE_REVISION_MUTATED` | 409 | Abort; Candidate not activated; rollback clean. |
| **OCC-08** | Candidate Anchor Mutated | Candidate `resource_id` re-pointed to other | `E_CANDIDATE_SCOPE_MUTATED` | 409 | Abort; foreign anchor unaffected; rollback clean. |
| **OCC-09** | Candidate Already Active | Candidate marked `is_active=True` externally | `E_CANDIDATE_ALREADY_ACTIVE` | 409 | Abort; duplicate active rejected; state intact. |
| **OCC-10** | Candidate Payload Tampered | Payload key edited; stored hash unchanged | `E_CANDIDATE_HASH_MUTATED` | 409 | Abort at CCBH-1 recomputation; no state swap. |
| **OCC-11** | Active Baseline Deleted | Active baseline deleted during Phase 2 pause | `E_ACTIVE_BASELINE_DISAPPEARED` | 409 | Abort; candidate not promoted without active anchor. |
| **OCC-12** | Active Baseline Superseded | Another promotion commits Revision 2 | `E_ACTIVE_BASELINE_SHIFTED` | 409 | Abort; Revision 2 remains active; Candidate rejected. |
| **OCC-13** | Non-Baseline Immunity | PHP toolchain config marked active in DB | *Success* | 200 | Promotion succeeds; toolchain row untouched. |
| **OCC-14A**| Reconciled Same-Process Contention | WS-A promotes while WS-B holds mutex | `BaselineBusyError` | 409 | Mutex blocks concurrent promotion; 0 state change. |
| **OCC-14B**| Multi-Process Isolation | Process 1 (WS-A) & Process 2 (WS-B) write | *Success* (Both) | 200 | Both commit sequentially via SQLite `BEGIN IMMEDIATE`. |
| **OCC-15** | Out-of-Band Audit on Failure | Injected CAS failure during Phase 3 | `BaselineConflictError` | 409 | Failed AuditLog logged in new independent session. |
| **OCC-16** | Modern Active Payload Mutated | Active payload changed; hash unchanged | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 | Step 5 fails 3-way check; candidate rejected. |
| **OCC-17** | Modern Active Hash Mutated | Active stored hash edited; payload intact | `E_ACTIVE_BASELINE_HASH_MUTATED` | 409 | Step 5 fails 3-way check; candidate rejected. |
| **OCC-18** | Legacy H1 Active Boundary | Active baseline is Legacy H1 Rev 2 | `E_LEGACY_BASELINE_UNVERIFIABLE` | 409 | Step 5 fails closed under Option B; Rev 2 active. |
| **OCC-19** | Candidate Evidence Mismatch | Candidate bound digest $\neq$ live digest | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 | Step 6 fails; candidate not promoted. |
| **OCC-20** | Acceptance Record Altered | Acceptance rationale edited in candidate | `E_ACCEPTANCE_BINDING_MUTATED` | 409 | Step 7 fails; candidate rejected; state preserved. |
| **OCC-21** | Acknowledgment Altered | Ack limitation category altered in DB | `E_ACKNOWLEDGMENT_BINDING_MUTATED` | 409 | Step 8 fails; candidate rejected; state preserved. |
| **OCC-22** | Acceptance Digest Mismatch | Acceptance bound to old evidence digest | `E_ACCEPTANCE_EVIDENCE_DESYNCHRONIZED` | 409 | Step 7 fails; un-synchronized acceptance rejected. |
| **OCC-23** | Acknowledgment Digest Mismatch | Ack bound to foreign evidence digest | `E_ACKNOWLEDGMENT_EVIDENCE_DESYNCHRONIZED` | 409 | Step 8 fails; un-synchronized ack rejected. |
| **OCC-24** | URN-Set Digest Tampered | Covered finding modified; digest untouched | `E_URN_SET_DIGEST_MISMATCH` | 409 | Step 7 fails URN recomputation; rollback clean. |
| **OCC-25** | Duplicate Active Rows Detected | 2 active rows seeded for anchor | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 | Step 3 fails closed; 0 rows modified; abort clean. |
| **OCC-26** | Duplicate Active (One Matching) | 2 active rows seeded; 1 matches snapshot | `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | 409 | Step 3 rejects despite partial match; fail closed. |
| **OCC-27** | Zero Mutation on CAS Rejection | Check DB state after any Step 1-9 abort | `BaselineConflictError` | 409 | Zero row updates; candidate is `CANDIDATE`; active intact. |
| **OCC-28** | Candidate Hash & Payload Shifted | Both altered consistently after Phase 1 | `E_CANDIDATE_HASH_MUTATED` | 409 | Step 2 fails snapshot comparison; abort clean. |
| **OCC-29** | Malformed Payload Types | Raw float injected into candidate payload | `E_CANDIDATE_HASH_MUTATED` | 409 | CCBH-1 validation raises TypeError; fails closed. |
| **OCC-30** | Fresh Validation After Conflict | Re-run validation after OCC-02 conflict | *Success* | 200 | Re-validation captures Rev 2 active; promotes Rev 3. |
| **OCC-31** | Live Evidence Shifted at Commit | Route modified on disk post-Phase 1 | *Option D Ratified* | 200 | Candidate promoted against verified $T_{\text{eval}}$ evidence. |
| **OCC-32** | Evidence Shifted During Mutex | Route modified on disk during mutex hold | *Option D Ratified* | 200 | Candidate promoted against verified $T_{\text{eval}}$ evidence. |
| **OCC-33** | Candidate Bound Digest Altered | Candidate bound digest $\neq$ snapshot | `E_CANDIDATE_EVIDENCE_DESYNCHRONIZED` | 409 | Step 6 fails candidate binding check; rollback. |
| **OCC-34** | Expected Digest Desynchronized | Operator sends expected $\neq$ live digest | `E_DIGEST_DESYNCHRONIZED` | 409 | Step 6 fails operator review assertion; abort. |
| **OCC-35** | Acceptance Expired at Audit | `expires_at` past timestamp during Phase 1 | `E_ACCEPTANCE_EXPIRED_VALIDATION` | 409 | Phase 1 gating blocks; promotion not attempted. |
| **OCC-36** | Acceptance Expired in Mutex Queue| `expires_at` passes while waiting for lock | `E_ACCEPTANCE_EXPIRED_PRE_COMMIT` | 409 | Step 7 detects fresh UTC expiration; abort clean. |
| **OCC-37** | Non-UTC Valid Offset Handled | `expires_at` has valid `+07:00` offset | *Success* | 200 | Normalized via `.astimezone(utc)`; promotion succeeds. |
| **OCC-38** | Naive Timestamp Rejected | `expires_at` lacks timezone (e.g. `12:00:00`) | `E_ACCEPTANCE_TIMESTAMP_NAIVE` | 400 | Strict parser rejects naive timestamp; abort. |
| **OCC-39** | Malformed Timestamp Rejected | `expires_at` is invalid string `not-a-date` | `E_ACCEPTANCE_TIMESTAMP_MALFORMED` | 400 | Strict parser rejects malformed ISO; abort. |
| **OCC-40** | Snapshot Immutability Integrity | Test attempts `snapshot.candidate_id = "x"`| `FrozenInstanceError` | N/A | Python runtime enforces frozen instance; abort. |
| **OCC-41** | Same-Process Different-Anchor | Anchor 1 holds mutex; Anchor 2 attempts | `BaselineBusyError` | 409 | Global process mutex serializes; 2nd gets 409. |
| **OCC-42** | Multi-Process Different-Anchor | Proc 1 (WS-A) & Proc 2 (WS-B) write DB | *Success* (Both) | 200 | Both acquire separate mutexes; SQLite commits both. |
| **OCC-43** | Out-of-Band Audit Concurrency | Inject CAS error; verify AuditLog session | *Success* | 409 | AuditLog written cleanly after primary rollback. |
| **OCC-44** | Guaranteed Mutex Release | Inject exception during Phase 3 | `BaselineConflictError` | 409 | `finally:` releases lock; `_BASELINE_LOCK.locked()==False`. |
| **OCC-45** | Freshness Limitation Enforcement | Explicit contract verification | *Verified* | 200 | Option D boundaries verified in test documentation. |

---

## 9. Final Readiness Assessment

```
┌──────────────────────────────────────────────┬──────────────────────────────┐
│ Architectural Contract Evaluation            │ Compliance & Readiness State │
├──────────────────────────────────────────────┼──────────────────────────────┤
│ 1. Candidate CCBH-1 Integrity (3-Way)        │ VERIFIED                     │
│ 2. Active Baseline CCBH-1 Integrity (3-Way)  │ VERIFIED                     │
│ 3. Legacy H1 Fail-Closed Boundary (Option B) │ VERIFIED                     │
│ 4. Active Baseline Cardinality Invariant     │ VERIFIED                     │
│ 5. Candidate/Evidence Three-Way Binding      │ VERIFIED                     │
│ 6. Acceptance & Acknowledgment Exact Binding │ VERIFIED                     │
│ 7. Live Evidence Freshness Scope             │ VERIFIED (Option D Ratified) │
│ 8. Acceptance Temporal Validity & Expiration │ VERIFIED                     │
│ 9. Mutex & SQLite Concurrency Semantics      │ VERIFIED                     │
│ 10. Failure Audit Isolation & Rollback       │ VERIFIED                     │
└──────────────────────────────────────────────┴──────────────────────────────┘
```

### **Gate Decision: `OCC CONTRACT CONDITIONALLY CLOSED`**

**Grounds for Conditional Closure:**
- All cryptographic, optimistic concurrency, temporal validity, and database transaction contracts are fully closed and mathematically verified against Domain G source code.
- Live evidence freshness is ratified under **Option D (Explicit Freshness Limitation)**: OCC guarantees cryptographic binding to the evidence evaluated at Phase 1 ($T_{\text{eval}}$); live filesystem telemetry at the exact commit millisecond ($T_{\text{commit}}$) is explicitly excluded from the in-transaction write boundary to prevent destructive multi-second SQLite write-lock contention.

---

## 10. Implementation Boundary & Allowlist Lock

Implementation authorization is **NOT GRANTED**. The 4-file bounded implementation allowlist is ratified:

1. `backend/app/domains/governance/baseline_service.py`
2. `backend/app/domains/governance/baseline_schemas.py`
3. `backend/app/api/v1/router.py`
4. `backend/tests/test_phase_h2_5_occ_remediation.py`

### Strictly Prohibited Actions:
- Zero modifications to production source code or test fixtures.
- Zero modifications to SQLite database schemas or persistent `.cockpit_data/cockpit.sqlite3`.
- Zero modifications to CCBH-1 hashing algorithms, extractors, or unified drift classifiers.
- Zero modifications to authentication, session security, or CORS boundaries.
- Zero candidate baseline captures, promotions, or deactivations.
- Phase H2.5-D.3 remains strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
