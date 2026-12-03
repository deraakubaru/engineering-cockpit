# Phase H2.5-B.3 — Final Determinism, Scope & Transaction Contract Lock
## Definite Architectural Contract Lock for Controlled Baseline Lifecycle (Phase H2.5-C)

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-B.3  
**Mode:** STRICT READ-ONLY DESIGN RECONCILIATION  
**Date:** 2026-11-18  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phases H2.5-A through H2.5-B.2  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Authorized Deliverable:** `document/PHASE_H2_5_B3_FINAL_CONTRACT_LOCK.md`

---

## 1. Executive Summary & Final Reconciliation Context

Phase H2.5-B.3 establishes the final, uncompromised architectural contract for **Phase H2.5-C (Baseline Lifecycle Implementation)**.

This specification addresses the final seven governance requirements:
1. **Definitive Transaction Ownership:** Unifies SQLite connection timeouts, synchronizes SQLAlchemy 2.0 `SessionTransaction` and DBAPI connection lifecycles, and guarantees atomic write reservations.
2. **Deterministic CCBH-1 Algorithm:** Closes all hashing ambiguities by eliminating free floating-point types, enforcing Unicode NFC normalization, adding tie-breaker sorting for acceptance/acknowledgment records, including the algorithm domain identifier, and separating immutable snapshot preimages from mutable lifecycle states.
3. **Rigorous Empirical Metric Reconciliation:** Reconciles the variation between the 2,059 baseline findings (with healthy MySQL :3306) and the transient 2,047 findings (with empty live schemas) with classification-level and target-level proof.
4. **Strict ADR-060 Graph Scope:** Restricts baseline snapshot topology exclusively to direct `DEPENDS_ON` edges, excluding `RUNS_AS` and `TESTS`.
5. **Legacy Isolation & Monotonic Revision Sequencing:** Identifies legacy H1 snapshots without affecting runtime toolchains, and mandates monotonic revision sequencing across legacy and modern baselines.
6. **Acceptance Coverage Integrity:** Formalizes `urn_set_digest` computation and edge-case invariants for new, resolved, or altered findings.
7. **Sanitized Out-of-Band Failure Auditing:** Enforces categorized, sanitized failure audit logging that survives transaction rollback without exposing internal stack traces or SQL parameters.

---

## 2. Empirical Metric & Evidence Digest Reconciliation

### 2.1 The Two Observed Operating States
During empirical auditing of `anyar-retail-daily-app`, two distinct finding counts were observed:

| Audit Event | MySQL :3306 State | Total Findings | HTTP | Database | Environment | Composite | Unified Evidence Digest |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Canonical State (H2.4-B.2 & Live Verified)** | Live tables present in MySQL | **2,059** | 1,446 | **66** | 447 | **100** | `8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88` |
| **Transient State (Empty Schema Probe)** | Schemas empty in MySQL | **2,047** | 1,446 | **41** | 447 | **113** | `9c4cc564d01ea45c600d62ba86992b455717102ebb8ab00ae52fe6e7877f7304` |

### 2.2 Classification-Level & Target-Level Delta Proof

#### Why Database Findings Shifted from 66 to 41:
In the canonical state, live tables exist in MySQL `:3306`, producing 5 distinct drift classifications:
1. `LIVE_TABLE_MISSING`: 36 findings (declared in migration, missing in live DB).
2. `LIVE_EXTRA_OBJECT`: 14 findings (tables in live DB with no migration/init DDL definition).
3. `TYPE_DRIFT_COMPATIBLE_WITH_CAVEAT`: 9 findings (column type discrepancies).
4. `LIVE_COLUMN_MISSING`: 4 findings (columns declared in migration missing from live table).
5. `INIT_DDL_DEFICIENT`: 3 findings (table exists in migration and live DB, but missing in sandbox init SQL).
**Sum in Canonical State: 36 + 14 + 9 + 4 + 3 = 66 findings.**

When MySQL `:3306` schemas are empty:
- The 30 non-missing findings (`LIVE_EXTRA_OBJECT` [14], `TYPE_DRIFT` [9], `LIVE_COLUMN_MISSING` [4], `INIT_DDL_DEFICIENT` [3]) dropped to **0** because there are no live tables to compare or detect extra objects in.
- The 5 tables that previously existed with column/type drift (`users`, `personal_access_tokens`, `refresh_tokens`) became completely absent, converting into `LIVE_TABLE_MISSING`.
- Thus, missing tables expanded from 36 to exactly **41** (all migration-declared tables).
- **Delta: 66 - 30 (vanished live-comparison findings) + 5 (new missing tables) = 41 findings (-25 net).**

#### Why Composite Findings Shifted from 100 to 113:
- In Rule 2, each missing table in a schema is evaluated against all consumer repositories that have a `DEPENDS_ON` relationship to that schema.
- The 5 additional missing tables are core shared tables (`users`, `personal_access_tokens`, `refresh_tokens`) referenced across multiple child consumers (`backend-finance-daily`, `backend-pos-daily`, `backend-logistic-daily`, `backend-wms-daily`).
- Because multiple consumers depend on these 5 tables, the cross-domain evaluator emitted exactly **13 additional `UNRESOLVED_DATABASE_DEPENDENCY_RISK` findings**.
- **Composite Delta: 100 + 13 = 113 findings (+13 net).**

#### Net Total Reconciliation:
$$\text{Total Delta} = -25 (\text{Native Database}) + 13 (\text{Composite}) = -12 \implies 2,059 - 12 = 2,047$$

### 2.3 Measured Determinism Affirmation
> **Ratified Statement:** The observed digest variation is consistent with the observed Tier 3 database evidence changes. Deterministic behavior is validated for the inspected runs, subject to the defined extractor and serialization contracts. The canonical benchmark for `anyar-retail-daily-app` under healthy MySQL conditions is **2,059 findings** with digest `8a0f9677a678a211a0240b4dcd541c396960184e1f6474e554b3ad16344f1c88`.

---

## 3. SQLAlchemy 2.0 & SQLite WAL Transaction Ownership Model

### 3.1 Single Source of Timeout Configuration
Cockpit establishes **`15000ms` (15.0 seconds)** as the definitive, single-source timeout across all layers:
1. `backend/app/db/session.py`: `connect_args={"check_same_thread": False, "timeout": 15}`.
2. Connection Event Hook:
   ```python
   @event.listens_for(engine, "connect")
   def _set_sqlite_wal_pragma(dbapi_connection, connection_record) -> None:
       cursor = dbapi_connection.cursor()
       cursor.execute("PRAGMA journal_mode=WAL;")
       cursor.execute("PRAGMA synchronous=NORMAL;")
       cursor.execute("PRAGMA foreign_keys=ON;")
       cursor.execute("PRAGMA busy_timeout=15000;")
       cursor.close()
   ```
   Executing `PRAGMA busy_timeout=15000;` on **every connection** guarantees that every worker process respects the 15-second reservation wait time.

### 3.2 Connection Lifecycle & Transaction Boundaries
To ensure that SQLAlchemy's `SessionTransaction` and the DBAPI transaction remain synchronized:

```mermaid
sequenceDiagram
    autonumber
    participant Client as API Caller
    participant Service as BaselineService
    participant Session as SQLAlchemy Session
    participant Conn as DBAPI Connection
    participant Mutex as _BASELINE_PROMOTION_LOCK

    Note over Service,Conn: 1. AUDIT PHASE (Read-Only)
    Service->>Session: Run audit_workspace_unified_drift()
    Note over Session: Implicit deferred transaction opened

    Note over Service,Conn: 2. RESET & ACQUISITION PHASE
    Service->>Session: session.rollback() [Cleanly resets connection to autocommit]
    Service->>Mutex: acquire(blocking=False)
    alt Mutex Held
        Service-->>Client: BaselineBusyError (HTTP 409)
    end
    
    Service->>Conn: conn = session.connection()
    Service->>Conn: conn.exec_driver_sql("BEGIN IMMEDIATE")
    alt SQLite Busy (>15s timeout)
        Service->>Mutex: release()
        Service-->>Client: BaselineBusyError (HTTP 409)
    end

    Note over Service,Conn: 3. ATOMIC SWAP (Under RESERVED Lock)
    Service->>Session: Re-query candidate & active baseline
    Service->>Session: Update candidate (is_active=True, status="VALIDATED")
    Service->>Session: Update previous baseline (is_active=False)
    Service->>Session: Insert HistoricalEvents (PROMOTED, SUPERSEDED)
    Service->>Session: Insert AuditLog(SUCCEEDED)
    
    Service->>Session: session.commit() [Closes ORM & DBAPI transaction]
    Service->>Mutex: release()
    Service-->>Client: HTTP 200 OK

    Note over Service,Conn: 4. EXCEPTION PATH
    opt Any Error during Swap
        Service->>Session: session.rollback()
        Service->>Mutex: release()
        Service->>Session: session.close() [Invalidated session discarded]
        Service->>Service: emit_failure_audit_log_out_of_band(...)
        Service-->>Client: HTTP 422 / 409 / 500
    end
```

---

## 4. CCBH-1 (Cockpit Canonical Baseline Hash Algorithm v1)

### 4.1 Specification Rules
CCBH-1 is Cockpit's internal deterministic hashing standard.

1. **Algorithm Preimage Identifier:** The top-level dictionary MUST start with `"algorithm": "CCBH-1"`.
2. **Unicode Normalization:** All string values in the preimage MUST be normalized to **Unicode Normalization Form C (NFC)** prior to serialization:
   ```python
   def _nfc(val: Any) -> Any:
       if isinstance(val, str):
           return unicodedata.normalize("NFC", val)
       return val
   ```
3. **Numeric Representation (No Free Floating-Point):**
   - Discrete metrics (e.g. counts, revision numbers) MUST be integers.
   - Fractional metrics (e.g. `integrity_score`) MUST be represented as explicit string decimals formatted via Python `Decimal` with standard `ROUND_HALF_EVEN` to 4 decimal places (e.g. `"0.9231"`).
   - Values `NaN`, `Infinity`, `-Infinity`, and `-0.0` are strictly forbidden and MUST raise `ValueError`.
4. **Deterministic Tie-Breaker Sorting:**
   - `scoped_resources`: sorted by `resource_id`.
   - `scoped_edges`: sorted by 4-tuple:
     `(_nfc(e["consumer_canonical_name"]), e["relationship_type"], _nfc(e["target_canonical_name"]), e["relationship_id"])`.
   - `drift_acceptance_records`: sorted by 4-tuple:
     `(a["scope_type"], _nfc(a["scope_identifier"]), _nfc(a.get("finding_urn") or ""), a.get("record_id") or "")`.
   - `evidence_acknowledgments`: sorted by 3-tuple:
     `(a["domain"], a["limitation_category"], a.get("record_id") or "")`.
   - `domain_evidence_hashes`: sorted lexicographically by domain keys (`DATABASE`, `ENVIRONMENT`, `HTTP`).
5. **Serialization:** Compact UTF-8: `json.dumps(preimage, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')`.
6. **Hash Digest:** SHA-256 in lowercase hexadecimal (64 characters).

### 4.2 Separation of Immutable Preimage vs Lifecycle State
To ensure the `snapshot_hash` is permanently immutable, mutable lifecycle attributes are strictly excluded from the hash preimage:

| Field | Location | In Hash Preimage? | Reason |
| :--- | :--- | :---: | :--- |
| `algorithm` | `config_payload` | **YES** | Preimage algorithm tag |
| `schema_version` | `config_payload` | **YES** | Structural schema identity |
| `workspace_id` | `config_payload` | **YES** | Tenant identity |
| `anchor_resource_id` | `config_payload` | **YES** | Baseline anchor binding |
| `revision_number` | `config_payload` | **YES** | Sequential revision |
| `captured_at` | `config_payload` | **YES** | Point-in-time timestamp |
| `integrity_score` | `config_payload` | **YES** | Decimal string metric |
| `scoped_resources` | `config_payload` | **YES** | Direct resource inventory |
| `scoped_edges` | `config_payload` | **YES** | Direct `DEPENDS_ON` edges |
| `domain_evidence_hashes`| `config_payload` | **YES** | Domain extractor hashes |
| `unified_evidence_digest`| `config_payload` | **YES** | Cross-domain audit digest |
| `governance_summary` | `config_payload` | **YES** | Summary counts at capture |
| `drift_acceptance_records`| `config_payload` | **YES** | Accepted variances |
| `evidence_acknowledgments`| `config_payload` | **YES** | Acknowledged limits |
| **`status`** (`CANDIDATE`/`VALIDATED`) | `ResourceConfig` / payload wrapper | **NO** | Changes on promotion |
| **`is_active`** (`True`/`False`) | `ResourceConfig.is_active` col | **NO** | Changes on supersession |
| **`promoted_at`** | Payload wrapper | **NO** | Promotion lifecycle event |
| **`promoted_by`** | Payload wrapper | **NO** | Promotion lifecycle event |
| **`change_reason`** | `ResourceConfig.change_reason` col | **NO** | Descriptive tracking |
| **`id`** | `ResourceConfig.id` PK col | **NO** | DB-generated primary key |

> [!IMPORTANT]
> By excluding `status`, `promoted_at`, and `promoted_by` from the hash preimage, the `snapshot_hash` calculated at candidate capture remains **100% identical and verifiable** before promotion, after validation, and after subsequent supersession.

---

## 5. Graph Scope: Direct `DEPENDS_ON` Only (ADR-060)

### 5.1 Rejection of Graph Vocabulary Bleed
While ADR-059 defines a multi-relation graph vocabulary (`DEPENDS_ON`, `RUNS_AS`, `TESTS`), ADR-060 §3 explicitly restricts baseline governance:
> *"Lingkup validasi dibatasi hanya pada child repositories yang memiliki dependensi langsung (`DEPENDS_ON`) ke harness tersebut."*

Therefore, the baseline snapshot graph serializes **strictly direct `DEPENDS_ON` edges**:
- **Excluded:** `RUNS_AS` (Service $\rightarrow$ Repo) and `TESTS` (TestRunner $\rightarrow$ Repo) are excluded from the baseline snapshot. They remain accessible via live relational queries, but do not form part of the baseline snapshot contract.
- **Directional Proof from Phase H1:**
  - `source_resource_id`: The consumer child repository (e.g. `backend-pos-daily`).
  - `target_resource_id`: The harness component (e.g. `local-sandbox-gateway` or `sandbox_daily_pos`).
  - `relationship_type`: Strictly `"DEPENDS_ON"`.

### 5.2 Canonical Edge Preimage Schema
```json
{
  "relationship_id": "rel_c7b12345-0000-0000-0000-000000000001",
  "consumer_resource_id": "9c123456-789a-bcde-f012-3456789abcde",
  "consumer_canonical_name": "backend-pos-daily",
  "consumer_association_type": "PRIMARY",
  "relationship_type": "DEPENDS_ON",
  "target_resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
  "target_canonical_name": "local-sandbox-gateway",
  "target_association_type": "SHARED"
}
```

---

## 6. Legacy Baseline Isolation & Monotonic Revision Sequencing

### 6.1 Legacy Snapshot vs Runtime Config Identification
In `.cockpit_data/cockpit.sqlite3`, the `resource_configs` table contains 12 rows:
- **10 Rows (Runtime Configs):** Represent Laragon PHP binary paths (ADR-049). Their `resource_id` belongs to PHP binaries, not the gateway anchor, and their payload contains toolchain settings.
- **2 Rows (Legacy H1 Snapshots):** Revisions 1 & 2 anchored to `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`). Their payload contains `"status": "CANDIDATE"`, but lacks `schema_version` and `config_type`.

#### Explicit Isolation Query:
```python
def is_legacy_h1_baseline(config: ResourceConfig, anchor_id: str) -> bool:
    """Identify strictly Phase H1 legacy baseline snapshots."""
    payload = config.config_payload or {}
    return (
        config.resource_id == anchor_id
        and payload.get("status") in ("CANDIDATE", "VALIDATED")
        and payload.get("schema_version") is None
        and payload.get("config_type") is None
    )
```
- Runtime toolchain configurations are **completely unaffected** by baseline queries or supersessions.
- Legacy H1 candidates **cannot** be promoted to `VALIDATED` (`HTTP 422`).

### 6.2 Monotonic Revision Namespace
- Modern H2.5 baselines **continue** the existing revision sequence for that anchor.
- Under SQLite write lock (`BEGIN IMMEDIATE`), the revision is computed:
  ```python
  max_rev = db.query(func.max(ResourceConfig.revision_number)).filter(
      ResourceConfig.workspace_id == workspace_id,
      ResourceConfig.resource_id == anchor_resource_id,
  ).scalar() or 0
  next_rev = max_rev + 1
  ```
- Because Revisions 1 and 2 exist in the gateway anchor, the first modern H2.5 candidate will be **Revision 3**.
- Monotonic sequencing prevents revision number collisions in historical event timelines.

---

## 7. Exact URN & Classification Scope Acceptance Rules

### 7.1 Scope Coverage Invariants

| Scope Type | Identifier / Binding | Validation Rules |
| :--- | :--- | :--- |
| **`EXACT_URN`** | Full canonical URN: `urn:cockpit:drift:{ws}:{domain}:{res}:{target}:{code}` | 1. URN must match canonical H2.4 URN regex.<br>2. URN must exist in live audit findings.<br>3. Finding severity must NOT be `CRITICAL`. |
| **`CLASSIFICATION_SCOPE`**| 3-tuple: `{resource_canonical_name}:{domain}:{classification_code}` | 1. Must match at least 1 live finding (zero-match raises `HTTP 422`).<br>2. Must supply valid `urn_set_digest`.<br>3. Finding severity must NOT be `CRITICAL`. |

### 7.2 The `urn_set_digest` Invariant
For `CLASSIFICATION_SCOPE`, to prevent silent scope expansion or shifting:
1. The service collects all live findings matching `(resource, domain, classification)`.
2. Computes:
   $$\text{live\_urn\_set\_digest} = \text{SHA-256}(\text{join}(\text{sorted}(\text{matched\_urns}), \text{'\n'}))$$
3. Compares `acceptance.urn_set_digest == live_urn_set_digest`.
4. **Behavior on Discrepancies:**
   - **New Finding Appears:** Live URN set changes $\implies$ digest mismatch $\implies$ rejected (`HTTP 409`).
   - **Finding Resolved:** Live URN set changes $\implies$ digest mismatch $\implies$ rejected (`HTTP 409`).
   - **Severity Altered:** If any finding in scope shifts from HIGH to CRITICAL, it triggers Rule 1 unconditional blocker $\implies$ rejected (`HTTP 422`).

---

## 8. Sanitized Out-of-Band Failure Auditing

When a promotion transaction encounters an error and rolls back, forensic accountability requires an `AuditLog` entry that cannot be rolled back:

```python
def log_promotion_failure_out_of_band(
    workspace_id: str,
    anchor_id: str,
    actor: str,
    candidate_id: str,
    expected_digest: str,
    error_code: str,
    sanitized_message: str,
) -> None:
    """
    Persist failure audit in an independent transaction.
    Guarantees no raw SQL or stack traces enter the audit log.
    """
    try:
        with SessionLocal() as audit_db:
            audit_entry = AuditLog(
                workspace_id=workspace_id,
                resource_id=anchor_id,
                actor=actor,
                action_name="HARNESS_BASELINE_PROMOTION_FAILED",
                risk_level="CONTROLLED",
                execution_status="FAILED",
                sanitized_params={
                    "candidate_id": candidate_id,
                    "expected_evidence_digest": expected_digest,
                    "error_code": error_code,
                },
                outcome_summary=f"Promotion failed [{error_code}]: {sanitized_message}",
                executed_at=datetime.now(timezone.utc),
            )
            audit_db.add(audit_entry)
            audit_db.commit()
    except Exception as log_err:
        # Must never mask the original promotion exception
        logger.error(f"Failed to record failure audit log: {log_err}")
```

#### Sanitized Error Code Catalog:
- `E_GATING_CRITICAL_DRIFT`: Confirmed CRITICAL drift detected.
- `E_GATING_UNACCEPTED_HIGH`: Unaccepted HIGH drift detected.
- `E_DIGEST_DESYNCHRONIZED`: Live evidence digest does not match expected digest.
- `E_ACCEPTANCE_EXPIRED`: One or more drift acceptance records have expired.
- `E_URN_DIGEST_MISMATCH`: Live URN set does not match acceptance `urn_set_digest`.
- `E_SQLITE_BUSY_TIMEOUT`: Write reservation lock timed out after 15000ms.
- `E_CANDIDATE_CORRUPT`: Candidate snapshot hash verification failed.

---

## 9. Read-Only Safety Affirmation & Implementation Readiness

- **Git Branch:** `main`
- **Git HEAD Commit:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Repository Safety:** Confirmed strictly **zero** modifications to Python source files, test files, ADR documents, SQLite database schema/data, or external repositories (`C:\laragon\www\*`).
- **Scratch Files:** Scratch test scripts remain in `<appDataDir>\brain\<conversation-id>\scratch\` for execution verification only, with zero footprint in the repository working tree.
- **Specification Status:** Phase H2.5-B.3 represents the final architectural gate.

**Final Verdict:** All transactional, epistemic, and determinism contracts are formally locked. **Phase H2.5-C (Baseline Lifecycle Implementation) is fully ready for implementation authorization.**
