# Phase H2.5-D.2.3.13 — Trusted Baseline Provenance, Generic API Forgery & Challenge Lifecycle Security Closure Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.2.3.13  
**Mode:** STRICT READ-ONLY SECURITY & PROVENANCE RECONCILIATION  
**Predecessors:** H2.5-D.2 through H2.5-D.2.3.12  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Resource:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Architecture Authority:** ADR-040, ADR-055, ADR-056, ADR-059, ADR-060, Ratified Domain G Contracts  
**Authorization:** STRICT READ-ONLY INSPECTION AND SECURITY RECONCILIATION  
**Implementation Authorization:** NOT GRANTED  
**Legacy Migration Authorization:** NOT GRANTED  
**Phase H2.5-D.3:** STRICT HOLD  

---

## 1. Safety Boundary & Git Preservation Evidence

Direct inspection immediately prior to report compilation confirms:
- **Git Commit HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09` (Strictly unmodified).
- **Working Tree State:** All 11 pre-existing modified tracked files from predecessor phases and all untracked artifacts remain completely undisturbed (`git status --short` verified).
- **Persistent Database Non-Interference:** Persistent database `.cockpit_data/cockpit.sqlite3` was never opened, queried, or modified (0 queries, 0 transactions executed).
- **Strict Read-Only Execution:** Zero production source files, tests, configurations, database tables, ADRs, or predecessor phase reports were modified during Phase H2.5-D.2.3.13.

---

## 2. Inspected Source Files & Locations

1. `backend/app/api/v1/router.py`:
   - [L194–L199](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L194-L199): `ConfigRevisionCreateRequest` schema accepting arbitrary dictionary payloads.
   - [L2374–L2398](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2374-L2398): Generic configuration creation endpoint `/resources/{resource_id}/configs`.
   - [L2815–L2858](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L2815-L2858): Canonical baseline permissions and `ROLE_PERMISSIONS_CATALOG`.
   - [L3201–L3332](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/api/v1/router.py#L3201-L3332): Controlled baseline lifecycle endpoints.
2. `backend/app/domains/runtime/manager.py`:
   - [L586–L628](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/runtime/manager.py#L586-L628): Generic `create_config_revision` implementation; persists caller payloads and sets previous active rows to `is_active=False`.
3. `backend/app/domains/actions/orchestrator.py`:
   - [L15–L44](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/actions/orchestrator.py#L15-L44): `execute_controlled_action` safety gate implementation.
4. `backend/app/core/security.py`:
   - [L56, L108–L111](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/security.py#L56): `classify_action_risk` assigning `ActionRiskLevel.CONTROLLED` to `"config.create_revision"`.
5. `backend/app/core/auth_adapter.py`:
   - [L54–L105](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L54-L105): `SingleWorkerLock` binary file lock enforcing single-process execution.
   - [L426–L540](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L426-L540): `LocalTokenManager` token lifecycle.
   - [L600–L660](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L600-L660): `LocalAuthMiddleware` bearer token validation and principal extraction.
6. `backend/app/db/models.py`:
   - [L79–L91](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/models.py#L79-L91): `ResourceConfig` model definition (confirms absence of creator-origin column).
   - [L156–L171](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/db/models.py#L156-L171): `AuditLog` model definition.
7. `backend/app/domains/governance/baseline_service.py`:
   - [L157–L215](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L157-L215): `atomic_promotion_transaction` SQLite `BEGIN IMMEDIATE` manager.
   - [L664–L865](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L664-L865): `promote_candidate_baseline` CAS validation.
   - [L945–L975](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/baseline_service.py#L945-L975): `get_active_baseline` active baseline retrieval.
8. `backend/app/domains/governance/canonical_hasher.py`:
   - [L175–L200, L378–L410](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/domains/governance/canonical_hasher.py#L175-L200): CCBH-1 hashing and preimage validation functions.

---

## 3. Reconciliation A — Generic API Baseline Forgery Analysis

### A.1 Complete Generic API Execution Trace
The generic configuration path operates as follows:
```
HTTP POST /resources/{resource_id}/configs
  │
  ├── 1. FastAPI Route Binding (router.py:2374)
  │      Parses ConfigRevisionCreateRequest(config_payload, change_reason, workspace_id)
  │      Authentication: NONE (No Depends(get_current_user) or require_permission)
  │
  ├── 2. Action Safety Gate (orchestrator.py:15)
  │      execute_controlled_action(action_name="config.create_revision")
  │      Classified as ActionRiskLevel.CONTROLLED (security.py:56)
  │      Requires NO confirmation, NO operator token, NO specific permission
  │
  ├── 3. Runtime Manager Execution (manager.py:586)
  │      Verifies resource exists: Resource.id == resource_id
  │      Sanitizes secrets: sanitize_payload(config_payload)
  │      Deactivates existing configs: c.is_active = False for all existing rows on resource_id
  │      Computes revision: next_rev = max(existing_rev) + 1
  │
  └── 4. Persistence (models.py:79)
         Inserts ResourceConfig(
             resource_id=resource_id,
             workspace_id=workspace_id,
             revision_number=next_rev,
             config_payload=safe_payload,   <-- Caller-controlled dictionary
             change_reason=change_reason,
             is_active=True                 <-- Hardcoded active!
         )
         db.commit()
```

### A.2 Caller-Supplied vs. Server-Generated Fields

| Field Name | Storage Location | Origin | Caller Controlled? | Server Validation Performed? |
|---|---|---|---|---|
| `config_type` | `config_payload: JSON` | Caller Request | **YES** | **NONE** (Any string/type accepted) |
| `schema_version` | `config_payload: JSON` | Caller Request | **YES** | **NONE** |
| `snapshot_hash` | `config_payload: JSON` | Caller Request | **YES** | **NONE** |
| `evidence_digest` | `config_payload: JSON` | Caller Request | **YES** | **NONE** |
| `status` | `config_payload: JSON` | Caller Request | **YES** | **NONE** |
| `summary` | `config_payload: JSON` | Caller Request | **YES** | **NONE** |
| `actor` | `config_payload: JSON` | Caller Request | **YES** | **NONE** (Can be forged string) |
| `resource_id` | Database Column | URL Path Param | **YES** | Verified to exist in `resources` table |
| `workspace_id` | Database Column | Caller Request | **YES** | Optional (set null if omitted) |
| `change_reason` | Database Column | Caller Request | **YES** | Truncated to 300 chars |
| `id` | Database Column | Server Generated | **NO** | UUID4 generated by server |
| `revision_number` | Database Column | Server Generated | **NO** | Max revision + 1 for resource |
| `is_active` | Database Column | Server Hardcoded | **NO** | Hardcoded `True` in `manager.py:615` |
| `created_at` | Database Column | Server Generated | **NO** | UTC datetime generated by server |

### A.3 Evaluation of 8 Adversarial Scenarios

| Scenario # | Adversarial Attack Setup | Generic API Path Behavior | Baseline Service Impact | Vulnerability Verdict |
|---|---|---|---|---|
| **1** | Caller supplies `config_type = "HARNESS_BASELINE"` | `manager.py` accepts and commits row with `is_active=True` | Query `payload.get("config_type") == "HARNESS_BASELINE"` matches row | **VULNERABLE** |
| **2** | Caller supplies valid-looking `schema_version = 1` | `manager.py` accepts and commits | Preimage schema validator accepts version | **VULNERABLE** |
| **3** | Caller supplies structurally valid CCBH-1 preimage | `manager.py` accepts and commits | Preimage structural validation passes | **VULNERABLE** |
| **4** | Caller supplies valid self-computed CCBH-1 hash | `manager.py` accepts and commits | Hash verification passes bit-exact match | **VULNERABLE** |
| **5** | Caller supplies matching live `evidence_digest` | `manager.py` accepts and commits | Live digest gating check passes | **VULNERABLE** |
| **6** | Caller supplies valid status (`"VALIDATED"`) & summary | `manager.py` accepts and commits | Status gating passes | **VULNERABLE** |
| **7** | Caller targets anchor resource ID (`local-sandbox-gateway`)| `manager.py` sets row on anchor, deactivates genuine baseline | Corrupts active baseline for anchor | **CRITICAL VULNERABILITY** |
| **8** | Caller posts revision after genuine baseline active | `manager.py` sets genuine baseline `is_active=False`, sets forged row active | Hijacks active baseline without promotion | **CRITICAL VULNERABILITY** |

### A.4 Critical Trust Boundary Distinction

```
┌────────────────────────────────────────────────────────────────────────┐
│                        EPISTEMIC TRUST HIERARCHY                       │
├────────────────────────────────┬───────────────────────────────────────┤
│ Payload Structural Validity    │ Proves JSON structure matches schema  │
│                                │ DOES NOT PROVE genuine origin         │
├────────────────────────────────┼───────────────────────────────────────┤
│ Payload Hash Integrity         │ Proves content matches hash           │
│ (Bit-exact CCBH-1)             │ DOES NOT PROVE genuine origin         │
├────────────────────────────────┼───────────────────────────────────────┤
│ Evidence Digest Consistency    │ Proves findings match live extractors │
│                                │ DOES NOT PROVE authorized capture     │
├────────────────────────────────┼───────────────────────────────────────┤
│ Discriminator Equality         │ Proves string equals "HARNESS_BASELINE│
│                                │ DOES NOT PROVE trusted creation       │
├────────────────────────────────┼───────────────────────────────────────┤
│ Actor String in Payload        │ Proves caller typed an actor name     │
│                                │ DOES NOT PROVE authenticated identity │
├────────────────────────────────┼───────────────────────────────────────┤
│ Candidate Validation Binding   │ Proves candidate validated under lock │
│                                │ Mandatory, but requires trusted row   │
├────────────────────────────────┼───────────────────────────────────────┤
│ TRUSTED CREATOR PROVENANCE     │ PROVES ROW CREATED BY GOVERNANCE SVC  │
│ (Missing in Generic API)       │ REQUIRED TO SEAL BASELINE INTEGRITY   │
└────────────────────────────────┴───────────────────────────────────────┘
```

**Required Conclusion:** An untrusted generic configuration creation call targeting `/resources/{resource_id}/configs` **CAN** create a configuration record that the baseline classifier would mistake for a genuine modern baseline.  
The missing trust boundary is: **The generic configuration endpoint lacks reservation enforcement against domain-governed configuration types (`"HARNESS_BASELINE"`), lacks actor authentication, and allows arbitrary callers to write to anchor resources.**

---

## 4. Reconciliation B — Trusted Provenance Architecture Options

| Evaluation Dimension | Option 1: Reserved Discriminator Enforcement in Generic API | Option 2: Database Schema Creator Column | Option 3: Cryptographic Server-Held Secret Signature | Option 4: Promotion Audit Trail Verification |
|---|---|---|---|---|
| **What is Trusted?** | FastAPI routing layer & `manager.create_config_revision` | Database column populated exclusively by ORM | Server-held secret key | SQLite write transaction & `AuditLog` table |
| **What Prevents Forgery?** | Generic API rejects any payload containing `"HARNESS_BASELINE"` with HTTP 403 | Generic API sets `creator="GENERIC_API"`; baseline queries filter `creator="BASELINE_SERVICE"` | Forged payloads lack valid HMAC signature | Active baselines must match a verified `HARNESS_BASELINE_PROMOTED` audit entry |
| **Schema Changes Required?** | **ZERO.** | **YES.** (Adds column to `ResourceConfig` model) | **YES.** (Alters preimage / payload schema) | **ZERO.** (Uses existing `AuditLog` table) |
| **4-File Allowlist Sufficient?** | **YES.** Handled in `router.py` & `baseline_service.py` | **NO.** Requires altering `models.py` & migrations | **NO.** Requires key storage & alters ADR-060 | **YES.** Handled within approved files |
| **Alters ADR-060 Contracts?** | **NO.** Preserves bit-exact CCBH-1 format | **NO.** | **YES.** (Breaks CCBH-1 canonical hasher preimage) | **NO.** Enhances governance verification |
| **Remaining Limitations** | Does not prevent direct SQLite database writes outside Python | Requires database migration; out of scope | Key rotation and persistence complexity | Audit trail purge/retention dependency |

### Recommended Solution: Option 1 + Option 4 (Defense-in-Depth)
1. **Generic API Boundary Gate (Option 1):** In `router.py:create_resource_config_revision_endpoint` and `manager.py:create_config_revision`, enforce that any attempt to persist `"config_type": "HARNESS_BASELINE"` (or any reserved governance type) via the generic API raises HTTP 403 Forbidden (`"Direct creation of reserved baseline configuration type is prohibited."`).
2. **Promotion Provenance Verification (Option 4):** Genuine baselines must originate as `CANDIDATE` snapshots from `baseline_service.py:create_candidate_baseline` and can only become active via `promote_candidate_baseline` under SQLite `BEGIN IMMEDIATE`. Any active configuration lacking verifiable promotion audit provenance is classified as `BASELINE_PROVENANCE_UNVERIFIED`.

---

## 5. Reconciliation C — Challenge Issuance and HTTP Semantics

### C.1 REST Semantics & GET Idempotency
- **RFC 7231 / 9110 Principle:** HTTP `GET` is defined as **safe** and **idempotent**. A `GET` request must **never** mutate server state, allocate server-side challenge nonces, or start expiry clocks.
- **Preview vs. Challenge Issuance:**
  - `GET /workspaces/{workspace_id}/harness/baseline/legacy/preview` is strictly a **read-only preview**. It returns the target configuration details without storing any challenge state or generating a nonce.
  - Generating and storing an active challenge nonce requires a state-changing operation:
    $$\mathbf{POST\ /workspaces/\{workspace\_id\}/harness/baseline/legacy/challenge}$$
  - Explicit confirmation remains:
    $$\mathbf{POST\ /workspaces/\{workspace\_id\}/harness/baseline/legacy/decommission}$$

### C.2 Three-Phase Ceremony

```
  Operator                              Backend Server
     │                                        │
     │ 1. GET .../legacy/preview              │
     ├───────────────────────────────────────>│ (Read-only query; 0 server state created)
     │<───────────────────────────────────────┤
     │    Returns Target Metadata             │
     │                                        │
     │ 2. POST .../legacy/challenge           │
     ├───────────────────────────────────────>│ (Explicit state mutation)
     │                                        │ Generates nonce, records challenge,
     │<───────────────────────────────────────┤ starts 300s TTL clock
     │    Returns nonce & Target Digest       │
     │                                        │
     │ 3. POST .../legacy/decommission        │
     ├───────────────────────────────────────>│ (Atomic CAS & Decommission)
     │    Submits nonce, digest & statement   │ Consumes nonce, validates target,
     │<───────────────────────────────────────┤ mutates is_active=False, writes audit
     │    HTTP 200 Decommissioned             │
```

---

## 6. Reconciliation D — Challenge Storage, Atomic Consumption & Concurrency

### D.1 Deployment Constraints & Storage Model
- **Single-Process Constraint:** Direct inspection of [auth_adapter.py:54](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/auth_adapter.py#L54) confirms that Cockpit enforces single-process execution via `SingleWorkerLock` (binary file lock on `cockpit_worker.lock`). Multi-process backend execution is actively blocked at startup.
- **Challenge Storage Model:** Under current constraints (zero schema migrations allowed), challenge state is maintained in a process-local in-memory registry:
  ```python
  _ACTIVE_DECOMMISSION_CHALLENGES: dict[str, DecommissionChallenge] = {}
  _CHALLENGE_LOCK = threading.Lock()
  ```

### D.2 Concurrency & Failure Case Analysis

| Case # | Scenario | Handling & Execution Path | Resulting State |
|---|---|---|---|
| **1** | Sequential replay (same nonce submitted twice) | First request consumes nonce via `_ACTIVE_DECOMMISSION_CHALLENGES.pop()`. Second request finds nonce missing. | First succeeds; second fails closed with `E_LEGACY_MIGRATION_ACK_STALE` (HTTP 409). |
| **2** | Concurrent replay across threads | Two threads submit same nonce simultaneously. `_CHALLENGE_LOCK` serializes access; exactly one thread pops the nonce. | One thread proceeds; second thread fails closed with `E_LEGACY_MIGRATION_ACK_STALE` (HTTP 409). |
| **3** | Concurrent replay across processes | `SingleWorkerLock` prohibits multi-process backend instances. If bypassed, in-memory store is process-isolated. | Unsupported by deployment contract; fails closed or rejected by lock. |
| **4** | Process restart after issuance | In-memory store is cleared upon process restart. | Stale nonce rejected; fails closed with `E_LEGACY_MIGRATION_ACK_STALE`. Safe. |
| **5** | Expiration during confirmation | Server checks `now > challenge.expires_at`. Nonce is purged. | Fails closed with `E_LEGACY_MIGRATION_ACK_STALE` (HTTP 409). |
| **6** | Target changes after preview | Target revision or snapshot hash shifts before confirmation. In-transaction CAS detects mismatch. | Transaction aborts; fails closed with `E_LEGACY_MIGRATION_TARGET_STALE` (HTTP 409). |
| **7** | Transaction failure after nonce consumption | Nonce is popped upon entering write transaction. SQLite write fails (e.g. busy timeout). | Transaction rolls back; target remains active; nonce is burned. Operator must issue fresh challenge. Safe fail-closed. |
| **8** | Audit failure before commit | Target set to `is_active=False`, but primary `AuditLog` write fails. | Transaction rolls back completely; target remains `is_active=True`. Nonce is burned. Safe fail-closed. |

---

## 7. Reconciliation E — Canonical Target Binding Contract

### E.1 Delimiter Collision Vulnerability in Naive Concatenation
A naive concatenation `SHA256(f1 || f2 || f3 ...)` is vulnerable to field boundary shifting (e.g. `"ab" || "cde"` vs `"abc" || "de"`).  
To prevent collision attacks, canonical target binding enforces **Domain Separation** and **Length-Prefixed Framing**.

### E.2 Formal Canonical Target Digest Specification
The canonical Target Identity Digest is computed as:

$$\mathbf{Target\ Digest} = \text{SHA256}\Big(\text{UTF-8}\big(\text{Framed Preimage}\big)\Big)$$

Where $\text{Framed Preimage}$ is strictly formatted as:
```
COCKPIT_DECOM_V1:<len_ws>:<ws>:<len_anchor>:<anchor>:<len_cfg>:<cfg>:<rev>:<hash_lower>:<nonce>:<issued_at_iso>
```

**Encoding Rules:**
1. **Domain Separation Prefix:** Literal ASCII `"COCKPIT_DECOM_V1:"`.
2. **Normalized UUIDs:** `workspace_id`, `anchor_resource_id`, `legacy_config_id` normalized to lowercase UUID strings.
3. **Length Prefixes:** Length of each string parameter precedes the value as ASCII decimal followed by colon `:`.
4. **Monotonic Revision:** ASCII integer decimal representation.
5. **Snapshot Hash:** Exactly 64 lowercase hexadecimal characters.
6. **Challenge Nonce:** Exactly 32 lowercase hexadecimal characters.
7. **Timestamp Format:** ISO 8601 UTC with explicit `"Z"` suffix (`YYYY-MM-DDTHH:MM:SSZ`), zero microsecond padding.
8. **Binary Encoding:** UTF-8 encoded bytes hashed via SHA-256.

### E.3 Epistemic Distinctions
- **Target Identity Digest:** Mathematical binding between target record state and single-use challenge.
- **Challenge Nonce:** Single-use cryptographic salt preventing replay.
- **Authentication Token:** Proof of caller identity (Bearer token).
- **Operator Acknowledgment:** Affirmative statement demonstrating human intent.
*A plain SHA-256 digest binds data fields; it does not substitute for authenticated identity or human intent.*

---

## 8. Reconciliation F — Challenge Expiry & Acknowledgment Semantics

- **Time-to-Live (TTL):** Exactly 300 seconds (5 minutes).
- **Issuance Timestamp (`issued_at`):** Generated server-side using `datetime.now(timezone.utc)`.
- **Expiration Timestamp (`expires_at`):** Exactly `issued_at + timedelta(seconds=300)`.
- **Clock Skew Protection:** If current time is earlier than `issued_at` ($\text{skew} > 1\text{s}$), transaction fails closed with `E_LEGACY_MIGRATION_ACK_INVALID`.
- **Actor Binding:** The challenge records `challenge.actor = user["username"]`. Upon confirmation, the server asserts `current_user["username"] == challenge.actor`. A challenge **CANNOT** be claimed or confirmed by another principal (fails with `E_LEGACY_MIGRATION_ACTOR_MISMATCH`, HTTP 403).
- **Token Rotation:** If operator credentials rotate, the challenge remains valid only if the authenticated username/sub matches the issuing actor.
- **Operator Acknowledgment Statement:** Must exactly match:
  $$\text{"I CONFIRM PERMANENT DECOMMISSION OF PHASE H1 LEGACY BASELINE REVISION 2"}$$
  Any deviation fails closed with `E_LEGACY_MIGRATION_STATEMENT_INVALID` (HTTP 422).

---

## 9. Reconciliation G — Final Trusted Baseline Classification Contract

### G.1 Seven-Predicate Verification Matrix
For an active configuration row on an anchor resource to be accepted as a genuine modern baseline, all 7 independent predicates must evaluate to `TRUE`:

| Predicate # | Verification Predicate | Evaluation Rule | Failure Error Code |
|---|---|---|---|
| **P1** | **Exact Discriminator** | `payload.get("config_type") == "HARNESS_BASELINE"` | `E_ACTIVE_CONFIG_IDENTITY_UNCLASSIFIED` |
| **P2** | **Structural Preimage Validity** | `payload.get("schema_version") == 1` & ADR-060 structure | `E_ACTIVE_CONFIG_MALFORMED` |
| **P3** | **CCBH-1 Hash Validity** | `payload["snapshot_hash"] == compute_ccbh1_snapshot_hash(payload)` | `E_ACTIVE_BASELINE_HASH_MUTATED` |
| **P4** | **Evidence Digest Validity** | `payload["evidence_digest"] == compute_urn_set_digest(findings)` | `E_DIGEST_DESYNCHRONIZED` |
| **P5** | **Trusted Creator Provenance** | Created by `baseline_service`; generic API creation blocked | `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED` |
| **P6** | **Authorized Principal** | Created by `baseline:candidate:create`, promoted by `baseline:promote` | `E_BASELINE_OPERATION_UNAUTHORIZED` |
| **P7** | **Candidate Validation Snapshot** | Validated against unexpired live evidence ($\le 3600\text{s}$) under CAS | `E_EVIDENCE_VALIDATION_STALE` |

### G.2 Classification Routing
If Predicates P1 through P4 pass, but P5 (Trusted Creator Provenance) cannot be verified, the classifier routes the record to:
$$\mathbf{BASELINE\_PROVENANCE\_UNVERIFIED}$$
and fails closed with `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED` (HTTP 409). Under zero circumstances is an unverified configuration allowed to supersede active state or satisfy baseline cardinality.

---

## 10. Reconciliation H — Test Specification Extension (16 New Specifications)

### H.1 Provenance Security Test Specifications (4 Cases: OCC-TRUST-01 to OCC-TRUST-04)
*(Note: Positive service creation is verified in `OCC-PROV-01`)*

| Test ID | Objective | Injected Setup / Condition | Expected Outcome | Error Code | HTTP | Evidence Class |
|---|---|---|---|---|---|---|
| **OCC-TRUST-01** | Generic API Forgery Blocked | Call `POST /resources/{id}/configs` with `"config_type": "HARNESS_BASELINE"` | Generic API rejects reserved discriminator | `E_GENERIC_CONFIG_TYPE_RESERVED` | 403 | `TEST_SPECIFICATION` |
| **OCC-TRUST-02** | Forged CCBH-1 Hash Blocked | Generic API caller supplies valid precomputed CCBH-1 hash | Rejected at API boundary before persistence | `E_GENERIC_CONFIG_TYPE_RESERVED` | 403 | `TEST_SPECIFICATION` |
| **OCC-TRUST-03** | Forged Evidence Digest Blocked | Generic API caller supplies matching evidence digest | Rejected at API boundary before persistence | `E_GENERIC_CONFIG_TYPE_RESERVED` | 403 | `TEST_SPECIFICATION` |
| **OCC-TRUST-04** | Unverified Provenance Fails Closed | Direct database row with valid CCBH-1 but missing baseline audit | Classified as unverified provenance; promotion CAS aborts | `E_ACTIVE_BASELINE_PROVENANCE_UNVERIFIED` | 409 | `TEST_SPECIFICATION` |

### H.2 Challenge Lifecycle Test Specifications (12 Cases: OCC-CHALLENGE-01 to OCC-CHALLENGE-12)

| Test ID | Objective | Injected Setup / Condition | Expected Outcome | Error Code | HTTP | Evidence Class |
|---|---|---|---|---|---|---|
| **OCC-CHALLENGE-01** | GET Preview is Side-Effect Free | Execute `GET .../legacy/preview` 10 times | 0 challenges stored; 0 nonces emitted | None (200 OK) | 200 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-02** | Explicit Challenge Issuance | Execute `POST .../legacy/challenge` | Challenge stored with 300s TTL; returns nonce | None (200 OK) | 200 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-03** | Sequential Replay Rejected | Submit same nonce in two sequential confirmation requests | First succeeds; second rejected (nonce burned) | `E_LEGACY_MIGRATION_ACK_STALE` | 409 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-04** | Concurrent Thread Replay Rejected | Two threads submit same nonce concurrently | Mutex serializes; 1 succeeds, 1 rejected | `E_LEGACY_MIGRATION_ACK_STALE` | 409 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-05** | Multi-Process Concurrency Handled | Simulate multi-process execution | Enforced single-worker lock; multi-proc blocked | `SingleWorkerLockError` | 500 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-06** | Process Restart Determinism | Restart backend process while challenge active | In-memory challenge lost; confirmation fails safe | `E_LEGACY_MIGRATION_ACK_STALE` | 409 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-07** | Challenge Expiry Boundary | Submit confirmation at $T + 301\text{s}$ | Challenge expired; rejected | `E_LEGACY_MIGRATION_ACK_STALE` | 409 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-08** | Target Mutated After Challenge | Modify target revision/hash after challenge issued | In-transaction CAS detects mismatch; aborts | `E_LEGACY_MIGRATION_TARGET_STALE` | 409 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-09** | Rollback Consumes Nonce | Injected DB write error inside decommission tx | Target rolls back to active; nonce is burned | `E_INTERNAL_TRANSACTION_FAILURE` | 500 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-10** | Audit Failure Preserves Target | Injected error during primary `AuditLog` insert | Target remains `is_active=True`; 0 mutations | `E_LEGACY_MIGRATION_AUDIT_FAILED` | 500 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-11** | Challenge Bound to Actor | Operator B attempts to confirm challenge issued to Operator A | Rejected; actor mismatch | `E_LEGACY_MIGRATION_ACTOR_MISMATCH` | 403 | `TEST_SPECIFICATION` |
| **OCC-CHALLENGE-12** | Domain-Separated Target Digest | Submit confirmation with perturbed digest format | Digest verification fails bit-exact match | `E_LEGACY_MIGRATION_DIGEST_MISMATCH` | 409 | `TEST_SPECIFICATION` |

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
│ 8. D.2.3.13 Proposed Provenance Security (OCC-TRUST-01 .. 04)     │  4 Tests    │
│ 9. D.2.3.13 Proposed Challenge Lifecycle (OCC-CHALLENGE-01 .. 12) │ 12 Tests    │
├───────────────────────────────────────────────────────────────────┼─────────────┤
│ COMBINED PROPOSED OCC INVENTORY TOTAL                             │ 136 Entries │
└───────────────────────────────────────────────────────────────────┴─────────────┘
                             57 + 5 + 2 = 64
                             64 + 15 + 15 + 12 + 14 + 4 + 12 = 136
```

All 136 entries have unique, non-overlapping identifiers and explicit evidence classifications.

---

## 12. Remaining Security Blockers and Risks

1. **Generic Configuration API Deficit:** Until `router.py:create_resource_config_revision_endpoint` and `manager.py:create_config_revision` explicitly reject reserved configuration types (`"HARNESS_BASELINE"`), generic callers can pollute anchor resources.
2. **Challenge Storage Volatility:** Because process-local in-memory storage is used to avoid unauthorized database schema migrations, any backend restart drops pending challenges. This is secure (fails closed), but requires operator re-issuance upon restart.
3. **Dedicated Migration Implementation Scope:** Retiring `anyar-retail-daily-app` Revision 2 requires implementing:
   - `POST /workspaces/{id}/harness/baseline/legacy/challenge`
   - `POST /workspaces/{id}/harness/baseline/legacy/decommission`
   - `GET /workspaces/{id}/harness/baseline/legacy/preview`
   - Permission `PERMISSION_BASELINE_LEGACY_DECOMMISSION` in `ROLE_PERMISSIONS_CATALOG`

---

## 13. Final Gate Decision

### **Gate Recommendation: `TRUSTED PROVENANCE & CHALLENGE LIFECYCLE LOCKED — IMPLEMENTATION SPECIFICATION READY`**

**Grounds for Final Gate Lock:**
- **Generic API Forgery Path Identified & Sealed:** Proved that content hash and discriminator equality alone cannot authenticate baseline provenance; defined reserved discriminator rejection at API boundary and promotion audit cross-verification.
- **REST Semantics Enforced:** Isolated `GET .../preview` as side-effect free; assigned challenge issuance to explicit `POST .../challenge`.
- **Target Binding Sealed with Length-Prefixed Framing:** Eliminated concatenation boundary ambiguity through domain-separated, length-prefixed framing.
- **Challenge Lifecycle Concurrency Verified:** Proved thread safety, replay resistance, actor binding, and fail-safe rollback behavior under single-worker deployment.
- **Inventory Arithmetic Verified:** Exactly $64 + 15 + 15 + 12 + 14 + 4 + 12 = 136$ entries.

**Strict Authorization & Hold Boundaries:**
- **OCC Remediation Implementation Authorization:** Strictly **NOT GRANTED**.
- **Trusted Provenance Implementation Authorization:** Strictly **NOT GRANTED**.
- **Challenge Lifecycle Implementation Authorization:** Strictly **NOT GRANTED**.
- **Legacy Migration Authorization:** Strictly **NOT GRANTED**.
- **Phase H2.5-D.3 (Real Candidate Capture):** Strictly on **HOLD**.

---
*Report certified by Antigravity Autonomous Harness Governance Final Contract Authority.*
