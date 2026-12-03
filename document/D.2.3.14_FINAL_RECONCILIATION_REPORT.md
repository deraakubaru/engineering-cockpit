# Phase H2.5-D.2.3.14 — Final Reconciliation Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.14  
**Mode:** STRICT READ-ONLY FINAL IMPLEMENTATION SPECIFICATION RECONCILIATION  
**Predecessors:** H2.5-D.2 through H2.5-D.2.3.13  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Implementation Authorization:** STRICTLY NOT GRANTED  
**Legacy Migration Authorization:** STRICTLY NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Executive Decision

This phase successfully reconciles and seals the final two remaining security specifications of the Domain G governance harness:
1. **Generic Configuration Write Isolation:** Eliminates the dual vulnerability where generic configuration APIs could forge reserved baseline discriminators or displace active governance baselines without authorization or audit trails.
2. **Trusted Audit Provenance & Monotonic Challenge Lifecycle:** Establishes cross-verification between active configurations and atomic promotion audit records, protects the target-bound legacy decommission ceremony with monotonic clock authority and deadlock-free lock hierarchy, and cleanly separates implementation into two decoupled, zero-schema-change work packages.

**Final Workstream Status:**
- **Work Package 1 (OCC Remediation):** Specification Locked & Ready for Implementation Authorization.
- **Work Package 2 (Trusted Provenance & Legacy Decommission):** Specification Locked & Ready for Implementation Authorization.
- **Implementation Authorization:** Strictly **NOT GRANTED**.
- **Legacy Migration Authorization:** Strictly **NOT GRANTED**.
- **Phase H2.5-D.3 (Real Candidate Capture):** Strictly on **HOLD**.

---

## 2. Git & Read-Only Preservation Evidence

Direct inspection immediately prior to compilation confirms complete environmental preservation:
- **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (`SOURCE_VERIFIED`).
- **Tracked Modified Files:** Exactly the 11 pre-existing modified files from predecessor phases remain untouched (`SOURCE_VERIFIED`):
  1. `backend/app/api/v1/router.py`
  2. `backend/app/cli.py`
  3. `backend/app/core/config.py`
  4. `backend/app/core/security.py`
  5. `backend/app/domains/discovery/scanner.py`
  6. `backend/app/main.py`
  7. `document/ADR_Reconciliation`
  8. `frontend/src/App.tsx`
  9. `frontend/src/components/NavigationDomainPanels.tsx`
  10. `frontend/src/components/__tests__/WorkflowIntegrationC3.test.tsx`
  11. `frontend/src/lib/api.ts`
- **Untracked Artifacts:** All predecessor reports, test files, and frontend modal components remain completely undisturbed (`SOURCE_VERIFIED`).
- **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never opened, connected to, queried, or modified (0 queries, 0 transactions executed) (`SOURCE_VERIFIED`).
- **Read-Only Inspection Guarantee:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified during Phase H2.5-D.2.3.14 (`SOURCE_VERIFIED`).

---

## 3. Generic Configuration Writer/Caller Matrix

Exhaustive AST search across `backend/app` reveals all paths creating, modifying, or deactivating `ResourceConfig` records:

| Caller / Entry Point | Source Location | Execution Path | Authentication Gate | Authorization / Role Required | Mutates `is_active` on Existing? | Can Create `"HARNESS_BASELINE"`? | Can Displace Active Baseline? | Classification |
|---|---|---|---|---|---|---|---|---|
| `POST /resources/{id}/configs` | `router.py:2374` | Calls `manager.create_config_revision` | **NONE** (No `get_current_user`) | **NONE** (`ActionRiskLevel.CONTROLLED`) | **YES** (`manager.py:607` sets all `is_active=False`) | **YES** (Caller supplies arbitrary dict) | **YES** (Silently deactivates active baseline) | `SOURCE_VERIFIED` |
| `POST /resources/{id}/configs/{rev}/rollback` | `router.py:2414` | Calls `manager.rollback_config_revision` | **NONE** (No `get_current_user`) | **CONFIRMED** (`confirmed=True` flag) | **YES** (`manager.py:607` sets all `is_active=False`) | **YES** (Copies old revision payload) | **YES** (Silently deactivates active baseline) | `SOURCE_VERIFIED` |
| `scanner.py:scan_workspace_roots` | `scanner.py:684` | Direct ORM insert on PHP repo discovery | Internal Service | Internal background scanner | **NO** (`ResourceConfig.first()` check) | **NO** (Omits `config_type`) | **NO** (Targets repository resource, not anchor) | `SOURCE_VERIFIED` |
| `baseline_service:create_candidate_baseline` | `baseline_service:410` | `POST .../baseline/candidate` | `LocalAuthMiddleware` | `baseline:candidate:create` | **NO** (Creates `is_active=False` candidate) | **YES** (Enforced canonical baseline) | **NO** (Does not touch active rows) | `SOURCE_VERIFIED` |
| `baseline_service:promote_candidate_baseline` | `baseline_service:664` | `POST .../baseline/promote` | `LocalAuthMiddleware` | `baseline:promote` | **YES** (Atomic supersession under lock) | **YES** (Promotes candidate to active) | Controlled (Atomic OCC swap with audit) | `SOURCE_VERIFIED` |
| `baseline_service:deactivate_active_baseline` | `baseline_service:869` | `POST .../baseline/deactivate` | `LocalAuthMiddleware` | `baseline:deactivate` | **YES** (Sets active baseline `is_active=False`) | **NO** | Controlled (Formal deactivation with audit) | `SOURCE_VERIFIED` |
| `harness_mapper:create_harness_mapping_snapshot` | `harness_mapper:473` | `POST .../harness/snapshot` (H1) | `LocalAuthMiddleware` | `baseline:candidate:create` | **YES** (H1 legacy active swap) | **NO** (Historical payload lacks `config_type`)| Controlled (Historical H1 capture) | `SOURCE_VERIFIED` |

---

## 4. Generic Write Isolation Contract

To close the generic configuration security vulnerabilities, two independent isolation rules are codified:

### 4.1 Property 1 — Reserved-Type Isolation
Generic configuration creation must never persist domain-reserved governance configuration types.
- **Canonical Reserved Types Registry:**
  $$\mathbf{RESERVED\_GOVERNANCE\_CONFIG\_TYPES = \{"HARNESS\_BASELINE"\}}$$
- **Evaluation Rules:**
  1. If `payload.get("config_type") == "HARNESS_BASELINE"`: **STRICTLY REJECTED**.
  2. If `config_type` is a string matching `"HARNESS_BASELINE"` case-insensitively or with whitespace (e.g. `" harness_baseline "`, `"HARNESS_BASELINE"`): **STRICTLY REJECTED**.
  3. Non-string or malformed discriminators (`123`, `True`, `[]`, `{}`): **STRICTLY REJECTED**.
- **Enforcement Layers (Defense-in-Depth):**
  - **Router Boundary (`router.py:2374`):** Raises `HTTPException(status_code=403, detail="Forbidden: direct creation of reserved governance configuration type 'HARNESS_BASELINE' via generic configuration API is prohibited.")`.
  - **Service Boundary (`manager.py:586`):** Raises `ValueError("Direct creation of reserved governance configuration type 'HARNESS_BASELINE' is prohibited.")` to protect against direct internal caller bypass.

### 4.2 Property 2 — Active-Baseline Displacement Isolation
Generic configuration creation must never deactivate, overwrite, or displace an active governance baseline on an anchor resource.
- **Pre-Mutation Inspection Rule:**  
  Inside `manager.py:create_config_revision` (and `rollback_config_revision`), before mutating existing configurations on `resource_id`:
  ```python
  active_configs = (
      db.query(ResourceConfig)
      .filter(
          ResourceConfig.resource_id == resource_id,
          ResourceConfig.is_active == True,
      )
      .all()
  )
  for cfg in active_configs:
      payload = cfg.config_payload or {}
      # Check if row is an explicit baseline or legacy H1 candidate
      if payload.get("config_type") == "HARNESS_BASELINE" or is_legacy_h1_baseline(cfg):
          raise BaselineConflictError(
              message=(
                  f"Resource '{resource_id}' hosts an active harness governance baseline "
                  f"(Revision #{cfg.revision_number}). Generic configuration writes cannot "
                  "displace or deactivate active baselines. Use baseline governance lifecycle endpoints."
              ),
              error_code="E_RESOURCE_HAS_ACTIVE_BASELINE"
          )
  ```
- **HTTP Mapping:** `router.py` maps `BaselineConflictError("E_RESOURCE_HAS_ACTIVE_BASELINE")` to **HTTP 409 Conflict**.
- **Non-Baseline Resource Preservation:** For repository resources, databases, or runtime toolchains that have no active baseline, generic configuration writes and rollbacks proceed normally. This preserves ordinary runtime operations without interference.

---

## 5. Trusted Provenance Verification Contract

### 5.1 Formal Provenance Evidence Model
A configuration row claiming `"config_type": "HARNESS_BASELINE"` is genuine if and only if it is cryptographically and operationally bound to an authorized, successful promotion transaction:

$$\mathbf{Proven\ Baseline} \iff \text{P1} \land \text{P2} \land \text{P3} \land \text{P4} \land \text{P5} \land \text{P6} \land \text{P7}$$

Where:
- **P1 (Exact Discriminator):** `payload.get("config_type") == "HARNESS_BASELINE"`.
- **P2 (Schema Validity):** `payload.get("schema_version") == 1` and conforms to ADR-060 preimage structure.
- **P3 (CCBH-1 Content Integrity):** `payload["snapshot_hash"] == compute_ccbh1_snapshot_hash(payload)`.
- **P4 (Evidence Digest Consistency):** `payload["evidence_digest"] == compute_urn_set_digest(covered_findings)`.
- **P5 (Atomic Promotion Audit Binding):** An `AuditLog` row exists in the same database where:
  - `action_name == "HARNESS_BASELINE_PROMOTED"`
  - `execution_status == "SUCCEEDED"`
  - `workspace_id == config.workspace_id`
  - `resource_id == config.resource_id`
  - `sanitized_params["candidate_id"] == config.id`
  - `sanitized_params["revision_number"] == config.revision_number`
  - `sanitized_params["snapshot_hash"] == payload.get("snapshot_hash")`
- **P6 (Authorized Actor Provenance):** The `actor` in the audit log was authenticated and possessed `PERMISSION_BASELINE_PROMOTE` at the time of commit.
- **P7 (Live Evidence Validation Binding):** The candidate was evaluated against live evidence within `MAX_EVIDENCE_VALIDATION_AGE_SECONDS = 3600`.

### 5.2 Failure & Contradiction Handling
- **Missing Audit Record:** If an active row has `"HARNESS_BASELINE"` and a valid CCBH-1 hash, but no matching promotion audit record exists, the row is classified as `BASELINE_PROVENANCE_UNVERIFIED`.
- **Contradictory / Duplicate Records:** If multiple conflicting promotion audit records exist for the same revision number or candidate ID, promotion CAS aborts immediately.
- **Historical H1 Records:** Historical Phase H1 records (Revisions 1 & 2) possess audit logs of type `HARNESS_MAPPING_SNAPSHOT`, not `HARNESS_BASELINE_PROMOTED`. They never satisfy P5 and remain classified as `AMBIGUOUS_LEGACY_CANDIDATE`.
- **Error Code & HTTP Mapping:** Any active configuration failing P5 triggers fail-closed abort with `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED` (HTTP 409).

---

## 6. Challenge State Machine & Runtime Contract

### 6.1 State Machine Lifecycle
```
                      [ Initial State: No Challenge ]
                                     │
                                     │ POST .../legacy/challenge
                                     ▼
                        [ Challenge ISSUED ]
                          - Nonce generated via CSPRNG (128-bit)
                          - Monotonic timer started (TTL = 300s)
                          - Target digest computed & bound
                          - Actor bound to principal
                                     │
                 ┌───────────────────┴───────────────────┐
                 │ now_monotonic >= expires_monotonic     │ POST .../legacy/decommission
                 ▼                                       ▼
        [ Challenge EXPIRED ]                  [ Nonce CONSUMED ]
        (Purged from memory;                  (Locked under _CHALLENGE_LOCK;
         fails with HTTP 409)                  popped from cache; enters CAS)
                                                         │
                                        ┌────────────────┴────────────────┐
                                        │ Write / CAS / Audit Failure     │ SQLite commit SUCCEEDED
                                        ▼                                 ▼
                               [ Transaction ROLLED BACK ]     [ Legacy DECOMMISSIONED ]
                               - Target stays is_active=True   - Target is_active=False
                               - Nonce is burned (safe)        - AuditLog persisted
                               - Retry requires fresh challenge- HTTP 200 OK
```

### 6.2 Monotonic Clock Authority
- **Primary Expiry Authority:** `time.monotonic()` (`SOURCE_VERIFIED`).
  - At issuance: `expires_monotonic = time.monotonic() + 300.0`.
  - At confirmation: If `time.monotonic() >= challenge.expires_monotonic`, the challenge is expired.
  - **Invariance:** Immune to NTP adjustments, system clock changes, leap seconds, and timezone alterations.
- **UTC Timestamps:** `datetime.now(timezone.utc)` is retained strictly for canonical target digest framing and audit log timestamps.

### 6.3 Strict Deadlock-Free Lock Hierarchy
To serialize concurrent confirmations without deadlocks between threading mutexes and SQLite transaction locks, the execution order is strictly enforced:
1. **Mutex 1 (`_BASELINE_PROMOTION_LOCK`):** Acquired first. Serializes all baseline mutations across threads.
2. **Mutex 2 (`_CHALLENGE_LOCK`):** Acquired second. Validates challenge existence, actor match, expiry, pops nonce from memory, and releases `_CHALLENGE_LOCK` immediately.
3. **Database Write Lock (`atomic_promotion_transaction`):** Executes SQLite `BEGIN IMMEDIATE` on the session connection.
4. **Target CAS & Mutation:** Validates target identity, sets `target.is_active = False`.
5. **Atomic Audit Persistence:** Inserts `HistoricalEvent` and primary `AuditLog`.
6. **Transaction Commit:** `db.commit()` commits both target deactivation and audit log atomically.
7. **Mutex 1 Release:** `_BASELINE_PROMOTION_LOCK.release()` in `finally` block.

**Deadlock Proof:** Because `_CHALLENGE_LOCK` is released before SQLite `BEGIN IMMEDIATE` is requested, no lock inversion between database transaction locks and in-memory challenge locks can ever occur.

---

## 7. Canonical Target Digest Encoding

The canonical Target Identity Digest prevents delimiter collision attacks through **Domain Separation** and **Length-Prefixed Framing**:

$$\mathbf{Target\ Digest} = \text{SHA256}\Big(\text{UTF-8}\big(\text{"COCKPIT\_DECOM\_V1:<len\_ws>:<ws>:<len\_anchor>:<anchor>:<len\_cfg>:<cfg>:<rev>:<hash\_lower>:<nonce>:<issued\_at\_iso>"}\big)\Big)$$

**Byte-Exact Specification:**
- `Domain Prefix`: Literal ASCII `"COCKPIT_DECOM_V1:"`.
- `<len_ws>`: Exact byte length `len(workspace_id.encode('utf-8'))` formatted as ASCII decimal followed by `:`.
- `<ws>`: Normalized lowercase UUID string of `workspace_id` followed by `:`.
- `<len_anchor>`: Exact byte length `len(anchor_resource_id.encode('utf-8'))` followed by `:`.
- `<anchor>`: Normalized lowercase UUID string of `anchor_resource_id` followed by `:`.
- `<len_cfg>`: Exact byte length `len(legacy_config_id.encode('utf-8'))` followed by `:`.
- `<cfg>`: Normalized lowercase UUID string of `legacy_config_id` followed by `:`.
- `<rev>`: Monotonic revision number as ASCII decimal (e.g. `2`) followed by `:`.
- `<hash_lower>`: Exactly 64 lowercase hexadecimal characters of the H1 snapshot hash followed by `:`.
- `<nonce>`: Exactly 32 lowercase hexadecimal characters generated via `secrets.token_hex(16)` followed by `:`.
- `<issued_at_iso>`: Canonical UTC ISO 8601 string (`YYYY-MM-DDTHH:MM:SSZ`), zero microseconds.

---

## 8. Legacy H1 Decommission Contract

The decommission operation is a narrowly scoped lifecycle transition restricted strictly to the targeted historical record:

### 8.1 Permitted Transitions & Invariants
- **Target Selection:** Identified strictly by `(workspace_id, anchor_resource_id, legacy_config_id, revision_number)`.
- **Target Verification:** Under SQLite `BEGIN IMMEDIATE`, re-queries row and asserts:
  - `row.is_active is True`
  - `row.revision_number == expected_revision_number`
  - `row.config_payload.get("snapshot_hash") == expected_snapshot_hash`
  - `is_legacy_h1_baseline(row) is True`
- **Permitted Mutation:** Sets `row.is_active = False`.
- **Primary Audit Event:** Atomically commits `AuditLog(action_name="HARNESS_BASELINE_LEGACY_DECOMMISSIONED")` in the same transaction.
- **Rollback Guarantee:** If audit log persistence fails, transaction rolls back; target remains `is_active = True`.

### 8.2 Strict Negative Constraints
- The historical record’s `config_payload` and `snapshot_hash` are **NEVER modified, rewritten, or relabeled**.
- The historical hash is permanently preserved as historical evidence; it is **NEVER converted into a CCBH-1 hash**.
- The row is **NEVER deleted**.
- Unrelated configurations are **NEVER deactivated**.
- Candidate baselines are **NEVER promoted** during decommission.
- Unrelated active configuration ambiguity is **NEVER silently resolved**.

### 8.3 Post-Decommission Governance State
Upon successful decommission:
1. Revision 2 of `anyar-retail-daily-app` becomes `is_active = False`.
2. Anchor `local-sandbox-gateway` has zero active baselines.
3. The next call to `POST .../baseline/promote` independently inspects the anchor:
   - Confirms zero active baselines exist (cardinality 0).
   - Validates the pending modern candidate.
   - Promotes the candidate to active Revision 3 with modern CCBH-1 hash and verified audit provenance.

---

## 9. Work Package 1 — OCC Remediation Implementation Boundary

This package resolves all OCC concurrency, evidence freshness, CAS integrity, and rollback mechanics:

### File Allowlist (4 Files Strictly):
1. `backend/app/domains/governance/baseline_service.py`:
   - In-transaction active baseline CAS under `BEGIN IMMEDIATE`.
   - Option D evidence freshness check ($T_{\text{eval}}$ bound, 3600s TTL).
   - Cardinality checks and query symmetry between validation and promotion.
   - Error code catalog updates (`E_ACTIVE_BASELINE_HASH_MUTATED`, `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION`, etc.).
2. `backend/app/domains/governance/baseline_schemas.py`:
   - Request and response models for baseline candidate, validation, promotion, active, and history.
   - Gating error schema and structured reason payloads.
3. `backend/app/api/v1/router.py`:
   - Endpoint `/workspaces/{workspace_id}/harness/baseline/promote` (singular route alignment).
   - Error mapping for `BaselineConflictError` (HTTP 409) and `BaselineGatingError` (HTTP 422).
4. `backend/tests/test_phase_h2_5_occ_remediation.py`:
   - Dedicated unit and multi-process test suite implementing the 64 ratified OCC test specifications.

---

## 10. Work Package 2 — Trusted Provenance & Legacy Decommission Implementation Boundary

This package resolves generic configuration write isolation, reserved type enforcement, audit provenance binding, challenge lifecycle, and legacy decommission:

### File Allowlist (5 Files Strictly):
1. `backend/app/domains/runtime/manager.py`:
   - `create_config_revision`: Enforce `RESERVED_GOVERNANCE_CONFIG_TYPES` rejection; block writes if resource hosts an active baseline (`E_RESOURCE_HAS_ACTIVE_BASELINE`).
   - `rollback_config_revision`: Enforce reserved type and active baseline displacement checks.
2. `backend/app/domains/governance/baseline_service.py`:
   - Challenge lifecycle in-memory cache, monotonic expiry, CSPRNG nonce generation.
   - `decommission_legacy_baseline` implementation under `BEGIN IMMEDIATE` with lock ordering.
   - Audit provenance cross-verification (`P5`) in baseline promotion CAS.
3. `backend/app/domains/governance/baseline_schemas.py`:
   - Schemas: `BaselineLegacyPreviewResponse`, `BaselineLegacyChallengeResponse`, `BaselineLegacyDecommissionRequest`, `BaselineLegacyDecommissionResponse`.
4. `backend/app/api/v1/router.py`:
   - Add `PERMISSION_BASELINE_LEGACY_DECOMMISSION = "baseline:legacy:decommission"` to `ROLE_PERMISSIONS_CATALOG`.
   - Endpoints:
     - `GET /workspaces/{workspace_id}/harness/baseline/legacy/preview`
     - `POST /workspaces/{workspace_id}/harness/baseline/legacy/challenge`
     - `POST /workspaces/{workspace_id}/harness/baseline/legacy/decommission`
   - Rejection of `"HARNESS_BASELINE"` in `POST /resources/{resource_id}/configs` (HTTP 403).
5. `backend/tests/test_phase_h2_5_provenance_and_decommission.py`:
   - Dedicated test suite implementing all generic isolation, challenge runtime, provenance binding, and legacy decommission test specifications.

> [!IMPORTANT]
> **Zero Database Schema Migrations:** Neither work package requires modifying `backend/app/db/models.py`. Both packages operate strictly within the existing schema.

---

## 11. Deduplicated Test Inventory & Evidence Status

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ COMPREHENSIVE RECONCILED TEST INVENTORY (148 ENTRIES)                           │
├───────────────────────────────────────────────────────────────────┬─────────────┤
│ 1. Ratified Single-Process Unit Test Specifications (Class 1)     │ 57 Tests    │
│ 2. Ratified Multi-Process Specification Contracts (Class 2)       │ 5 Contracts │
│ 3. Ratified Policy & Architecture Assertions (Class 3)            │ 2 Assertions│
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ RATIFIED OCC BASELINE INVENTORY SUB-TOTAL                         │ 64 Entries  │
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ 4. D.2.3.9 Proposed Identity Extension (OCC-ID-01 .. OCC-ID-15)   │ 15 Tests    │
│ 5. D.2.3.10 Proposed Unclassified Identity (OCC-UID-01 .. 15)     │ 15 Tests    │
│ 6. D.2.3.11 Proposed Provenance & Migration (OCC-PROV-01 .. 12)   │ 12 Tests    │
│ 7. D.2.3.12 Proposed Precedence & Decommission (OCC-FINAL-01 .. 14│ 14 Tests    │
│ 8. D.2.3.13 Proposed Provenance Security (OCC-TRUST-01 .. 04)     │  4 Tests    │
│ 9. D.2.3.13 Proposed Challenge Lifecycle (OCC-CHALLENGE-01 .. 12) │ 12 Tests    │
│ 10. D.2.3.14 Generic Write Isolation (OCC-GEN-01 .. 06)           │  6 Tests    │
│ 11. D.2.3.14 Provenance Audit Binding (OCC-PROV-BIND-01 .. 04)    │  4 Tests    │
│ 12. D.2.3.14 Challenge Monotonic & Deadlock (OCC-MONO-01, LOCK-01)│  2 Tests    │
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ COMBINED TEST INVENTORY TOTAL                                     │ 148 Entries │
└───────────────────────────────────────────────────────────────────┴─────────────┘
                             64 + 15 + 15 + 12 + 14 + 4 + 12 + 6 + 4 + 2 = 148
```

### Detailed Breakdown of Newly Codified Test Specifications (D.2.3.14)

| Test ID | Test Objective | Setup / Injected Condition | Expected Result | HTTP | Transaction & Mutation Set | Evidence Class |
|---|---|---|---|---|---|---|
| **OCC-GEN-01** | Generic Router Rejects Reserved Type | `POST /resources/{id}/configs` with `"config_type": "HARNESS_BASELINE"` | Rejected at route gate | 403 | Pre-transaction; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-GEN-02** | Manager Rejects Reserved Type | Direct `manager.create_config_revision` with `"HARNESS_BASELINE"` | Raises `ValueError` | N/A | Service-level abort; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-GEN-03** | Generic Write Cannot Displace Active Baseline | Call `POST /resources/{anchor_id}/configs` while active baseline exists | Fails with active baseline conflict | 409 | `E_RESOURCE_HAS_ACTIVE_BASELINE`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-GEN-04** | Rollback Cannot Displace Active Baseline | Call rollback on anchor resource while active baseline exists | Fails with active baseline conflict | 409 | `E_RESOURCE_HAS_ACTIVE_BASELINE`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-GEN-05** | Generic Write Allowed on Non-Baseline Resource | Call `POST /resources/{repo_id}/configs` on PHP repo | Succeeds; increments revision | 200 | Commits new revision; `is_active=True` | `TEST_SPECIFICATION` |
| **OCC-GEN-06** | Generic Write Allowed When Zero Active Baselines | Call `POST /resources/{anchor_id}/configs` when no baseline active | Succeeds normally | 200 | Commits new revision; `is_active=True` | `TEST_SPECIFICATION` |
| **OCC-PROV-BIND-01**| Provenance Audit Verification Passes | Valid candidate promoted with matching `HARNESS_BASELINE_PROMOTED` audit | Verified genuine baseline; CAS passes | 200 | Candidate promoted; audit bound | `TEST_SPECIFICATION` |
| **OCC-PROV-BIND-02**| Missing Promotion Audit Fails Closed | Direct DB row with `"HARNESS_BASELINE"`, valid CCBH-1, but no audit log | Fails closed as unverified provenance | 409 | `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-BIND-03**| Mismatched Candidate ID in Audit Fails | Audit log candidate ID does not match active row ID | Fails closed as unverified provenance | 409 | `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-BIND-04**| Mismatched Hash in Audit Fails | Audit log snapshot hash does not match active row hash | Fails closed as unverified provenance | 409 | `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-MONO-01** | Monotonic Clock Authority Boundary | System clock shifted backward 1 hour during active challenge | Monotonic timer expires at exactly 300s | 409 | `E_LEGACY_MIGRATION_ACK_STALE`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-LOCK-01** | Deadlock-Free Lock Hierarchy | Concurrent promotion and decommission requests | `_BASELINE_PROMOTION_LOCK` -> `_CHALLENGE_LOCK` -> SQLite `BEGIN IMMEDIATE` | 200/409 | No deadlock; sequential execution | `TEST_SPECIFICATION` |

---

## 12. Residual Risk Register

| Risk ID | Residual Risk Description | Severity | Impact | Mitigation / Control | Explicit Closure Gate |
|---|---|---|---|---|---|
| **RSK-01** | Process-local challenge cache dropped on restart | LOW | Pending challenges lost on server reboot | Fail-safe: Operator simply requests a fresh challenge via `POST .../challenge` | Controlled by design |
| **RSK-02** | Contention on `_BASELINE_PROMOTION_LOCK` under high load | MEDIUM | Concurrent promotion/decommission returns 409 | 15,000ms driver timeout with busy backoff and retry guidance | Verified in D.2 stress tests |
| **RSK-03** | Child repository runtime config unclassified | MEDIUM | If attached to anchor, blocks promotion fail-closed | `scanner.py` attaches toolchains strictly to repo resources, not gateway anchor | Scope isolation verified |
| **RSK-04** | Operator credentials rotate during 300s challenge window | LOW | Actor mismatch check rejects confirmation | Operator re-authenticates and issues fresh challenge | Re-auth closure gate |

---

## 13. Final Gate Decision & Explicit Authorization Boundary

### **Gate Recommendation: `READY_FOR_IMPLEMENTATION_SPECIFICATION`**

**Grounds for Implementation Readiness:**
1. **Generic Write Isolation Sealed:** Router and manager boundaries block reserved types and active baseline displacement without schema changes.
2. **Audit Provenance Bound:** Active baselines must match atomic `HARNESS_BASELINE_PROMOTED` audit entries, preventing forgery.
3. **Challenge Runtime Hardened:** Monotonic clock authority, length-prefixed framing, and deadlock-free lock ordering fully specified.
4. **Implementation Strictly Decoupled:** Two bounded work packages (4 files for OCC, 5 files for Provenance/Decommission) established with zero schema migrations.
5. **Exact Deduplicated Inventory:** 148 entries verified with non-overlapping identifiers.

---

### Explicit Authorization & Hold Boundaries

> [!CAUTION]
> **Implementation Authorization:** Strictly **NOT GRANTED**.  
> **Legacy Migration Authorization:** Strictly **NOT GRANTED**.  
> **Phase H2.5-D.3 (Real Candidate Capture):** Strictly on **HOLD**.  
> **Working Tree State:** Pristine. Commit HEAD `5667ac9bec2fde6c6c764abf51043ce8529b6b09` unmodified.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
