# Phase H2.5-D.2.3.11 — Exact Config Discriminator Provenance, Normalization & Legacy Migration Authorization Boundary Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.11  
**Mode:** STRICT READ-ONLY FINAL PROVENANCE & AUTHORIZATION RECONCILIATION  
**Predecessors:** H2.5-D.2 through H2.5-D.2.3.10  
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
- **Strict Read-Only Execution:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified during Phase H2.5-D.2.3.11.

---

## 2. Inspected Source Files & Locations

1. `backend/app/domains/discovery/scanner.py` ([scanner.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/discovery/scanner.py#L675-L695)): Production creator of PHP toolchain `ResourceConfig`; confirmed omission of `config_type` discriminator.
2. `backend/app/domains/runtime/manager.py` ([manager.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/runtime/manager.py#L586-L625)): Generic `create_config_revision()` implementation; verified callers supply arbitrary dictionaries without mandatory `config_type`.
3. `backend/app/api/v1/router.py` ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L195-L200), [L2375-L2398](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2375-L2398), [L2818](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2818), [L3094](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3094)): `ConfigRevisionCreateRequest` endpoint, `ROLE_PERMISSIONS_CATALOG`, and `PERMISSION_BASELINE_DEACTIVATE`.
4. `backend/app/core/auth_adapter.py` ([auth_adapter.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L623-L640)): Operator principal authentication, permission extraction from `ROLE_PERMISSIONS_CATALOG`.
5. `backend/app/domains/governance/harness_mapper.py` ([harness_mapper.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/harness_mapper.py#L460-L483)): Historical Phase H1 candidate creation; confirmed absence of `config_type`.
6. `backend/app/domains/governance/baseline_service.py` ([baseline_service.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L386-L415)): Modern candidate creation emitting `config_type == "HARNESS_BASELINE"`.
7. `backend/tests/test_phase_h2_5_baseline_lifecycle.py` ([test_phase_h2_5_baseline_lifecycle.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/tests/test_phase_h2_5_baseline_lifecycle.py#L572-L580)): Test fixture using literal `"PHP_RUNTIME_CONFIG"`.

---

## 3. Reconciliation A — Exact Discriminator Provenance Matrix

Exhaustive AST scanning and text search across the production codebase evaluate every candidate discriminator:

| Candidate Discriminator | Production Creator Module & Lines | Creation Path | Mandatory Enforcement | Stored in `config_payload`? | Test Fixture Source | Classification Verdict |
|---|---|---|---|---|---|---|
| `"HARNESS_BASELINE"` | `baseline_service.py` L386–415 | Service `create_candidate_baseline` | Enforced by canonical hasher & schema | **Yes** (mandatory) | Multiple unit tests | **`PROVEN_EXPLICIT_BASELINE`** |
| `"RUNTIME_TOOLCHAIN"` | **None** (Absent from all files) | N/A | None | No | None | **`NON_BASELINE_IDENTITY_UNPROVEN`** |
| `"PHP_RUNTIME_CONFIG"` | **None** in production (`scanner.py` L688 omits ctype) | Direct model creation in tests only | None in production | No (only in tests) | `test_phase_h2_5_...` L578 | **`NON_BASELINE_IDENTITY_UNPROVEN`** |
| `"ENV_CONFIG"` | **None** (`env_extractor.py` only extracts evidence) | N/A | None | No | None | **`NON_BASELINE_IDENTITY_UNPROVEN`** |
| `"DATABASE_CONFIG"` | **None** (`db_extractor.py` only extracts evidence) | N/A | None | No | None | **`NON_BASELINE_IDENTITY_UNPROVEN`** |
| `"INFRASTRUCTURE_CONFIG"`| **None** (`manager.py` L577 returns dict in-memory) | N/A | None | No | None | **`NON_BASELINE_IDENTITY_UNPROVEN`** |

### Crucial Findings:
1. **Zero Production Non-Baseline Discriminators:** In the existing production codebase, **no module emits a persisted non-baseline `config_type` discriminator**.
2. **Scanner Omission:** `scanner.py` (L684–695) initializes PHP toolchains with `{"toolchain_binary_path": ..., "framework": "Laravel", "read_only_git": True}` without setting any `config_type` key.
3. **Generic Creator Permissiveness:** `manager.py:create_config_revision()` accepts unconstrained user dictionaries from API endpoint `/resources/{resource_id}/configs` without enforcing a type registry.
4. **Extractors are NOT Creators:** Extractors (`env_extractor.py`, `db_extractor.py`) inspect external files and schemas to produce evidence payloads for baselines; they never create `ResourceConfig` rows.
5. **Prefix Matching Prohibited:** Prefix matching (`RUNTIME_*`, `ENV_*`) is strictly rejected because no source-level namespace registry exists.

---

## 4. Reconciliation B — Type-Safe `config_type` Normalization Truth Table

The OCC classifier enforces strict type-safety and zero implicit coercion:

| Raw `config_type` State | Diagnostic Classification | Identity Category | Promotion Eligibility | Error Code Raised | Mutation Allowed? |
|---|---|---|---|---|---|
| Key absent (`"config_type" not in d`) | `KEY_ABSENT` | `UNCLASSIFIED_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | **Strictly ZERO** |
| Explicit `None` (`{"config_type": None}`) | `EXPLICIT_NULL` | `UNCLASSIFIED_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | **Strictly ZERO** |
| Empty string `""` | `EMPTY_STRING` | `UNCLASSIFIED_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | **Strictly ZERO** |
| Whitespace-only string `"   "` | `WHITESPACE_ONLY` | `UNCLASSIFIED_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | **Strictly ZERO** |
| Matches H1 heuristic (`ctype is None`, 64-hex, summary, rev 1..2) | `HEURISTIC_H1_MATCH` | `AMBIGUOUS_LEGACY_CANDIDATE` | **Blocked** (Fail Closed) | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | **Strictly ZERO** |
| Exact `"HARNESS_BASELINE"` | `EXACT_BASELINE` | `EXPLICIT_HARNESS_BASELINE` | **Eligible** (Subject to CAS) | None (Proceeds to CAS) | Deactivated if superseded |
| Unnormalized `" HARNESS_BASELINE "` | `WHITESPACE_MUTATED` | `UNKNOWN_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | **Strictly ZERO** |
| Lowercase `"harness_baseline"` | `CASE_MUTATED` | `UNKNOWN_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | **Strictly ZERO** |
| Unknown string `"CUSTOM_PROPRIETARY"` | `UNKNOWN_STRING` | `UNKNOWN_IDENTITY` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | **Strictly ZERO** |
| Integer `123` | `INVALID_TYPE_INTEGER` | `INVALID_IDENTITY_TYPE` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE` | **Strictly ZERO** |
| Boolean `True` / `False` | `INVALID_TYPE_BOOLEAN` | `INVALID_IDENTITY_TYPE` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE` | **Strictly ZERO** |
| List `["RUNTIME"]` | `INVALID_TYPE_LIST` | `INVALID_IDENTITY_TYPE` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE` | **Strictly ZERO** |
| Dictionary `{"type": "env"}` | `INVALID_TYPE_DICT` | `INVALID_IDENTITY_TYPE` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE` | **Strictly ZERO** |
| Non-dictionary payload (`payload == "bad"`) | `NON_DICT_PAYLOAD` | `MALFORMED_CONFIG` | **Blocked** (Fail Closed) | `E_ACTIVE_CONFIG_MALFORMED` | **Strictly ZERO** |

### Normalization Governance Rules:
1. **Zero Implicit Coercion:** Strings are never stripped, capitalized, or lowercased. An exact match on `"HARNESS_BASELINE"` is required.
2. **Non-String Isolation:** Any non-string value (int, bool, list, dict) triggers `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE` (HTTP 409).
3. **Fail-Closed Default:** Missing, null, empty, or whitespace-only discriminators evaluate to `UNCLASSIFIED_IDENTITY` and fail closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` (HTTP 409).

---

## 5. Reconciliation C — Exact Proven Non-Baseline Allowlist

Based on exhaustive source evidence:

$$\mathbf{PROVEN\_EXPLICIT\_NON\_BASELINE = \emptyset \quad (\text{Empty Set})}$$

| Tested Type | Source Evaluation | Final Invariant Category | Is it safe to exclude from baseline safety evaluation? |
|---|---|---|---|
| `"RUNTIME_TOOLCHAIN"` | Absent from all production modules | `NON_BASELINE_IDENTITY_UNPROVEN` | **NO.** Fails closed as `UNKNOWN_IDENTITY`. |
| `"PHP_RUNTIME_CONFIG"` | Exists only in test fixture line 578 | `NON_BASELINE_IDENTITY_UNPROVEN` | **NO.** Fails closed as `UNKNOWN_IDENTITY`. |
| `"ENV_CONFIG"` | Absent from all production modules | `NON_BASELINE_IDENTITY_UNPROVEN` | **NO.** Fails closed as `UNKNOWN_IDENTITY`. |
| `"DATABASE_CONFIG"` | Absent from all production modules | `NON_BASELINE_IDENTITY_UNPROVEN` | **NO.** Fails closed as `UNKNOWN_IDENTITY`. |
| `"INFRASTRUCTURE_CONFIG"`| Absent from all production modules | `NON_BASELINE_IDENTITY_UNPROVEN` | **NO.** Fails closed as `UNKNOWN_IDENTITY`. |

### Architectural Consequence:
Until a dedicated configuration management phase implements explicit production creators that register and persist non-baseline types, **every active configuration on an anchor resource must either be an explicit verified `HARNESS_BASELINE` or promotion fails closed**. No automatic exclusion is granted on unproven assumptions.

---

## 6. Reconciliation D — Separate Legacy Migration Authorization Boundary

Legacy decommission and migration cannot be integrated into ordinary candidate promotion. It is an independent, high-risk governance ceremony requiring distinct authorization, target binding, and audit guarantees:

### D.1 Authorization Model
- **Authenticated Principal:** Authenticated operator bearer token (`sub: "local-operator"` or `"local-governance_officer"`).
- **Dedicated Permission:** In `ROLE_PERMISSIONS_CATALOG`, existing permissions (`baseline:promote`, `baseline:deactivate`, `baseline:candidate:create`) do not authorize legacy decommission. A proposed new permission is required:
  $$\text{PERMISSION\_BASELINE\_LEGACY\_DECOMMISSION} = \text{"baseline:legacy:decommission"}$$
  assigned strictly to `governance_officer` and `operator`. Adding this permission requires a dedicated operator authorization decision.
- **Explicit Operator Intent:** Decommissioning cannot be invoked implicitly by calling `/baseline/promote` or `/baseline/deactivate`. It requires a dedicated endpoint:
  `POST /workspaces/{workspace_id}/harness/baseline/legacy/decommission`

### D.2 Cryptographic Target Binding
The decommissioning request must supply an exact target binding contract:
```json
{
  "workspace_id": "3a4ecffb-f52a-496a-9f6e-01138c1f31f5",
  "anchor_resource_id": "7b0502bf-5b9f-4931-acb7-fe5a48f8538f",
  "legacy_config_id": "cfg-h1-rev2-uuid",
  "expected_revision_number": 2,
  "expected_snapshot_hash": "452fe81861053efc1e13a072049e29a99f1fa68c28ae2361fc37ef5805562085",
  "operator_acknowledgment": true,
  "decommission_reason": "Formal operator retirement of Phase H1 baseline prior to modern OCC promotion"
}
```
Under SQLite `BEGIN IMMEDIATE`, the target row is re-queried and validated against all 6 fields. If any field differs (e.g. revision shifted, hash altered, or row already deactivated), the transaction aborts with `E_LEGACY_MIGRATION_TARGET_STALE` (HTTP 409).

### D.3 Integrity Preservation Invariant
- The historical record's `config_payload` and `snapshot_hash` are **NEVER modified, rewritten, or relabeled**.
- ONLY `is_active = False` is set on the target record.
- The legacy hash is permanently preserved as historical evidence; it is never converted to CCBH-1.

### D.4 Primary Audit Atomicity & Rollback
- The decommission transaction writes an `AuditLog` of action `HARNESS_BASELINE_LEGACY_DECOMMISSIONED` within the **exact same SQLite write transaction**.
- **Mandatory Rollback on Audit Failure:** If the audit write fails or times out, **the entire transaction rolls back immediately**. Best-effort failure audit is strictly forbidden for the primary decommission audit event.
- If primary audit persistence fails, the legacy record remains `is_active = True`.

### D.5 Separation from Ordinary Promotion
- Normal `/baseline/promote` cannot decommission legacy state.
- Successful decommission does not promote a candidate; it merely leaves the anchor with zero active baselines.
- The operator then independently promotes a fresh modern candidate through `/baselines/promote`, which establishes its own modern CCBH-1 hash.

---

## 7. Reconciliation E — Error and Exception Mapping Matrix

| Error Code | Existing / Proposed | Exception Class | HTTP | Transaction Rollback? | Lifecycle Mutation | Audit Behavior |
|---|---|---|---|---|---|---|
| `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Proposed (D.2.3.9) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | Proposed (D.2.3.9) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`| Proposed (D.2.3.10) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE`| Proposed (D.2.3.11) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_CONFIG_MALFORMED` | Proposed (D.2.3.9) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_BASELINE_HASH_MUTATED` | Specified (D.2.3.2) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | Specified (D.2.3.2) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_BASELINE_SHIFTED` | Specified (D.2.3.1) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_BASELINE_APPEARED` | Specified (D.2.3.1) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_ACTIVE_BASELINE_DISAPPEARED` | Specified (D.2.3.1) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_LEGACY_MIGRATION_UNAUTHORIZED` | Proposed (D.2.3.11) | `HTTPException` | 403 | N/A (Pre-transaction) | Strictly ZERO | Security failure audit |
| `E_LEGACY_MIGRATION_TARGET_STALE` | Proposed (D.2.3.11) | `BaselineConflictError` | 409 | Mandatory Rollback | Strictly ZERO | Best-effort failure audit |
| `E_LEGACY_MIGRATION_AUDIT_FAILED` | Proposed (D.2.3.11) | `OperationalError` | 500 | Mandatory Rollback | Strictly ZERO | Primary audit aborts commit |

---

## 8. Reconciliation F — Provenance & Migration Test Specifications (OCC-PROV-01 to OCC-PROV-12)

*Status of all entries: `TEST_SPECIFICATION` (Unexecuted during Read-Only Phase)*

| Test ID | Test Objective | Injected Condition / Setup | Expected Outcome / Error Code | HTTP | Transaction & Mutation Set | Evidence Class |
|---|---|---|---|---|---|---|
| **OCC-PROV-01** | Production Baseline Creator Provenance | Valid candidate emitted by `baseline_service.py` L386 | Verified `EXPLICIT_HARNESS_BASELINE`; normal CAS | 200 | Candidate promoted; CCBH-1 bound | `TEST_SPECIFICATION` |
| **OCC-PROV-02** | Test Fixture without Production Creator | Seed `PHP_RUNTIME_CONFIG` (from test L578) as active | Classified as `UNKNOWN_IDENTITY`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-PROV-03** | Extractor without Model Persistence | Extractors read env/db; assert no ResourceConfig row | Evaluated as unpersisted metadata; no immunity | N/A | Extractor outputs evidence only; 0 config rows | `TEST_SPECIFICATION` |
| **OCC-PROV-04** | Generic Creator Omits Discriminator | `manager.py:create_config_revision` seeds dict | Classified as `UNCLASSIFIED_IDENTITY`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-05** | Missing `config_type` Key | Active payload dict lacks `config_type` key | Classified as `UNCLASSIFIED_IDENTITY`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-06** | Explicit Null `config_type` | Active payload dict has `"config_type": null` | Classified as `UNCLASSIFIED_IDENTITY`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-07** | Empty & Whitespace Discriminator | Active payload has `"config_type": "   "` | Classified as `UNCLASSIFIED_IDENTITY`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-08** | Unknown Non-Empty Discriminator | Active payload has `"config_type": "CUSTOM_FOO"` | Classified as `UNKNOWN_IDENTITY`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-09** | Non-String Discriminator Types | Active payload has `"config_type": 123` or `True` | Classified as `INVALID_IDENTITY_TYPE`; fail closed | 409 | `E_ACTIVE_CONFIG_IDENTITY_INVALID_TYPE`; 0 mut | `TEST_SPECIFICATION` |
| **OCC-PROV-10** | Legacy Migration Target Stale Conflict | Target revision/hash changed before decommission | Fails closed with stale conflict; transaction aborts | 409 | `E_LEGACY_MIGRATION_TARGET_STALE`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-PROV-11** | Primary Migration Audit Persistence Fails | Injected DB error during primary migration AuditLog | Transaction rolls back; target stays `is_active=True` | 500 | `E_LEGACY_MIGRATION_AUDIT_FAILED`; 0 mutations | `TEST_SPECIFICATION` |
| **OCC-PROV-12** | Normal Promotion Cannot Decommission | Attempt `/baselines/promote` on ambiguous legacy row | Fails closed with ambiguity error; legacy untouched | 409 | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`; 0 mut | `TEST_SPECIFICATION` |

---

## 9. Reconciliation G — Comprehensive Inventory Accounting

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
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ COMBINED PROPOSED OCC INVENTORY TOTAL                             │ 106 Entries │
└───────────────────────────────────────────────────────────────────┴─────────────┘
                             57 + 5 + 2 = 64
                             64 + 15 + 15 + 12 = 106
```

All 106 entries have unique, non-overlapping identifiers and are classified with explicit evidence classes (`TEST_SPECIFICATION` for unit/multi-process cases, `POLICY_ASSERTION` for binding architectural rules).

---

## 10. Remaining Implementation Risks and Assumptions

1. **Production Non-Baseline Creator Gap:** Because `scanner.py` and `manager.py` currently omit `config_type`, any existing runtime configuration in an active database is unclassified. Promoting a first baseline on an anchor bearing an unclassified runtime config will fail closed until that runtime configuration is assigned an explicit, proven discriminator.
2. **Dedicated Migration Ceremony Implementation:** Retiring `anyar-retail-daily-app` Revision 2 requires implementing the dedicated `POST .../legacy/decommission` endpoint and adding `baseline:legacy:decommission` to `ROLE_PERMISSIONS_CATALOG`. This is a prerequisite before a modern baseline can be promoted in that workspace.
3. **Four-File Implementation Scope:** Production OCC remediation remains strictly locked to the 4 approved files:
   1. `backend/app/domains/governance/baseline_service.py`
   2. `backend/app/domains/governance/baseline_schemas.py`
   3. `backend/app/api/v1/router.py`
   4. `backend/tests/test_phase_h2_5_occ_remediation.py`

---

## 11. Final Gate Decision

### **Gate Recommendation: `PROVENANCE & LEGACY MIGRATION CONTRACT LOCKED — IMPLEMENTATION SPECIFICATION READY`**

**Grounds for Final Gate Lock:**
- **Discriminator Provenance Proven:** Proved that no production non-baseline creators currently exist; `PROVEN_EXPLICIT_NON_BASELINE` is acknowledged as empty ($\emptyset$), preventing unearned immunity.
- **Normalization Truth Table Complete:** All 14 raw states (missing, null, empty, whitespace, unknown, non-string, malformed) are deterministically routed to fail-closed categories.
- **Legacy Decommission Boundary Sealed:** Decommissioning is completely separated from promotion; target binding, primary audit atomicity, and rollback are architecturally guaranteed.
- **Inventory Arithmetic Verified:** Exactly $64 \text{ (Ratified)} + 15 \text{ (D.2.3.9)} + 15 \text{ (D.2.3.10)} + 12 \text{ (D.2.3.11)} = 106$ total entries.

**Implementation Authorization:** Strictly **NOT GRANTED**.  
**Legacy Migration Authorization:** Strictly **NOT GRANTED**.  
**Phase H2.5-D.3:** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
