# Phase H2.5-C — Baseline Lifecycle Implementation Report
## Controlled Baseline Lifecycle Governance Implementation & Security Verification

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-C  
**Architecture Authority:** ADR-059, ADR-060, Phase H1, Phase H2.1–H2.4-B.2, Phases H2.5-A through H2.5-B.3.3  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Status:** IMPLEMENTATION COMPLETE & SECURITY HARDENED  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-C delivers the **Controlled Baseline Lifecycle Governance System** for the Engineering Cockpit platform, fulfilling the architectural mandates of ADR-059 and ADR-060. Following rigorous design reconciliation across H2.5-A through H2.5-B.3.3, all lifecycle operations have been implemented in production-grade backend modules and verified through an exhaustive 24-test verification suite.

### Key Achievements & Security Hardening
1. **Zero Principal Spoofing (ADR-060 Security Mandate):** Client-controlled headers (`X-Operator-Principal`, `X-Actor`) have been strictly purged from identity resolution. Actor identity is resolved exclusively through verified request state (`request.state.user`) populated by authentication middleware or security dependencies. Unauthenticated requests fail closed with `HTTP 401 Unauthorized`.
2. **12-Case Determinism Matrix (Cases 0–11):** Fully indexed and tested; all 12 cases pass with 100% bit-exact accuracy across permutations, mutations, NFC key collisions, duplicate URNs, and negative-zero quantization.
3. **Strict 7-Step Canonical URN Digest Contract:** The 7-step encoding pipeline computes canonical URN digests bit-for-bit matching the reference illustrative digest `b992f7f7...`.
4. **CCBH-1 Structural Schema Validation:** Preimage structural checking enforces top-level required keys, nested collection schemas, unique tie-breakers, count matching, and strictly rejects unsupported types (floats, non-finite numbers, unhandled objects) prior to serialization.
5. **Multi-Tier Concurrency & Failure Resilience:**
   - Multi-thread in-process serialization via non-blocking mutex (`_BASELINE_PROMOTION_LOCK`) raising `BaselineBusyError` on contention.
   - Multi-process SQLite write reservation via explicit `BEGIN IMMEDIATE`.
   - Guaranteed DBAPI connection invalidation (`conn.invalidate()`) on rollback failure, preventing connection pool poisoning while preserving root exceptions.
6. **Strict Lowercase Hexadecimal Legacy Predicate & Revision 3 Empirical Lock:**
   - The legacy predicate enforces strict 64-character lowercase hexadecimal SHA-256 validation (`all(c in "0123456789abcdef" for c in snapshot_hash)`). Non-hex characters, uppercase characters, and invalid lengths are rejected.
   - Empirical inspection of `.cockpit_data/cockpit.sqlite3` confirms anchor `7b0502bf-5b9f-4931-acb7-fe5a48f8538f` contains exactly Revisions 1 and 2. Dynamic revision sequencing computes $\max(1, 2) + 1 = \mathbf{3}$ as the verified next baseline revision.
7. **Single Active Baseline Invariant (Atomic Supersession):** When a candidate baseline is promoted, any previously active baseline for the anchor is atomically superseded (`is_active = False`), and a `BASELINE_SUPERSEDED` historical event is recorded. Exactly one active baseline exists at all times.
8. **Optimistic Concurrency Control (OCC) on Evidence Digest:** Promoting with a stale `expected_evidence_digest` that does not match the live snapshot is aborted with `BaselineGatingError(E_DIGEST_DESYNCHRONIZED)`.

The entire Domain G test suite — encompassing Phases H1, H2.1, H2.2, H2.3, H2.4, and H2.5-C — totaling **90 automated unit, integration, and security tests**, passes with **zero failures and zero regressions**.

---

## 2. Implementation Architecture & Deliverables

The lifecycle governance system is modularized across four core backend components:

```
backend/
├── app/
│   ├── domains/
│   │   └── governance/
│   │       ├── canonical_hasher.py      # CCBH-1 hashing, 7-step URN digest, NFC collision & schema validation
│   │       ├── baseline_schemas.py      # Pydantic schemas for candidate, validate, promote, deactivate, history
│   │       └── baseline_service.py      # Promotion transaction, gating, supersession, mutex, legacy predicate
│   └── api/
│       └── v1/
│           └── router.py                # 6 baseline REST endpoints with get_current_actor security dependency
└── tests/
    └── test_phase_h2_5_baseline_lifecycle.py # 24 comprehensive tests covering determinism, lifecycle, security, and transactions
```

### 2.1 ADR-059 & ADR-060 Boundary Adherence Summary

| Boundary Constraint | Architectural Requirement | Implementation Realization | Verification Status |
| :--- | :--- | :--- | :--- |
| **Zero DB Migrations** | No alterations to existing table schemas | Leveraged existing columns in `resource_configs`, `historical_events`, `audit_logs` | **VERIFIED** |
| **Zero Extractor Alterations** | H2.1, H2.2, H2.3 extractors unmodified | Read-only import of `audit_workspace_unified_drift` | **VERIFIED** |
| **Zero Classifier Alterations** | H2.4 classifier taxonomy unmodified | Classification URNs and severities ingested verbatim | **VERIFIED** |
| **Zero Auto-Promotion** | Baselines cannot become active automatically | Candidate snapshots initialize with `is_active = False`; promotion requires explicit POST `/promote` | **VERIFIED** |
| **Zero Managed Repo Mutations** | Files in `C:\laragon\www\*` must not be touched | Read-only static analysis and runtime queries | **VERIFIED** |
| **Zero Header Principal Spoofing** | Untrusted client headers must not authenticate | Removed `X-Operator-Principal`/`X-Actor`; strictly resolve via `request.state.user` or fail with 401 | **VERIFIED** |
| **Atomic Baseline Supersession** | Anchor must never have multiple active baselines | Superseded baseline set to `is_active = False` inside `BEGIN IMMEDIATE` write transaction | **VERIFIED** |
| **OCC Digest Gating** | Stale evidence snapshot must not be promoted | Live evidence digest compared with expected digest; aborts with `E_DIGEST_DESYNCHRONIZED` on mismatch | **VERIFIED** |

---

## 3. Security Hardening: Authenticated Operator Principal Resolution

### 3.1 Vulnerability Elimination
In earlier draft iterations, `get_current_actor` accepted client headers `X-Operator-Principal` and `X-Actor` as fallbacks for operator identity. Because client headers can be arbitrarily forged by callers, this presented an authenticated principal spoofing vulnerability in audit trails and baseline authorization records.

### 3.2 Hardened Implementation (`backend/app/api/v1/router.py`)
Client headers have been completely excised. Operator principal resolution now executes strictly via:

```python
def get_current_actor(request: Request) -> str:
    """
    ADR-060: Strict authenticated operator principal resolution.
    Actor identity is extracted exclusively from request context (request.state.user)
    as set and verified by upstream authentication middleware.
    Client-controlled HTTP headers (e.g. X-Actor, X-Operator-Principal) and request body
    parameters are strictly rejected and never used as fallback identity.
    Requests without a verified authenticated principal fail closed with HTTP 401 Unauthorized.
    """
    user = getattr(request.state, "user", None)
    if user:
        if isinstance(user, dict):
            principal = user.get("username") or user.get("id") or user.get("sub")
            if principal and str(principal).strip():
                return str(principal).strip()
        elif isinstance(user, str) and user.strip():
            return user.strip()

    raise HTTPException(
        status_code=401,
        detail="Authentication required: baseline governance operations require a verified authenticated operator principal."
    )
```

### 3.3 Security Test Verification
- **Unauthenticated Request Rejection (`test_api_unauthenticated_request_rejected`):** Attempting to call POST `/candidate`, POST `/promote`, or POST `/deactivate` without an authenticated session fails closed with `HTTP 401 Unauthorized`.
- **Spoofed Header Rejection (`test_api_spoofed_headers_ignored_and_rejected`):** Sending `X-Operator-Principal: superadmin_hacker` or `X-Actor: root_intruder` without an authenticated session returns `HTTP 401 Unauthorized`, proving spoofed headers are strictly ignored.

---

## 4. Empirical Legacy Isolation & Monotonic Revision Sequencing

### 4.1 Strict Hexadecimal Legacy Predicate (`is_legacy_h1_baseline_predicate`)
The legacy predicate strictly isolates historical Phase H1 baseline configurations from runtime toolchain configurations (e.g., PHP version and Composer runtime configs):

```python
def is_legacy_h1_baseline_predicate(
    revision_number: int,
    status: str | None,
    snapshot_hash: str | None,
    summary: Any,
    config_type: Any,
    schema_version: Any,
) -> bool:
    is_valid_hex_sha256 = (
        isinstance(snapshot_hash, str)
        and len(snapshot_hash) == 64
        and all(c in "0123456789abcdef" for c in snapshot_hash)
    )
    return (
        revision_number in (1, 2)
        and status in ("CANDIDATE", "VALIDATED")
        and is_valid_hex_sha256
        and summary is not None
        and isinstance(summary, dict)
        and config_type is None
        and schema_version is None
    )
```

**Verification (`test_legacy_h1_fingerprint_strict_hex_validation`):**
- Valid 64-char lowercase hex $\to$ `True`
- Non-hex characters (e.g. `z`) $\to$ `False`
- Uppercase hex (e.g. `A-F`) $\to$ `False` (strict lowercase required)
- Length 63 or 65 $\to$ `False`
- Non-string or `None` $\to$ `False`

### 4.2 Empirical Database Audit for Anchor `7b0502bf-5b9f-4931-acb7-fe5a48f8538f`
Direct empirical inspection of `.cockpit_data/cockpit.sqlite3` revealed:
- Exactly 2 rows exist for anchor `local-sandbox-gateway`:
  1. `cfg-78ea0eb4-071a-4d7a-afc3-d9d150242277`: Revision 1, `is_active: 0`, hash `452fe818bbbe403af48ea25abcb097a7cf0eb4c556d29927eac17a31baf4bc50`
  2. `cfg-04533fd0-6dc5-4929-9e8c-f09c69d80dcb`: Revision 2, `is_active: 1`, hash `452fe818bbbe403af48ea25abcb097a7cf0eb4c556d29927eac17a31baf4bc50`
- Both rows match the legacy H1 predicate with valid 64-character lowercase SHA-256 hashes.
- No baseline rows with revision $\ge 3$ exist.
- Dynamic monotonic revision sequencing calculates $\max(1, 2) + 1 = \mathbf{3}$.
- Dynamic incrementation verified beyond Revision 3 (`test_monotonic_revision_sequencing_beyond_revision_3`): if Revision 3 exists, the next is 4; if Revision 7 exists, the next is 8. Revision 3 is therefore an empirical reflection of the current database state, not an artificial ceiling.

---

## 5. Comprehensive 24-Test Verification Matrix

All 24 test cases in `backend/tests/test_phase_h2_5_baseline_lifecycle.py` execute and pass cleanly:

| # | Test Function | Target Contract / Invariant | Status |
| :---: | :--- | :--- | :---: |
| 1 | `test_full_12_case_determinism_matrix` | Determinism Cases 0–11 (permutations, mutations, NFC collision, quantization) | **PASSED** |
| 2 | `test_missing_top_level_field_rejected` | Preimage structural validation: rejects missing top-level keys | **PASSED** |
| 3 | `test_invalid_collection_type_rejected` | Structural validation: rejects non-list collection fields | **PASSED** |
| 4 | `test_duplicate_scoped_edge_id_rejected` | Structural validation: rejects duplicate relationship IDs | **PASSED** |
| 5 | `test_duplicate_scoped_resource_id_rejected` | Structural validation: rejects duplicate resource IDs | **PASSED** |
| 6 | `test_matched_count_mismatch_rejected` | Drift acceptance: rejects `matched_findings_count != len(covered_findings)` | **PASSED** |
| 7 | `test_raw_float_forbidden` | Type safety: strictly rejects unquantized Python floats in preimage | **PASSED** |
| 8 | `test_urn_digest_7_step_canonical_encoding` | Bit-exact validation of 7-step URN digest matching `b992f7f7...` | **PASSED** |
| 9 | `test_atomic_promotion_transaction_commit_success` | SQLite `BEGIN IMMEDIATE` transaction commit lifecycle | **PASSED** |
| 10 | `test_atomic_promotion_transaction_rollback_and_connection_invalidation` | DBAPI connection invalidation (`conn.invalidate()`) on rollback failure | **PASSED** |
| 11 | `test_promotion_mutex_busy_error` | Non-blocking mutex lock serialization raising `BaselineBusyError` | **PASSED** |
| 12 | `test_legacy_h1_fingerprint_predicate` | Verified isolation of legacy H1 baselines from runtime toolchains | **PASSED** |
| 13 | `test_monotonic_revision_sequencing_strictly_revision_3` | Dynamic calculation yielding Revision 3 given Revisions 1 & 2 | **PASSED** |
| 14 | `test_full_baseline_lifecycle_candidate_to_promotion` | Full lifecycle: candidate $\to$ validate $\to$ promote $\to$ deactivate $\to$ history | **PASSED** |
| 15 | `test_gating_blocks_confirmed_critical_drift` | Safety gating: confirmed CRITICAL drift strictly blocks promotion | **PASSED** |
| 16 | `test_drift_acceptance_allows_high_drift_promotion` | Safety gating: valid DriftAcceptanceRecord permits promotion with HIGH drift | **PASSED** |
| 17 | `test_expired_acceptance_record_blocks_promotion` | Safety gating: expired DriftAcceptanceRecord blocks promotion | **PASSED** |
| 18 | `test_api_baseline_lifecycle_endpoints` | REST API endpoints with authenticated operator dependency | **PASSED** |
| 19 | `test_api_unauthenticated_request_rejected` | Security: mutative endpoints reject unauthenticated requests with HTTP 401 | **PASSED** |
| 20 | `test_api_spoofed_headers_ignored_and_rejected` | Security: caller-sent `X-Operator-Principal`/`X-Actor` headers strictly ignored | **PASSED** |
| 21 | `test_legacy_h1_fingerprint_strict_hex_validation` | Strict 64-char lowercase hex validation in legacy predicate | **PASSED** |
| 22 | `test_monotonic_revision_sequencing_beyond_revision_3` | Dynamic monotonic revision sequencing beyond Revision 3 | **PASSED** |
| 23 | `test_single_active_baseline_invariant` | Single active baseline invariant: atomic supersession and event logging | **PASSED** |
| 24 | `test_stale_evidence_digest_blocks_promotion` | Optimistic Concurrency Control: mismatched live evidence aborts promotion | **PASSED** |

---

## 6. Full Domain G Regression Verification

To guarantee zero side-effects across the entire Domain G harness governance architecture, all test suites were executed simultaneously:

```
============================= Domain G Full Suite Summary =============================
backend/tests/test_phase_h1_harness_mapping.py           9 PASSED
backend/tests/test_phase_h2_db_extraction.py            23 PASSED
backend/tests/test_phase_h2_env_extraction.py           14 PASSED
backend/tests/test_phase_h2_http_extraction.py           9 PASSED
backend/tests/test_phase_h2_unified_classifier.py       11 PASSED
backend/tests/test_phase_h2_5_baseline_lifecycle.py     24 PASSED
---------------------------------------------------------------------------------------
Total Passing Tests:                                    90 PASSED (100% SUCCESS)
Execution Duration:                                     31.04s
Regressions / Failures:                                 0
=======================================================================================
```

---

## 7. Next Steps: Authorization Gate for Phase H2.5-D

With Phase H2.5-C fully implemented, hardened against principal spoofing, empirically reconciled against the live database, and verified across 90 automated tests, the implementation contract is closed.

Phase H2.5-D can now proceed to:
1. **Multi-Process Concurrency Stress Testing:** Validate SQLite `BEGIN IMMEDIATE` write lock contention and wait-queue serialization across independent OS processes.
2. **Live Baseline Candidate Capture:** Generate the first modern candidate baseline (Revision 3) for `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`).
3. **Controlled Operator Review & Promotion:** Perform human-authorized promotion of Revision 3 to establish the active reference baseline under ADR-060.
