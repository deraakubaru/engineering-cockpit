# Phase H2.5-D.2.3.10 — Unclassified Identity Fail-Closed & Legacy Migration Boundary Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.10  
**Mode:** STRICT READ-ONLY IDENTITY & MIGRATION CONTRACT RECONCILIATION  
**Predecessors:** H2.5-D.2 through H2.5-D.2.3.9  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND FINAL IDENTITY RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Safety Boundary & Git Preservation Evidence

Direct inspection immediately prior to report compilation confirms:
- **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Strictly unmodified).
- **Working Tree State:** All 11 pre-existing modified tracked files from predecessor phases and all untracked artifacts remain completely undisturbed (`git status --short` verified).
- **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never opened, queried, or modified (0 queries, 0 transactions executed).
- **Strict Read-Only Execution:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified during Phase H2.5-D.2.3.10.

---

## 2. Inspected Source Files & Locations

1. `backend/app/domains/discovery/scanner.py` ([scanner.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/discovery/scanner.py#L675-L695)): Inspection of initial `ResourceConfig` initialization for PHP toolchains; confirmed absence of `config_type` discriminator.
2. `backend/app/domains/runtime/manager.py` ([manager.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/runtime/manager.py#L586-L625)): Generic `create_config_revision()` implementation; verified that callers supply arbitrary dictionaries without mandatory `config_type`.
3. `backend/app/api/v1/router.py` ([router.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L195-L200) & [L2375-L2398](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2375-L2398)): `ConfigRevisionCreateRequest` schema accepting unconstrained `config_payload: dict[str, Any]`.
4. `backend/app/domains/governance/harness_mapper.py` ([harness_mapper.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/harness_mapper.py#L460-L483)): Historical Phase H1 candidate creation, payload shape, and absence of `config_type`.
5. `backend/app/domains/governance/baseline_service.py` ([baseline_service.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L82-L154)): Legacy predicate definition and active queries.
6. `backend/tests/test_phase_h2_5_baseline_lifecycle.py` ([test_phase_h2_5_baseline_lifecycle.py](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/tests/test_phase_h2_5_baseline_lifecycle.py#L540-L580)): Legacy H1 fixtures and `PHP_RUNTIME_CONFIG` test fixtures.

---

## 3. Required Six-Category Identity Taxonomy

The unsupported `UNCLASSIFIED_NON_BASELINE` category from D.2.3.9 is completely eliminated and replaced by an airtight, fail-closed identity taxonomy consisting of six mutually exclusive outcomes:

```
                                      Active ResourceConfig
                                                 │
                        ┌────────────────────────┴────────────────────────┐
                        ▼                                                 ▼
               isinstance(dict)                                    Not a dictionary
                        │                                                 │
                        │                                                 ▼
                        │                                       F. MALFORMED_CONFIG
                        │                                     (HTTP 409 Fail Closed)
                        │
         ┌──────────────┴───────────────────────────────────────────────────────┐
         ▼                                                                      ▼
config_type is NOT None                                                config_type is None/Empty
         │                                                                      │
         ├── ctype == "HARNESS_BASELINE"                                        ├── Matches Legacy H1 Heuristic
         │     ▼                                                                │     ▼
         │   A. EXPLICIT_HARNESS_BASELINE                                       │   B. AMBIGUOUS_LEGACY_CANDIDATE
         │   (Only Verified Active Baseline)                                    │   (HTTP 409 Fail Closed)
         │                                                                      │
         ├── ctype in KNOWN_NON_BASELINE_TYPES                                  └── Does NOT match H1 Heuristic
         │     ▼                                                                      ▼
         │   C. EXPLICIT_NON_BASELINE                                           E. UNCLASSIFIED_IDENTITY
         │   (Excluded from Baseline CAS; Kept Active)                          (HTTP 409 Fail Closed)
         │
         └── ctype is Unrecognized String
               ▼
             D. UNKNOWN_IDENTITY
          (HTTP 409 Fail Closed)
```

### Detailed Taxonomy Specifications:
1. **`EXPLICIT_HARNESS_BASELINE` (Category A):**
   - Explicit `config_type == "HARNESS_BASELINE"`, schema version `"1.0.0"`, valid modern CCBH-1 recomputed hash, matching workspace and anchor resource.
   - Only this category participates in active baseline cardinality ($|\mathcal{B}_{\text{active}}| \in \{0, 1\}$), identity CAS, and supersession.
   - A corrupt explicit baseline fails closed (`E_ACTIVE_BASELINE_HASH_MUTATED`); it is never silently reclassified.
2. **`AMBIGUOUS_LEGACY_CANDIDATE` (Category B):**
   - Structural resemblance to historical H1 baseline (64-char hex `snapshot_hash`, `summary` dict, `status` in candidate/validated, rev 1..2, missing `config_type`).
   - Heuristic only; never granted baseline authority, never counted in confirmed baseline cardinality, never mutated or superseded.
   - Presence on target anchor halts promotion: `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` (HTTP 409).
3. **`EXPLICIT_NON_BASELINE` (Category C):**
   - Positively identified via source-grounded non-baseline discriminator (`"RUNTIME_TOOLCHAIN"`, `"PHP_RUNTIME_CONFIG"`, `"ENV_CONFIG"`, `"DATABASE_CONFIG"`, `"INFRASTRUCTURE_CONFIG"`).
   - Excluded from baseline cardinality, CAS, and supersession; remains active and unchanged.
   - Does not block first-baseline promotion.
4. **`UNKNOWN_IDENTITY` (Category D):**
   - Non-empty `config_type` that is unrecognized by the source registry.
   - Fails closed: `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` (HTTP 409).
5. **`UNCLASSIFIED_IDENTITY` (Category E — Defensible Fail-Closed Category):**
   - Valid dictionary payload with absent, null, empty, or unclassified identity metadata that does not satisfy the legacy H1 heuristic.
   - **Governing Invariant:** It is not proven to be a baseline, and it is **not proven to be a non-baseline**. It must not gain non-baseline immunity from absence of resemblance.
   - Fails closed: `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` (HTTP 409). Never mutated, never superseded, never silently ignored.
6. **`MALFORMED_CONFIG` (Category F):**
   - Non-dictionary or corrupted persisted structure. Fails closed: `E_ACTIVE_CONFIG_MALFORMED` (HTTP 409).

---

## 4. Reconciliation A — Source-Grounded Explicit Non-Baseline Allowlist

Inspection of all creation paths across the backend establishes the concrete boundaries of configuration persistence:

| Configuration Discriminator | Emitting Source Module | Payload Contract / Purpose | Discriminator Persisted Consistently? |
|---|---|---|---|
| `"HARNESS_BASELINE"` | `baseline_service.py` L386 | Modern baseline with CCBH-1 hash, canonical components, acceptances | Yes, mandatory in modern H2.5 baseline schema. |
| `"PHP_RUNTIME_CONFIG"` | `test_phase_h2_5_baseline_lifecycle.py` L575 | PHP toolchain runtime resolution (php_version, binary path) | Yes, explicitly tagged in Domain G runtime specifications. |
| `"RUNTIME_TOOLCHAIN"` | `baseline_service.py` L98, test fixtures | Toolchain binary resolution (Laragon/system PHP, Composer) | Yes, when created via modern toolchain manager. |
| `"ENV_CONFIG"` | `extractors/env_extractor.py`, test fixtures | Declared environment configuration (.env.sandbox bindings) | Yes, when emitted by modern environment manager. |
| `"DATABASE_CONFIG"` | `extractors/db_extractor.py`, test fixtures | Database connection and schema discovery configuration | Yes, when emitted by modern database manager. |
| `"INFRASTRUCTURE_CONFIG"`| `runtime/manager.py` L577, test fixtures | Sandbox infrastructure bindings (ports, gateway, redis, mysql) | Yes, when emitted by modern runtime health manager. |
| *Missing / Null `config_type`* | `scanner.py` L684, `manager.py` L609 | Laragon auto-discovery or generic `create_config_revision()` | **Omitted.** Payload has no `config_type` key. |

### Source-Grounded Invariant Rules:
1. **Source-Grounded Non-Baseline Allowlist:**
   $$\text{KNOWN\_NON\_BASELINE\_TYPES} = \{\text{"RUNTIME\_TOOLCHAIN"}, \text{"PHP\_RUNTIME\_CONFIG"}, \text{"ENV\_CONFIG"}, \text{"DATABASE\_CONFIG"}, \text{"INFRASTRUCTURE\_CONFIG"}\}$$
   alongside strings beginning with approved prefixes `RUNTIME_` or `ENV_`.
2. **Generic Creators Omit Types:** Both `scanner.py` (L684) and `manager.py` (`create_config_revision()`, L609) allow creating `ResourceConfig` records where `config_type` is absent.
3. **Absence Does Not Imply Immunity:** An ordinary generic payload lacking `config_type` cannot be proven unrelated to the baseline lifecycle. Therefore, **no generic unclassified payload may be treated as non-baseline**. It must be routed to `UNCLASSIFIED_IDENTITY` and fail closed.

---

## 5. Reconciliation B — Legacy Heuristic Limitations & Adversarial Evaluation

Evaluating the structural components of the legacy H1 heuristic against arbitrary creation paths demonstrates why it is strictly an advisory heuristic:

| Adversarial Injected Condition | Evaluated by Heuristic | Resulting Classification | Rationale & Safety Boundary |
|---|---|---|---|
| Generic creator emits `status="CANDIDATE"` only | Missing 64-hex hash and summary | `UNCLASSIFIED_IDENTITY` | Fails closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`. |
| Generic creator emits 64-hex `snapshot_hash` only | Missing summary dict | `UNCLASSIFIED_IDENTITY` | Fails closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`. |
| Generic creator emits `summary={}` only | Missing 64-hex hash | `UNCLASSIFIED_IDENTITY` | Fails closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`. |
| Generic creator emits status, hash, and summary with Rev 1 | Satisfies structural shape | `AMBIGUOUS_LEGACY_CANDIDATE` | **Fails closed with `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`**. Zero mutation. |
| Generic creator emits status, hash, and summary with Rev 5 | Revision $\ge 3$ | `UNCLASSIFIED_IDENTITY` | Fails closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`. |
| Incomplete H1 historical payload (e.g. summary corrupted) | Fails summary dict assert | `UNCLASSIFIED_IDENTITY` | Fails closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`. |
| Corrupt H1 historical payload (snapshot_hash not 64-hex) | Fails hash format assert | `UNCLASSIFIED_IDENTITY` | Fails closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`. |

### Final Exclusivity Verdict:
The legacy H1 detection predicate is **high-confidence structural evidence only; it is not cryptographic attestation**. The heuristic detects records requiring conservative handling. It must never establish verified legacy baseline authority or authorize supersession.

---

## 6. Reconciliation C — Phase 1 / Phase 3 Fail-Closed Symmetry

Both Phase 1 (`validate_candidate_baseline`) and Phase 3 (`promote_candidate_baseline` under `BEGIN IMMEDIATE`) apply the identical sequential classification:

```
[Query ALL active ResourceConfig rows for (workspace_id, anchor_resource_id)]
                                     │
   1. Validate payload dictionary structure
      ├── Any non-dict row -> FAIL CLOSED: E_ACTIVE_CONFIG_MALFORMED (HTTP 409)
                                     │
   2. Partition active rows into discrete sets:
      ├── explicit_baselines    = [c for c in rows if c.ctype == "HARNESS_BASELINE"]
      ├── explicit_non_baselines= [c for c in rows if c.ctype in KNOWN_NON_BASELINE_TYPES]
      ├── ambiguous_legacies    = [c for c in rows if c.ctype is None and matches_legacy_heuristic(c)]
      ├── unknown_identities    = [c for c in rows if c.ctype is not None and c.ctype not in KNOWN]
      └── unclassified_configs  = [c for c in rows if c.ctype is None and not matches_legacy_heuristic(c)]
                                     │
   3. Fail-Closed Ambiguity & Identity Gates:
      ├── If ambiguous_legacies:  FAIL CLOSED -> E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS (HTTP 409)
      ├── If unknown_identities:  FAIL CLOSED -> E_ACTIVE_CONFIG_IDENTITY_UNKNOWN (HTTP 409)
      └── If unclassified_configs:FAIL CLOSED -> E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED (HTTP 409)
                                     │
   4. Enforce Cardinality on explicit_baselines ONLY:
      ├── len(explicit_baselines) > 1 -> FAIL CLOSED -> E_ACTIVE_BASELINE_CARDINALITY_VIOLATION (HTTP 409)
      └── current_active = explicit_baselines[0] if explicit_baselines else None
                                     │
   5. Identity CAS:
      ├── Phase 1: Records current_active identity in ValidationSnapshot
      └── Phase 3: Compares current_active against snapshot under exclusive write reservation
```

### Invariant Proofs:
- **Zero Silent Ignoring:** No unclassified or unknown record is silently skipped.
- **Zero Unearned Promotion:** No ambiguous legacy candidate is promoted to verified baseline.
- **Zero Cardinality Corruption:** Explicit non-baselines are completely excluded from baseline cardinality.
- **Zero Mutation:** Ambiguous, unknown, unclassified, and malformed records are never mutated or superseded.

---

## 7. Reconciliation D — First-Baseline Eligibility Matrix

First-baseline promotion is permitted if and only if **all unresolved active identities affecting the anchor are absent**:

| Active Configuration Set for Anchor | First-Baseline Eligibility | Authoritative Governance Rationale |
|---|---|---|
| Zero active configurations in database | **Eligible** | Zero active configurations; no identity ambiguity exists. |
| Only proven explicit non-baselines (`PHP_RUNTIME_CONFIG`, etc.) | **Eligible** | Positive non-baseline identity established; safe from cardinality. |
| One ambiguous legacy candidate present | **BLOCKED** | Potential active legacy baseline; fails closed (`E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`). |
| One unclassified generic configuration present | **BLOCKED** | Identity unestablished; fails closed (`E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`). |
| One unknown configuration type present | **BLOCKED** | Unsupported type; fails closed (`E_ACTIVE_CONFIG_IDENTITY_UNKNOWN`). |
| One malformed configuration payload present | **BLOCKED** | Corrupt data; fails closed (`E_ACTIVE_CONFIG_MALFORMED`). |
| Multiple explicit modern baselines present | **BLOCKED** | Cardinality violation; fails closed (`E_ACTIVE_BASELINE_CARDINALITY_VIOLATION`). |
| One valid explicit modern baseline present | **Not First Baseline** | Normal CAS and promotion; supersedes existing verified baseline. |
| Valid modern baseline + explicit non-baselines | **Not First Baseline** | Normal CAS; supersedes only verified baseline; non-baselines stay active. |

---

## 8. Reconciliation E — Legacy Migration Boundary

Historical H1 snapshot hashes cannot be reproduced because their normalized hash preimage was transient and not persisted (`harness_mapper.py` lines 350–375). Overwriting an H1 record with a modern CCBH-1 hash would corrupt audit history.

### Option 1 — Fresh Recapture (Independent Promotion)
- **Workflow:** Run a fresh evidence capture $\implies$ construct a new modern candidate $\implies$ compute canonical modern CCBH-1 hash $\implies$ validate and promote through atomic OCC.
- **Why Option 1 Alone is Insufficient:** If the legacy H1 baseline is currently `is_active == True` in the database, the OCC engine halts with `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` because the engine refuses to mutate or supersede an ambiguous record. Option 1 cannot promote while an ambiguous record remains active.

### Option 2 — Explicit Legacy Migration Ceremony (Required Governance Path)
To transition an anchor from a legacy H1 baseline to a modern baseline without rewriting history:
1. **Operator Authorization:** Explicit operator authentication with confirmed governance role.
2. **Decommissioning Historical Record:** The active legacy H1 record is explicitly transitioned to `is_active = False` via an audited decommissioning transaction.
3. **Preservation of Historical Integrity:** The legacy `snapshot_hash` is **never rewritten or relabeled as CCBH-1**. The legacy payload remains permanently frozen in `ResourceConfig` as historical evidence.
4. **Audit Trail:** An `AuditLog` of action `HARNESS_BASELINE_LEGACY_MIGRATED` is recorded, linking the retired legacy baseline ID and hash to the migration event.
5. **Fresh Modern Promotion:** With zero active baselines remaining on the anchor, the fresh modern candidate (Option 1) is promoted as the active baseline with its own independent CCBH-1 hash.

---

## 9. Reconciliation F — Adversarial Identity Test Specifications (OCC-UID-01 to OCC-UID-15)

*Status of all entries: `TEST_SPECIFICATION` (Unexecuted during Read-Only Phase)*

| Test ID | Seeded Active Record Shape | Classification | First-Baseline Eligibility | Expected Code | HTTP | Expected Mutation Set | Evidence Class |
|---|---|---|---|---|---|---|---|
| **OCC-UID-01** | Missing `config_type`, generic dict (`{"foo": 1}`) | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-02** | `config_type=None`, generic dict (`{"port": 80}`) | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-03** | `config_type=""` (empty string) | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-04** | `config_type="CUSTOM_PROPRIETARY"` | `UNKNOWN_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-05** | `config_type="PHP_RUNTIME_CONFIG"` | `EXPLICIT_NON_BASELINE` | **Eligible** | *Success* (Candidate Promoted) | 200 | Candidate activated; Toolchain active | `TEST_SPECIFICATION` |
| **OCC-UID-06** | `config_type="ENV_CONFIG"` | `EXPLICIT_NON_BASELINE` | **Eligible** | *Success* (Candidate Promoted) | 200 | Candidate activated; Env config active | `TEST_SPECIFICATION` |
| **OCC-UID-07** | Generic creator emits `status="CANDIDATE"` only | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-08** | Generic creator emits 64-hex `snapshot_hash` only | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-09** | Generic creator emits `summary={}` only | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-10** | Generic creator emits status, hash, summary (Rev 1)| `AMBIGUOUS_LEGACY_CANDIDATE` | Blocked | `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-11** | Incomplete H1 historical payload (no summary) | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-12** | Corrupted JSON payload (`config_payload="bad"`) | `MALFORMED_CONFIG` | Blocked | `E_ACTIVE_CONFIG_MALFORMED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-13** | First-baseline attempt + unclassified active row | `UNCLASSIFIED_IDENTITY` | Blocked | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** | `TEST_SPECIFICATION` |
| **OCC-UID-14** | Phase 1 clean; Phase 3 sees unclassified row | Unclassified in Phase 3 | Blocked | Fail closed in Phase 3: `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` | 409 | **Zero mutations** (Rollback) | `TEST_SPECIFICATION` |
| **OCC-UID-15** | Post-promotion DB inspection: non-baselines | Explicit non-baselines | N/A | *Success* | 200 | Non-baselines remain active & untouched | `TEST_SPECIFICATION` |

---

## 10. Reconciliation G — Exact OCC Inventory Arithmetic

The inventory preserves the 64 ratified entries from D.2.3.8 and the 15 D.2.3.9 identity specifications, adding the 15 unclassified identity specifications (`OCC-UID-01` through `OCC-UID-15`):

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ COMPREHENSIVE OCC INVENTORY ARITHMETIC                                          │
├───────────────────────────────────────────────────────────────────┬─────────────┤
│ 1. Ratified Single-Process Unit Test Specifications (Class 1)     │ 57 Tests    │
│ 2. Ratified Multi-Process Specification Contracts (Class 2)       │ 5 Contracts │
│ 3. Ratified Policy & Architecture Assertions (Class 3)            │ 2 Assertions│
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ RATIFIED OCC BASELINE INVENTORY SUB-TOTAL                         │ 64 Entries  │
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ 4. D.2.3.9 Proposed Identity Extension (OCC-ID-01 .. OCC-ID-15)   │ 15 Tests    │
│ 5. D.2.3.10 Proposed Unclassified Identity (OCC-UID-01 .. 15)     │ 15 Tests    │
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ COMBINED PROPOSED OCC INVENTORY TOTAL                             │ 94 Entries  │
└───────────────────────────────────────────────────────────────────┴─────────────┘
                               57 + 5 + 2 = 64
                               64 + 15 + 15 = 94
```

---

## 11. Reconciliation H — Exact Error Taxonomy & Exception Mapping

| Proposed / Specified Error Code | Trigger Condition | Exception Class | HTTP | Lifecycle Mutation | Audit Attempted | Implementation Status |
|---|---|---|---|---|---|---|
| `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS` | Active config satisfies legacy H1 structural heuristic | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Proposed (D.2.3.9) |
| `E_ACTIVE_CONFIG_IDENTITY_UNKNOWN` | Active config has unrecognized `config_type` | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Proposed (D.2.3.9) |
| `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED`| Active config has missing/null/empty `config_type` & no heuristic | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Proposed (D.2.3.10) |
| `E_ACTIVE_CONFIG_MALFORMED` | Active config has non-dict or corrupt `config_payload` | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Proposed (D.2.3.9) |
| `E_ACTIVE_BASELINE_HASH_MUTATED` | Modern active baseline stored hash $\neq$ recomputed CCBH-1 | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Specified (D.2.3.2) |
| `E_ACTIVE_BASELINE_CARDINALITY_VIOLATION` | More than 1 explicit `HARNESS_BASELINE` is active | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Specified (D.2.3.2) |
| `E_ACTIVE_BASELINE_SHIFTED` | Active baseline ID/revision shifted post-Phase 1 | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Specified (D.2.3.1) |
| `E_ACTIVE_BASELINE_APPEARED` | Active baseline appeared when snapshot recorded 0 active | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Specified (D.2.3.1) |
| `E_ACTIVE_BASELINE_DISAPPEARED` | Expected active baseline was deleted/deactivated | `BaselineConflictError` | 409 | Guaranteed ZERO | Yes | Specified (D.2.3.1) |

---

## 12. Remaining Implementation Risks and Assumptions

1. **Active Legacy Workspace Migration:** In workspaces anchored to an active legacy H1 baseline (`anyar-retail-daily-app` Revision 2), candidate promotion is safely blocked with `E_ACTIVE_BASELINE_IDENTITY_AMBIGUOUS`. Promoting a candidate in such a workspace strictly requires executing an authorized Option 2 legacy migration ceremony to retire Revision 2 before candidate promotion.
2. **Four-File Implementation Scope:** Implementation remains strictly restricted to the 4 approved files:
   1. `backend/app/domains/governance/baseline_service.py`
   2. `backend/app/domains/governance/baseline_schemas.py`
   3. `backend/app/api/v1/router.py`
   4. `backend/tests/test_phase_h2_5_occ_remediation.py`

---

## 13. Final Gate Decision

### **Gate Recommendation: `IDENTITY & MIGRATION CONTRACT LOCKED — IMPLEMENTATION SPECIFICATION READY`**

**Grounds for Final Gate Lock:**
- **Unclassified Identity Fail-Closed:** The unsupported `UNCLASSIFIED_NON_BASELINE` category is eliminated; all unclassified records fail closed with `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` (HTTP 409).
- **Source-Grounded Allowlist:** Explicit non-baselines are strictly restricted to proven types (`KNOWN_NON_BASELINE_TYPES`).
- **Migration Boundary Sealed:** Historical H1 hashes are permanently protected; fresh recaptures (Option 1) and explicit decommissioning ceremonies (Option 2) are formally delineated.
- **Inventory Arithmetic Verified:** $64 \text{ (Ratified)} + 15 \text{ (D.2.3.9)} + 15 \text{ (D.2.3.10)} = 94$ total unique entries.

**Implementation Authorization:** Strictly **NOT GRANTED**.  
**Phase H2.5-D.3:** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
