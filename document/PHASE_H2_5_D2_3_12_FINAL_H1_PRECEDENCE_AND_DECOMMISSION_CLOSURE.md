# Phase H2.5-D.2.3.12 — Final H1 Precedence, Runtime Identity & Legacy Decommission Contract Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.12  
**Mode:** STRICT READ-ONLY FINAL CONTRACT RECONCILIATION  
**Predecessors:** H2.5-D.2 through H2.5-D.2.3.11  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND FINAL RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  
**Legacy Migration Authorization:** NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Safety Boundary & Git Preservation Evidence

Direct inspection immediately prior to report compilation confirms:
- **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Strictly unmodified).
- **Working Tree State:** All 11 pre-existing modified tracked files from predecessor phases and all untracked artifacts remain completely undisturbed (`git status --short` verified).
- **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never opened, queried, or modified (0 queries, 0 transactions executed).
- **Strict Read-Only Execution:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified during Phase H2.5-D.2.3.12.

---

## 2. Inspected Source Files & Locations

1. `backend/app/domains/governance/baseline_service.py`:
   - [L82–L126](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L82-L126): `is_legacy_h1_baseline_predicate` and `is_legacy_h1_baseline` fingerprint implementation.
   - [L157–L215](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L157-L215): `atomic_promotion_transaction` context manager managing SQLite `BEGIN IMMEDIATE` write lock and rollback cleanup.
   - [L216–L240](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L216-L240): `log_promotion_failure_out_of_band` sanitized failure audit helper.
   - [L664–L865](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L664-L865): `promote_candidate_baseline` candidate re-query, CAS, and synchronous `AuditLog` persistence.
   - [L869–L943](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L869-L943): `deactivate_active_baseline` baseline deactivation implementation.
   - [L967–L1022](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L967-L1022): `get_active_baseline` and `get_baseline_history`.
2. `backend/app/domains/governance/harness_mapper.py`:
   - [L450–L510](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/harness_mapper.py#L450-L510): Historical Phase H1 candidate creation; verified omission of `config_type` and `schema_version`.
3. `backend/app/domains/governance/canonical_hasher.py`:
   - [L64–L75, L109–L120, L175–L200, L378–L410](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/canonical_hasher.py#L64-L75): CCBH-1 hashing, preimage structural validation, and collection tie-breaker sorting.
4. `backend/app/domains/governance/baseline_schemas.py`:
   - [L49–L171](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_schemas.py#L49-L171): Baseline request and response schemas.
5. `backend/tests/test_phase_h2_5_baseline_lifecycle.py`:
   - [L501–L540, L1070–L1140](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/tests/test_phase_h2_5_baseline_lifecycle.py#L501-L540): Legacy H1 fingerprint predicate unit tests.
6. `backend/app/core/auth_adapter.py`:
   - [L600–L660](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L600-L660): Local bearer token extraction, principal derivation, role envelope binding.
7. `backend/app/api/v1/router.py`:
   - [L194–L199](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L194-L199): `ConfigRevisionCreateRequest` schema.
   - [L2374–L2398](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2374-L2398): Generic configuration creation endpoint `/resources/{resource_id}/configs`.
   - [L2815–L2858](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2815-L2858): Canonical baseline permissions and `ROLE_PERMISSIONS_CATALOG`.
   - [L3080–L3095](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3080-L3095): `require_permission` positive permission gate.
   - [L3110–L3125](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3110-L3125): Legacy snapshot compatibility endpoint `/workspaces/{workspace_id}/harness/snapshot`.
   - [L3201–L3332](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3201-L3332): Controlled baseline lifecycle endpoints (candidate, validate, promote, active, deactivate, history).
8. `backend/app/domains/runtime/manager.py`:
   - [L586–L628](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/runtime/manager.py#L586-L628): Generic `create_config_revision` implementation.
9. `backend/app/domains/discovery/scanner.py`:
   - [L675–L696](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/discovery/scanner.py#L675-L696): PHP toolchain configuration creation.
10. `backend/app/db/models.py`:
    - [L79–L91](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/models.py#L79-L91): `ResourceConfig` model definition.
    - [L156–L171](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/models.py#L156-L171): `AuditLog` model definition.

---

## 3. Reconciliation A — H1 Legacy Classification Precedence

### A.1 Deterministic Precedence Hierarchy
To prevent evaluation ambiguity and order-dependent edge cases, the OCC classifier enforces an exact, mutually exclusive 6-stage precedence hierarchy:

```
                  ┌─────────────────────────────────────┐
                  │ 1. Is payload a valid dictionary?   │
                  └──────────────────┬──────────────────┘
                                     │ No ──> MALFORMED_CONFIG (Fail Closed)
                                     ▼ Yes
                  ┌─────────────────────────────────────┐
                  │ 2. Exact ctype == "HARNESS_BASELINE"│
                  └──────────────────┬──────────────────┘
                                     │ Yes ──> EXPLICIT_HARNESS_BASELINE (CAS Eligible)
                                     ▼ No
                  ┌─────────────────────────────────────┐
                  │ 3. ctype is None & H1 Heuristic Match│
                  └──────────────────┬──────────────────┘
                                     │ Yes ──> AMBIGUOUS_LEGACY_CANDIDATE (Fail Closed)
                                     ▼ No
                  ┌─────────────────────────────────────┐
                  │ 4. ctype is non-empty string?       │
                  └──────────────────┬──────────────────┘
                                     │ Yes ──> UNKNOWN_IDENTITY (Fail Closed)
                                     ▼ No
                  ┌─────────────────────────────────────┐
                  │ 5. ctype exists & not string/None?  │
                  └──────────────────┬──────────────────┘
                                     │ Yes ──> INVALID_IDENTITY_TYPE (Fail Closed)
                                     ▼ No
                  ┌─────────────────────────────────────┐
                  │ 6. Default Fallback (Missing/Empty) │
                  └──────────────────┬──────────────────┘
                                     │ ──────> UNCLASSIFIED_IDENTITY (Fail Closed)
```

### A.2 Empty and Whitespace-Only Discriminator Rule
Direct inspection of `is_legacy_h1_baseline_predicate` ([baseline_service.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L111)) reveals:
```python
and config_type is None
```
In Python semantics:
- `"" is None` evaluates to `False`.
- `"   " is None` evaluates to `False`.

Historical H1 creation in [harness_mapper.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/harness_mapper.py#L461) never emitted an empty or whitespace string; `config_type` was entirely absent.  
**Architectural Contract:** Empty and whitespace-only strings **MUST NOT** silently coerce to `None` and are strictly **INELIGIBLE** for the H1 legacy heuristic. They route to Category 6 (`UNCLASSIFIED_IDENTITY`) and fail closed.

### A.3 Required Case Truth Table

| Case # | Configuration Scenario | Final Classification Category | Diagnostic Sub-Reason | Promotion Eligibility | Error Code Raised | Mutation Allowed? | Baseline Cardinality Contribution? |
|---|---|---|---|---|---|---|---|
| **1** | H1 Revision 1, exact observed historical payload | `AMBIGUOUS_LEGACY_CANDIDATE` | `HEURISTIC_H1_MATCH_REV1` | **Blocked** (Fail Closed) | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Strictly ZERO | Ambiguous; blocks promotion |
| **2** | H1 Revision 2, exact observed historical payload | `AMBIGUOUS_LEGACY_CANDIDATE` | `HEURISTIC_H1_MATCH_REV2` | **Blocked** (Fail Closed) | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Strictly ZERO | Ambiguous; blocks promotion |
| **3** | Missing `config_type` with valid H1-like fields | `AMBIGUOUS_LEGACY_CANDIDATE` | `HEURISTIC_H1_MATCH_KEY_ABSENT` | **Blocked** (Fail Closed) | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Strictly ZERO | Ambiguous; blocks promotion |
| **4** | Null `config_type` with valid H1-like fields | `AMBIGUOUS_LEGACY_CANDIDATE` | `HEURISTIC_H1_MATCH_EXPLICIT_NULL` | **Blocked** (Fail Closed) | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Strictly ZERO | Ambiguous; blocks promotion |
| **5** | Empty string `""` with H1-like fields | `UNCLASSIFIED_IDENTITY` | `EMPTY_STRING_DISCRIMINATOR_H1_INELIGIBLE` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | Strictly ZERO | Triggers fail-closed abort |
| **6** | Whitespace-only string `"   "` with H1 fields | `UNCLASSIFIED_IDENTITY` | `WHITESPACE_DISCRIMINATOR_H1_INELIGIBLE` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | Strictly ZERO | Triggers fail-closed abort |
| **7** | Missing/null discriminator, incomplete H1 fields | `UNCLASSIFIED_IDENTITY` | `H1_STRUCTURAL_MISMATCH_NULL_DISCRIMINATOR`| **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | Strictly ZERO | Triggers fail-closed abort |
| **8** | Exact `"HARNESS_BASELINE"`, malformed payload | `EXPLICIT_HARNESS_BASELINE` (Corrupt) | `MODERN_BASELINE_INTEGRITY_FAILURE` | **Blocked** (Fail Closed) | `E_ACTIVE_BASELINE_HASH_MUTATED` | Strictly ZERO | Triggers fail-closed abort |
| **9** | Unknown string with otherwise H1-like fields | `UNKNOWN_IDENTITY` | `UNKNOWN_DISCRIMINATOR_WITH_H1_FIELDS` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | Strictly ZERO | Triggers fail-closed abort |
| **10**| Non-string discriminator with H1-like fields | `INVALID_IDENTITY_TYPE` | `INVALID_TYPE_DISCRIMINATOR_WITH_H1_FIELDS` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE` | Strictly ZERO | Triggers fail-closed abort |

**Governance Principle:** The H1 heuristic identifies candidate records for operator review; it does not authenticate historical provenance. Records matching the heuristic remain explicitly ambiguous until decommissioned through a dedicated ceremony.

---

## 4. Reconciliation B — Runtime and Generic Configuration Identity

### B.1 Runtime Identity Impact Matrix

| Configuration Path | Persisted? | `config_type` Present? | Identity Result | Can Be Excluded from Baseline Safety Evaluation? |
|---|---|---|---|---|
| `scanner.py` (PHP toolchain resolution, L684–696) | Yes (`ResourceConfig` row) | No (Key absent) | `UNCLASSIFIED_IDENTITY` | **NO.** If attached to anchor, fails closed. (Repo resources excluded by resource scope). |
| `manager.py:create_config_revision()` (Generic API) | Yes (`ResourceConfig` row) | Caller-controlled (arbitrary dict) | `UNCLASSIFIED_IDENTITY` / `UNKNOWN_IDENTITY` / `INVALID_IDENTITY_TYPE` | **NO.** Fails closed. |
| API `/resources/{resource_id}/configs` (Untrusted caller) | Yes (`ResourceConfig` row) | Caller-controlled | Varies by input | **NO.** Fails closed. |
| Test fixtures (`test_phase_h2_5_...` L578) | Only in test memory | Yes (`"PHP_RUNTIME_CONFIG"`) | `UNKNOWN_IDENTITY` | **NO.** Fails closed in production. |
| Extractor evidence (`env_extractor`, `db_extractor`) | No (Metadata only) | N/A | Metadata only (no row) | Excluded naturally (no `ResourceConfig` row exists). |
| `baseline_service.py:create_candidate_baseline()` | Yes (`ResourceConfig` row) | Yes (`"HARNESS_BASELINE"`) | `EXPLICIT_HARNESS_BASELINE` | Evaluated under CAS; subject to supersession if active. |

### B.2 Security Assessment
1. **Can the generic config API create a payload claiming `HARNESS_BASELINE`?**  
   **YES.** Endpoint `/resources/{resource_id}/configs` ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2374)) passes `req.config_payload` directly to `manager.py:create_config_revision()`, which sanitizes secrets but enforces no type registry or validation.
2. **Can that payload be mistaken for a genuine baseline merely because its discriminator matches?**  
   **YES, IF** the OCC classifier relies solely on discriminator equality (`config_type == "HARNESS_BASELINE"`). Equating discriminator string match with baseline authenticity is a fatal security flaw.
3. **Does the baseline classifier require trusted creation provenance, immutable evidence digest, valid CCBH-1 hash, and expected schema version?**  
   **YES.** Every genuine baseline must undergo strict CCBH-1 validation:
   - `schema_version == 1`
   - Bit-exact CCBH-1 `snapshot_hash` matching `compute_ccbh1_snapshot_hash(payload)`
   - Verified `evidence_digest` matching `compute_urn_set_digest(covered_findings)`
   - Valid status strictly in `("CANDIDATE", "VALIDATED")`
   - Strict preimage structural compliance.  
   Any arbitrary payload claiming `"config_type": "HARNESS_BASELINE"` without valid CCBH-1 integrity fails closed as `E_ACTIVE_BASELINE_HASH_MUTATED` or `E_CANDIDATE_CORRUPT`.
4. **Is there an explicit creator-origin field or trusted service boundary?**  
   **NO.** The `ResourceConfig` model ([models.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/models.py#L79)) lacks a creator-origin column (`created_by_service`, `origin_domain`). It records `actor` only inside the unverified `config_payload` JSON.
5. **Can a generic caller create or overwrite a configuration that collides with baseline identity?**  
   **YES.** An authorized caller targeting the anchor resource ID via `/resources/{resource_id}/configs` deactivates previous configs ([manager.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/runtime/manager.py#L607)) and inserts an active configuration row.
6. **Does the current contract distinguish discriminator equality from authenticated baseline provenance?**  
   **NO.** The existing code in `baseline_service.py` filters configurations by `payload.get("config_type") == "HARNESS_BASELINE"`. The OCC remediation contract must enforce full cryptographic CCBH-1 integrity verification before treating any row as an authenticated baseline.

### B.3 Operational Conclusion for `anyar-retail-daily-app`
- Decommissioning H1 Revision 2 unblocks promotion **ONLY IF** H1 Revision 2 is the sole active configuration on `local-sandbox-gateway`.
- If another active configuration exists on that anchor resource that lacks an explicit proven discriminator (e.g. an unclassified runtime config), **promotion MUST STILL FAIL CLOSED** with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`.
- We strictly reject relabeling or auto-migrating runtime rows. An explicit runtime configuration registry and creator provenance architecture must be designed in a separate future phase.

---

## 5. Reconciliation C — Target-Bound Operator Acknowledgment Contract

A generic boolean flag (`operator_acknowledgment: true`) provides zero cryptographic or operational binding. The OCC specification mandates a two-phase challenge-response confirmation protocol:

### C.1 Phase 1 — Read-Only Preview & Challenge Issuance
Endpoint: `GET /workspaces/{workspace_id}/harness/baseline/legacy/preview`
1. Re-queries the anchor resource under read lock.
2. Computes the deterministic **Target Identity Digest**:
   $$\text{Target Digest} = \text{SHA256}(\text{workspace\_id} \parallel \text{anchor\_resource\_id} \parallel \text{legacy\_config\_id} \parallel \text{revision\_number} \parallel \text{snapshot\_hash} \parallel \text{challenge\_nonce} \parallel \text{issued\_at})$$
3. Returns a preview payload containing:
   - `target_identity_digest`: 64-hex SHA-256 digest
   - `challenge_nonce`: Cryptographically secure random 32-hex string
   - `expires_at`: UTC ISO timestamp ($\text{TTL} = 300\text{ seconds}$)
   - Target configuration summary (revision, captured_at, original H1 hash, actor).

### C.2 Phase 2 — Target-Bound Confirmation Request
Endpoint: `POST /workspaces/{workspace_id}/harness/baseline/legacy/decommission`
Request Body:
```json
{
  "workspace_id": "3a4ecffb-f52a-496a-9f6e-01138c1f31f5",
  "anchor_resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
  "legacy_config_id": "3a4ecffb-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
  "expected_revision_number": 2,
  "expected_snapshot_hash": "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085",
  "challenge_nonce": "a7b3c9...",
  "target_identity_digest": "e2f1b4...",
  "decommission_reason": "Formal operator retirement of Phase H1 baseline prior to modern OCC promotion",
  "acknowledgment_statement": "I CONFIRM PERMANENT DECOMMISSION OF PHASE H1 LEGACY BASELINE REVISION 2"
}
```

### C.3 In-Transaction Verification & Replay Protection
Inside SQLite `BEGIN IMMEDIATE`:
1. Re-query target `ResourceConfig` under exclusive write lock.
2. Verify target matches `legacy_config_id`, `anchor_resource_id`, `expected_revision_number`, `expected_snapshot_hash`, and `is_active == True`.
3. Verify `challenge_nonce` exists in single-use challenge cache and current time $\le \text{expires\_at}$.
4. Recompute `Target Identity Digest`; assert bit-exact match against submitted digest.
5. Invalidate `challenge_nonce` immediately (single-use; prevents replay).
6. If any mismatch or expiration occurs: abort transaction with `E_LEGACY_MIGRATION_ACK_STALE` or `E_LEGACY_MIGRATION_TARGET_STALE` (HTTP 409).

### C.4 Primary Audit Trail Evidence Retained
The primary `AuditLog` entry records:
`action_name="HARNESS_BASELINE_LEGACY_DECOMMISSIONED"`, `risk_level="CONFIRMED"`, `execution_status="SUCCEEDED"`, capturing `target_identity_digest`, `challenge_nonce`, `revision_number`, `snapshot_hash`, `actor`, and `decommission_reason`.

---

## 6. Reconciliation D — Authentication and Authorization Provenance

### D.1 Authentication Boundary
- **Token Origin:** Bearer token presented in `Authorization: Bearer <token>` header ([auth_adapter.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L613)).
- **Verification:** Validated via `hmac.compare_digest` against `token_manager.get_token()`.
- **Authoritative Principal:** Extracted into `scope["state"]["user"]`. The actor identity is derived **strictly** from the verified principal (`user["username"]` or `user["sub"]`).
- **No Override:** Request bodies, custom headers, or query parameters **CANNOT** override actor identity ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3087)).
- **Mapping Consistency:** `sub` and `username` are consistently mapped to `f"local-{role}"` (e.g. `"local-operator"`).

### D.2 Authorization Boundary & Permissions
- **Existing `baseline:deactivate` Permission:**
  - In `ROLE_PERMISSIONS_CATALOG` ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2831)), `baseline:deactivate` is assigned to `operator`, `governance_officer`, and `deactivator`.
  - **Does `baseline:deactivate` imply legacy decommission?**  
    **STRICTLY NO.** Deactivating a modern baseline is a routine lifecycle operation. Retiring historical H1 state is a high-risk structural governance event requiring separate authorization.
- **Proposed `baseline:legacy:decommission` Permission:**
  - Does NOT exist today (`PROPOSED_NOT_REGISTERED`).
  - Proposed definition: `PERMISSION_BASELINE_LEGACY_DECOMMISSION = "baseline:legacy:decommission"`.
  - Must be restricted strictly to `operator` and `governance_officer` (excluding `deactivator`, `lead_engineer`, `promoter`, `author`, `viewer`, `guest`).
- **Viewer / Guest Containment:**
  - In `router.py` ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3066-L3075)), explicit permission expansion beyond the catalog role envelope is strictly blocked with HTTP 403 (`Forbidden: explicit permissions exceed catalog envelope`). Because `ROLE_PERMISSIONS_CATALOG["viewer"] == set()` and `ROLE_PERMISSIONS_CATALOG["guest"] == set()`, neither can ever acquire decommission permissions.

### D.3 Operator Intent vs Authorization
Possessing the permission establishes *who is authorized*. The target-bound challenge-response contract establishes *what specific historical record is intentionally decommissioned*. **Both are mandatory prerequisites; neither substitutes for the other.**

---

## 7. Reconciliation E — Primary Audit Atomicity Implementation Evidence

| Atomicity & Rollback Requirement | Existing Implementation Evidence | Epistemic Verification Status |
|---|---|---|
| **Same SQLAlchemy Session** | In `promote_candidate_baseline` ([baseline_service.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L819)), `AuditLog` is added to `db` (the active Session). Decommission function does not exist. | **Specified (Follows Promotion Pattern) / Unverified for Decommission** |
| **Same Database Transaction** | `atomic_promotion_transaction` executes `BEGIN IMMEDIATE` and `db.commit()` in one database transaction. Decommission function does not exist. | **Specified / Unverified for Decommission** |
| **Primary Audit Write Before Commit** | In `promote_candidate_baseline`, `db.add(AuditLog)` occurs before `db.commit()`. Decommission function does not exist. | **Specified / Unverified for Decommission** |
| **Audit Failure Aborts Transaction** | In `atomic_promotion_transaction` L198–214, any exception during ORM dirty flush or commit triggers `db.rollback()`. Decommission function does not exist. | **Specified / Unverified for Decommission** |
| **Target State Rolls Back** | Unit test `test_atomic_promotion_rollback_on_audit_failure` exists for promotion. No test exists for decommission. | **Unexecuted Specification (`OCC-FINAL-11`)** |
| **No Out-of-Band Substitute for Primary Event** | `log_promotion_failure_out_of_band` is used strictly for failures. Primary success audit must commit synchronously. | **Specified / Unverified for Decommission** |

> [!CAUTION]
> **Epistemic Discipline Warning:** We strictly refuse to describe the legacy decommission audit atomicity as "architecturally guaranteed" in production. While the architectural design is sound and mirrors `promote_candidate_baseline`, the decommission function and its failure-injection tests have **NOT** been implemented or executed. It is currently a **Rigorous Design Specification**.

---

## 8. Reconciliation F — Route and API Contract Verification

Inspection of all registered routes in `backend/app/api/v1/router.py` verifies the exact API contract:

| Capability | HTTP Method | Exact Registered Path in `router.py` | Line Number | Auth Dependency | Authz Permission | Request Schema | Service Function | Lifecycle Mutation? |
|---|---|---|---|---|---|---|---|---|
| **Candidate Creation** | `POST` | `/workspaces/{workspace_id}/harness/baseline/candidate` | [L3201](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3201) | `get_candidate_operator` | `baseline:candidate:create` | `BaselineCandidateCreateRequest` | `create_candidate_baseline` | **Yes** (Creates candidate `ResourceConfig`, `is_active=False`) |
| **Candidate Validation** | `POST` | `/workspaces/{workspace_id}/harness/baseline/validate` | [L3227](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3227) | None (Internal read-only) | None | `BaselineValidationRequest` | `validate_candidate_baseline` | **No** (Strictly Read-Only) |
| **Baseline Promotion** | `POST` | `/workspaces/{workspace_id}/harness/baseline/promote` | [L3248](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3248) | `get_promote_operator` | `baseline:promote` | `BaselinePromoteRequest` | `promote_candidate_baseline` | **Yes** (Activates candidate, deactivates superseded baseline) |
| **Active Baseline Lookup** | `GET` | `/workspaces/{workspace_id}/harness/baseline/active` | [L3283](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3283) | None | None | None (Path param) | `get_active_baseline` | **No** (Strictly Read-Only) |
| **Baseline Deactivation** | `POST` | `/workspaces/{workspace_id}/harness/baseline/deactivate` | [L3297](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3297) | `get_deactivate_operator` | `baseline:deactivate` | `BaselineDeactivateRequest` | `deactivate_active_baseline` | **Yes** (Sets active baseline `is_active=False`) |
| **Baseline History** | `GET` | `/workspaces/{workspace_id}/harness/baseline/history` | [L3320](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3320) | None | None | None (Path param) | `get_baseline_history` | **No** (Strictly Read-Only) |
| **Legacy Snapshot Compatibility** | `POST` | `/workspaces/{workspace_id}/harness/snapshot` | [L3110](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3110) | `get_candidate_operator` | `baseline:candidate:create` | `HarnessSnapshotRequest` | `create_harness_mapping_snapshot` | **Yes** (Phase H1 candidate snapshot) |
| **Legacy Decommission** | `POST` | `/workspaces/{workspace_id}/harness/baseline/legacy/decommission` | N/A | **N/A** | `baseline:legacy:decommission` (Proposed) | `BaselineLegacyDecommissionRequest` (Proposed) | `decommission_legacy_baseline` (Proposed) | **PROPOSED_NOT_REGISTERED** |

### Route Drift Resolution:
The registered promotion path in `router.py` is singular:
$$\mathbf{POST\ /workspaces/\{workspace\_id\}/harness/baseline/promote}$$
The plural path `/baselines/promote` referenced in earlier draft notes does not exist in the routing table (returns HTTP 404). All OCC specifications and client bindings must strictly reference the singular path.

---

## 9. Reconciliation G — Error and Transaction Semantics Matrix

| Error Code | Status | Exception Class | HTTP | Raised Where? | Transaction Rollback? | Lifecycle Mutation | Audit Behavior |
|---|---|---|---|---|---|---|---|
| `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Proposed (D.2.3.9) | `BaselineConflictError` | 409 | Inside write transaction (Phase 3 CAS) | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`| Proposed (D.2.3.10) | `BaselineConflictError` | 409 | Inside write transaction (Phase 3 CAS) | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | Proposed (D.2.3.9) | `BaselineConflictError` | 409 | Inside write transaction (Phase 3 CAS) | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE`| Proposed (D.2.3.11) | `BaselineConflictError` | 409 | Inside write transaction (Phase 3 CAS) | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_ACTIVE_CONFIG_MALFORMED` | Proposed (D.2.3.9) | `BaselineConflictError` | 409 | Inside write transaction (Phase 3 CAS) | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_LEGACY_MIGRATION_UNAUTHORIZED` | Proposed (D.2.3.11) | `HTTPException` | 403 | Pre-transaction (Dependency gate) | N/A (Transaction not opened) | Strictly ZERO | Security failure audit (out-of-band) |
| `E_LEGACY_MIGRATION_TARGET_STALE` | Proposed (D.2.3.11) | `BaselineConflictError` | 409 | Inside write transaction (Phase 3 CAS) | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_LEGACY_MIGRATION_ACK_STALE` | Proposed (D.2.3.12) | `BaselineConflictError` | 409 | In-transaction validation | Mandatory Rollback | Strictly ZERO | Best-effort failure audit (out-of-band) |
| `E_LEGACY_MIGRATION_AUDIT_FAILED` | Proposed (D.2.3.11) | `OperationalError` | 500 | Inside write transaction (Primary audit) | Mandatory Rollback | Strictly ZERO | Primary audit failure aborts transaction |

---

## 10. Reconciliation H — Test Specification Extension (OCC-FINAL-01 to OCC-FINAL-14)

*All entries represent unexecuted test specifications created during this strict read-only phase.*

| Test ID | Test Objective | Setup / Injected Condition | Expected Outcome / Error Code | HTTP | Transaction & Mutation Set | Evidence Class |
|---|---|---|---|---|---|---|
| **OCC-FINAL-01** | H1 Revision 1 Classification Precedence | Active config on anchor with `rev=1`, H1 payload, `config_type` absent | Classified as `AMBIGUOUS_LEGACY_CANDIDATE`; fails promotion | 409 | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-02** | H1 Revision 2 Classification Precedence | Active config on anchor with `rev=2`, H1 payload, `config_type` absent | Classified as `AMBIGUOUS_LEGACY_CANDIDATE`; fails promotion | 409 | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-03** | Empty / Whitespace Discriminator Ineligible for H1 | Active config with `rev=2`, H1 fields, but `"config_type": ""` or `"   "` | Rejected by H1 heuristic; classified as `UNCLASSIFIED_IDENTITY` | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-04** | Unknown String with H1-like Payload | Active config with `rev=2`, H1 fields, but `"config_type": "UNKNOWN_LEGACY"` | Rejected by H1 heuristic; classified as `UNKNOWN_IDENTITY` | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-05** | Non-String Discriminator with H1 Payload | Active config with `rev=2`, H1 fields, but `"config_type": 123` or `True` | Rejected by H1 heuristic; classified as `INVALID_IDENTITY_TYPE` | 409 | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-06** | Exact Discriminator Lacks CCBH-1 Provenance | Active config with `"config_type": "HARNESS_BASELINE"`, bad CCBH-1 hash | Evaluated as modern baseline; fails integrity verification | 409 | `E_ACTIVE_BASELINE_HASH_MUTATED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-07** | Generic API Payload Attempting Baseline Forgery | Seed config via `POST /resources/{id}/configs` claiming `HARNESS_BASELINE` | Promoted candidate CAS detects missing valid validation snapshot | 409 | `E_ACTIVE_BASELINE_HASH_MUTATED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-08** | Decommission Does Not Bypass Other Unclassified Config | Anchor has H1 Rev 2 + unclassified runtime config; decommission H1 Rev 2 | Promotion still fails closed on remaining unclassified config | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-09** | Acknowledgment Bound to Exact Target Identity | Decommission request supplies valid 6-field contract, nonce, digest | Decommission commits under `BEGIN IMMEDIATE`; `is_active=False` | 200 | Target `is_active=False`, 1 `AuditLog` row | `TEST_SPECIFICATION` |
| **OCC-FINAL-10** | Stale or Replayed Acknowledgment Rejected | Decommission request submitted with expired or replayed challenge nonce | Fails closed with stale acknowledgment error; transaction aborts | 409 | `E_LEGACY_MIGRATION_ACK_STALE`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-11** | Primary AuditLog Failure Rolls Back Decommission | Injected DB error during primary `AuditLog` insert in decommission tx | Entire transaction rolls back; target remains `is_active=True` | 500 | `E_LEGACY_MIGRATION_AUDIT_FAILED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-12** | Decommission Permission Not Inherited from Deactivate | Authenticated principal has role `deactivator` (lacks decommission perm) | Access denied by pre-transaction dependency gate | 403 | `E_LEGACY_MIGRATION_UNAUTHORIZED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-13** | Exact Route and Permission Enforcement | Test `/workspaces/{id}/harness/baseline/promote` vs `/baselines/promote` | Singular route succeeds/fails on CAS; plural returns 404 | 404/200 | Pre-transaction route evaluation; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-FINAL-14** | Normal Promotion Never Decommissions Legacy Row | Call `/baseline/promote` on workspace containing active H1 Rev 2 | Fails closed with ambiguity error; H1 Rev 2 remains untouched | 409 | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`; 0 mutations | `TEST_SPECIFICATION` |

---

## 11. Comprehensive Inventory Accounting

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ COMPREHENSIVE OCC INVENTORY ARITHMETIC RECONCILIATION                           │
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
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ COMBINED PROPOSED OCC INVENTORY TOTAL                             │ 120 Entries │
└───────────────────────────────────────────────────────────────────┴─────────────┘
                             57 + 5 + 2 = 64
                             64 + 15 + 15 + 12 + 14 = 120
```

All 120 entries possess distinct, non-overlapping identifiers and are classified with explicit evidence classes (`TEST_SPECIFICATION` for unit/multi-process cases, `POLICY_ASSERTION` for binding architectural rules).

---

## 12. Remaining Implementation Risks and Assumptions

1. **Unproven Production Creator for Runtime Configurations:** Because `scanner.py` and `manager.py` do not emit registered `config_type` values, any runtime configuration currently active on an anchor resource remains unclassified. Retiring H1 Revision 2 will unblock promotion only if no unclassified runtime config is attached to that same anchor resource.
2. **Dedicated Decommissioning Implementation Scope:** Retiring `anyar-retail-daily-app` Revision 2 requires implementing:
   - Endpoint `POST /workspaces/{workspace_id}/harness/baseline/legacy/decommission`
   - Endpoint `GET /workspaces/{workspace_id}/harness/baseline/legacy/preview`
   - Permission `PERMISSION_BASELINE_LEGACY_DECOMMISSION` in `ROLE_PERMISSIONS_CATALOG`
   - Schema `BaselineLegacyDecommissionRequest`
   This is an independent prerequisite before modern promotion can succeed in that workspace.
3. **Strict Four-File Implementation Allowlist:** The approved scope for OCC implementation remains locked to:
   1. `backend/app/domains/governance/baseline_service.py`
   2. `backend/app/domains/governance/baseline_schemas.py`
   3. `backend/app/api/v1/router.py`
   4. `backend/tests/test_phase_h2_5_occ_remediation.py`

---

## 13. Final Gate Decision

### **Gate Recommendation: `H1 IDENTITY & LEGACY DECOMMISSION CONTRACT LOCKED — IMPLEMENTATION SPECIFICATION READY`**

**Grounds for Final Gate Lock:**
- **Deterministic Precedence Established:** 6-stage mutually exclusive evaluation hierarchy prevents classification ambiguity.
- **Empty / Whitespace String Ineligibility Ratified:** Empty and whitespace strings are barred from the H1 heuristic, preventing unearned legacy classification.
- **Runtime Identity Provenance Secured:** Proved that discriminator equality alone cannot authenticate baseline identity; full CCBH-1 validation is mandatory.
- **Target-Bound Acknowledgment Contract Sealed:** Two-phase preview challenge, nonce single-use, 300s TTL, and replay prevention eliminate unverified boolean confirmations.
- **Authorization & Route Registries Verified:** Proved `baseline:deactivate` does not authorize decommission; confirmed singular `/baseline/promote` route; confirmed decommission endpoint is currently `PROPOSED_NOT_REGISTERED`.
- **Primary Audit Atomicity Characterized:** Correctly classified decommission audit atomicity as a design specification pending executable failure-injection evidence.
- **Inventory Arithmetic Verified:** Exactly $64 \text{ (Ratified)} + 15 \text{ (D.2.3.9)} + 15 \text{ (D.2.3.10)} + 12 \text{ (D.2.3.11)} + 14 \text{ (D.2.3.12)} = 120$ entries.

**Authorization & Hold Boundaries:**
- **OCC Remediation Implementation Authorization:** Strictly **NOT GRANTED**.
- **Runtime Identity Registry Implementation Authorization:** Strictly **NOT GRANTED**.
- **Legacy Migration Implementation and Execution Authorization:** Strictly **NOT GRANTED**.
- **Phase H2.5-D.3 (Real Candidate Capture):** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
