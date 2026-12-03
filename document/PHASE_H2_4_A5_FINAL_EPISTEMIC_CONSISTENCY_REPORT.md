# Phase H2.4-A.5 — Final Epistemic Consistency & Correlation Proof Audit Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.4-A.5 (Final Epistemic Consistency & Correlation Proof Gate)  
**Mode:** STRICT READ-ONLY DESIGN CORRECTION  
**Status:** SPECIFICATION RATIFIED — READY FOR IMPLEMENTATION AUTHORIZATION  
**Predecessors:** H2.4-A.1, H2.4-A.2, H2.4-A.3, H2.4-A.4, ADR-059, ADR-060, H2.1–H2.3  
**Target Resource Safety:** 100% Preserved (Zero code implementation, zero SQLite mutations, zero new tables, zero repository writes)

---

## 1. Exact Corrections to H2.4-A.4

Following deep epistemic audit, three specific semantic inconsistencies in H2.4-A.4 have been corrected:

1. **Reconciliation of Source Availability vs Evidence Completeness (A.4 Invariant 3 Flaw):**
   - *A.4 Flaw:* Invariant 3 asserted `assert not (has_source_unavailable and audit_completeness == "COMPLETE")`. This conflated verified source absence (e.g. `backend-it-daily` having no `.env.sandbox`) with degraded extractor execution.
   - *Correction:* Four orthogonal dimensions are defined (`extractor_execution_status`, `source_availability`, `evidence_completeness`, `audit_coverage_status`). When an expected source is verified absent, evidence completeness of that finding is `COMPLETE` (100% verified fact), and execution is `SUCCESS`. However, because the contract source is absent, the resource **cannot claim `IN_SYNC`**.
2. **Causality Demotion in NEG-05C (Static Correlation vs Runtime Causality):**
   - *A.4 Flaw:* NEG-05C asserted `causality_status = "ESTABLISHED"`. This conflated static AST table references (`SELECT ... FROM orders`) with runtime query execution and operational failure.
   - *Correction:* Static code references prove static correlation, not runtime failure (dead code, feature flags, or error handling may prevent runtime crashes). The contract is locked as:
     - `classification`: `CORRELATED_PERSISTENCE_FAULT_RISK`
     - `severity`: `HIGH` by default (never auto-escalated to `CRITICAL` without boot-path proof).
     - `confidence`: `CONFIRMED` (as to the static dependency correlation).
     - `causality_status`: `NOT_ESTABLISHED`.
     - `runtime_impact`: `UNVERIFIED`.
3. **Proof of Absence vs Absence of Proof in Partial AST Coverage:**
   - *A.4 Flaw:* Under partial AST coverage, all correlations were forced into NEG-05B (`NEEDS_REVIEW`), ignoring deterministic positive table references.
   - *Correction:* Incomplete global coverage does **not** invalidate an independently proven positive AST reference. If a specific table reference is proven in parsed code, NEG-05C (`CONFIRMED` static correlation) is permitted for that proven reference. Conversely, absence of a reference under partial coverage remains NEG-05B (`NEEDS_REVIEW`).

---

## 2. Revised Status Semantics & Decision Matrix

### 2.1 The Four Decoupled Operational Dimensions

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        FOUR DECOUPLED OPERATIONAL DIMENSIONS                           │
├──────────────────────────┬──────────────────────────┬──────────────────────────────────┤
│ Dimension                │ Allowed Values           │ Epistemic Meaning                │
├──────────────────────────┼──────────────────────────┼──────────────────────────────────┤
│ 1. extractor_execution_  │ SUCCESS                  │ Process finished without unhandled│
│    status                │ PARTIAL_SUCCESS          │ exceptions. FAILED indicates     │
│                          │ FAILED                   │ crash or fatal I/O failure.      │
├──────────────────────────┼──────────────────────────┼──────────────────────────────────┤
│ 2. source_availability   │ AVAILABLE                │ Physical file exists and read.   │
│                          │ ABSENT_VERIFIED          │ File physically absent; confirmed│
│                          │ UNREADABLE               │ File exists but read error.      │
├──────────────────────────┼──────────────────────────┼──────────────────────────────────┤
│ 3. evidence_completeness │ COMPLETE                 │ Full parser AST traversal.       │
│                          │ PARTIAL_DYNAMIC          │ Dynamic constructs unresolvable. │
│                          │ DEGRADED                 │ Syntax anomalies / quotes open.  │
├──────────────────────────┼──────────────────────────┼──────────────────────────────────┤
│ 4. audit_coverage_status │ FULL_COVERAGE            │ All declared sources fully parsed│
│                          │ ABSENT_VERIFIED_COVERAGE │ Absence verified with certainty. │
│                          │ PARTIAL_COVERAGE         │ Some sources partial/dynamic.    │
│                          │ DEGRADED_COVERAGE        │ Syntax or extraction errors.     │
└──────────────────────────┴──────────────────────────┴──────────────────────────────────┘
```

---

### 2.2 Five Canonical Source Scenarios

| # | Operational Scenario | `extractor_execution` | `source_availability` | `evidence_completeness` | Resulting Drift Finding |
| :---: | :--- | :---: | :---: | :---: | :--- |
| **1** | **Expected source exists & fully parsed** | `SUCCESS` | `AVAILABLE` | `COMPLETE` | Standard domain findings / observations. |
| **2** | **Expected source absent, absence verified**<br>(e.g. `backend-it-daily` `.env.sandbox`) | `SUCCESS` | `ABSENT_VERIFIED` | `COMPLETE` | `SOURCE_UNAVAILABLE` (`INFO`, `CONFIRMED`). Proves file is absent without claiming parser degradation. |
| **3** | **Optional source absent within scope**<br>(e.g. missing central template for repo) | `SUCCESS` | `ABSENT_VERIFIED` | `COMPLETE` | Zero drift finding emitted. |
| **4** | **Expected source unreadable / crashed**<br>(e.g. permission denied or extractor bug) | `FAILED` | `UNREADABLE` | `DEGRADED` | Domain marked `FAILED`; `evidence_hash = null`. |
| **5** | **Source exists, parser coverage partial**<br>(e.g. dynamic AST routes, unclosed quote) | `PARTIAL_SUCCESS` | `AVAILABLE` | `PARTIAL_DYNAMIC` or `DEGRADED` | Native findings emitted; completeness marked `PARTIAL`/`DEGRADED`. |

---

## 3. Revised NEG-05A / B / C Test Contracts

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        REVISED DATABASE CORRELATION MATRIX                             │
├─────────┬──────────────────────┬──────────────────────┬─────────────┬──────────────────┤
│ Test ID │ Graph Edge Condition │ AST Evidence State   │ Severity    │ Confidence &     │
│         │                      │                      │             │ Causality Status │
├─────────┼──────────────────────┼──────────────────────┼─────────────┼──────────────────┤
│ NEG-05A │ Absent / Unverified  │ Irrelevant           │ NONE        │ Zero composite   │
│         │ in SQLite graph      │                      │ (Suppressed)│ finding emitted  │
├─────────┼──────────────────────┼──────────────────────┼─────────────┼──────────────────┤
│ NEG-05B │ Verified DEPENDS_ON  │ Unproven (Partial or │ MEDIUM      │ NEEDS_REVIEW     │
│         │ edge present         │ dynamic AST coverage)│             │ Causality:       │
│         │                      │                      │             │ NOT_ESTABLISHED  │
├─────────┼──────────────────────┼──────────────────────┼─────────────┼──────────────────┤
│ NEG-05C │ Verified DEPENDS_ON  │ Proven deterministic │ HIGH        │ CONFIRMED        │
│         │ edge present         │ table reference node │ (Default)   │ Causality:       │
│         │                      │                      │             │ NOT_ESTABLISHED  │
└─────────┴──────────────────────┴──────────────────────┴─────────────┴──────────────────┘
```

### 3.1 NEG-05A Contract: Graph Edge Absent or Unverified
- **Rule:** If SQLite table `resource_relationships` lacks a validated `DEPENDS_ON` edge between the repository and the database schema resource, **correlation is strictly suppressed**.
- **Output:** Native `LIVE_TABLE_MISSING` remains domain-isolated; zero composite finding emitted.

### 3.2 NEG-05B Contract: Unresolved Database Dependency Risk
- **Condition:** Graph edge verified, target schema has confirmed `LIVE_TABLE_MISSING`, but AST table consumption is **unproven** (e.g. table not referenced in parsed files, dynamic query strings, or unparsed files exist).
- **Classification:** **`UNRESOLVED_DATABASE_DEPENDENCY_RISK`**.
- **Severity:** `MEDIUM`.
- **Confidence:** `NEEDS_REVIEW`.
- **Causality:** `causality_status = "NOT_ESTABLISHED"`.
- **Runtime Impact:** `runtime_impact = "UNVERIFIED"`.

### 3.3 NEG-05C Contract: Correlated Persistence Fault Risk
- **Condition:** Graph edge verified, target schema has confirmed `LIVE_TABLE_MISSING`, and AST **proves** active deterministic reference to the missing table (e.g. Model `$table = 'orders'` or explicit SQL node).
- **Classification:** **`CORRELATED_PERSISTENCE_FAULT_RISK`**.
- **Severity:** `HIGH` by default.
  - *Strict Escalation Policy:* Escalation to `CRITICAL` is **forbidden** on table naming heuristics (e.g. naming `users`). Escalation to `CRITICAL` requires independent proof that the table is queried within mandatory framework boot providers (`config/app.php`), preventing application startup.
- **Confidence:** `CONFIRMED` (as to the static dependency correlation).
- **Causality:** `causality_status = "NOT_ESTABLISHED"`.
- **Runtime Impact:** `runtime_impact = "UNVERIFIED"`.

---

## 4. Revised State-Machine Regression Invariants

The test suite in `backend/tests/test_phase_h2_unified_classifier.py` must assert the following programmatically:

```python
# Invariant 1: Incomplete parser coverage prevents COMPLETE audit completeness
assert not (has_incomplete_parser_coverage and audit_completeness == "COMPLETE"), (
    "Violation: Degraded or partial parser coverage cannot result in COMPLETE audit completeness."
)

# Invariant 2: SOURCE_UNAVAILABLE prevents IN_SYNC
assert not (has_source_unavailable and contract_status == "IN_SYNC"), (
    "Violation: Resource with SOURCE_UNAVAILABLE finding cannot be claimed as IN_SYNC."
)

# Invariant 3: NEEDS_REVIEW and UNVERIFIED prevent IN_SYNC
assert not (has_unverified_or_needs_review and contract_status == "IN_SYNC"), (
    "Violation: Ambiguous or unverified findings cannot qualify for IN_SYNC."
)

# Invariant 4: Failure isolation preserves confirmed drift
# If DB has confirmed LIVE_TABLE_MISSING, and HTTP extractor crashes (FAILED):
assert contract_status == "DRIFT_DETECTED", (
    "Violation: Confirmed drift from healthy extractors must not be dropped when another domain fails."
)

# Invariant 5: DRIFT_DETECTED and DEGRADED must coexist cleanly
# Cell [2,3] of 9-cell matrix:
assert (contract_status == "DRIFT_DETECTED" and audit_completeness == "DEGRADED"), (
    "Violation: Confirmed drift must coexist with degraded parser status without loss."
)

# Invariant 6: Static absence never presumes runtime service health
# When SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE is evaluated:
assert finding.observed_state.get("service_runtime_health") == "UNKNOWN", (
    "Violation: Static configuration absence must never presume runtime service death."
)
```

---

## 5. Canonical Identity Final Contract & Adversarial Vectors

### 5.1 Fixed Key-Set Policy & Explicit Nulls

Every domain component dictionary adheres to a **fixed key-set schema**. Keys must never be omitted conditionally; inapplicable fields must be serialized as explicit `null`:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        FIXED PER-DOMAIN COMPONENT SCHEMAS                              │
├─────────────┬──────────────────────────────────────────────────────────────────────────┤
│ Domain      │ Fixed Schema Dictionary Structure                                        │
├─────────────┼──────────────────────────────────────────────────────────────────────────┤
│ HTTP        │ {"method": str, "path": str}                                             │
├─────────────┼──────────────────────────────────────────────────────────────────────────┤
│ DATABASE    │ {"column": str | None, "object": str, "schema": str, "type": str}       │
├─────────────┼──────────────────────────────────────────────────────────────────────────┤
│ ENVIRONMENT │ {"context": str, "key": str}                                             │
├─────────────┼──────────────────────────────────────────────────────────────────────────┤
│ COMPOSITE   │ {"direction": str, "participants": list[str], "rule": str, "target": str}│
└─────────────┴──────────────────────────────────────────────────────────────────────────┘
```

### 5.2 Deterministic Participant Normalization

For composite findings, the `participants` list is normalized via deduplication and lexicographical sorting:
```python
component_dict["participants"] = sorted(list(set(participant_uuids)))
```

### 5.3 Adversarial Test Vectors

| Adversarial Vector | Input Candidate A | Input Candidate B | Injective Target A $\neq$ Target B? | URN Collision? |
| :---: | :--- | :--- | :---: | :---: |
| **Explicit Null vs Omission** | `{"column": null, "object": "u", "schema": "s", "type": "T"}` | `{"object": "u", "schema": "s", "type": "T"}` (Invalid schema) | **YES** | **NO** |
| **Participant Permutation** | `participants: ["uuid-2", "uuid-1"]` | `participants: ["uuid-1", "uuid-2"]` | Normalized to same string | **IDENTICAL (Idempotent)** |
| **Participant Duplication** | `participants: ["uuid-1", "uuid-1"]` | `participants: ["uuid-1"]` | Normalized to same string | **IDENTICAL (Idempotent)** |
| **Delimiter in Path** | `{"method": "GET", "path": "/a/b:c"}` | `{"method": "GET", "path": "/a/b/c"}` | Different encoded JSON | **NO** |
| **Delimiter in Object** | `{"schema": "db:pos", "object": "o"}` | `{"schema": "db", "object": "pos:o"}` | Different encoded JSON | **NO** |

---

## 6. Remaining Limitations & Non-Blocking Technical Debt

The governance baseline formally tracks the four accepted technical debt items:

| Debt ID | Title | Domain | Current Mitigation in H2.4 | Target Resolution |
| :--- | :--- | :--- | :--- | :--- |
| **TD-H2.3-01** | Multiline & Quote State-Machine Parser | ENV | Real workspace has 0 multiline values. Synthetic syntax errors trigger `audit_completeness = "DEGRADED"`. | Post-H2 Hardening |
| **TD-H2.3-02** | Comprehensive File AST Evidence Hash | ALL | Digest explicitly defined as `Unified Finding & Domain Inventory Digest`, binding domain hashes. | Phase H2.5 / H2.6 |
| **TD-H2.1-01** | AST Dynamic Parameter Incomplete Extraction | HTTP | Dynamic route parameters assigned confidence `UNVERIFIED` and excluded from active alerts. | Post-H2 Hardening |
| **TD-H2.4-01** | Runtime Listener Port Observation Probe | COMPOSITE | Gateway $\longleftrightarrow$ ENV port mismatch marked `causality_status = "NOT_ESTABLISHED"`. | Phase H3 (Runtime Governance) |

---

## 7. Explicit H2.4-B Implementation Readiness Verdict

### **Verdict: GO — CONTRACT FULLY RATIFIED & LOCKED**

All design gates, mathematical invariants, graph paths, URN encoding formulas, and epistemic boundaries are now **100% reconciled, mathematically closed, and ratified**:

1. **Exact 22 Native Drift Codes:** Reconciled math ($4\text{ HTTP} + 8\text{ DB} + 10\text{ ENV}$). Positive observations routed to `domain_observations`.
2. **Lossless RFC 3986 Percent-Encoded Canonical JSON Identity:** Guaranteed 0 collisions across all 4 domains.
3. **Epistemic Honesty:** Rule 3 is `SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE` (`INFO`, `UNKNOWN` runtime health). Rule 1 is `POTENTIAL_SERVICE_PORT_MISMATCH` (`MEDIUM`, `NEEDS_REVIEW`). Rule 2 separates NEG-05A/B/C with `causality_status="NOT_ESTABLISHED"`. Rule 4 is formally deferred.
4. **Resilient Unified Digest:** Computes deterministically over native domain evidence hashes with explicit `null` on failure and zero secrets in pre-image.
5. **Exhaustive State Machine:** Rigorously guards `IN_SYNC` against unverified, degraded, or partial evidence.

### Authorized Write Scope for Phase H2.4-B (Upon Authorization):
- `backend/app/domains/governance/classifier/unified_classifier.py`
- `backend/app/api/v1/router.py` (Register `GET /api/v1/workspaces/{workspace_id}/harness/unified-drift`)
- `backend/tests/test_phase_h2_unified_classifier.py`
- `document/PHASE_H2_4_B_IMPLEMENTATION_REPORT.md`
