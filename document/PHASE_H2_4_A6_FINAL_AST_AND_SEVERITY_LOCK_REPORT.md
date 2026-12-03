# Phase H2.4-A.6 — Final AST Negative Evidence & Severity Boundary Lock Report

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.4-A.6 (Final AST Negative Evidence & Severity Boundary Lock Gate)  
**Mode:** STRICT READ-ONLY FINAL DESIGN RECONCILIATION  
**Status:** SPECIFICATION RATIFIED — FINAL IMPLEMENTATION CONTRACT LOCKED  
**Predecessors:** H2.4-A.1 through H2.4-A.5, ADR-059, ADR-060, H1, H2.1–H2.3  
**Target Resource Safety:** 100% Preserved (Zero code implementation, zero SQLite mutations, zero new tables, zero repository writes)

---

## 1. Executive Summary & Purpose

Phase H2.4-A.6 provides the final architectural closure for Domain G Unified Drift Governance. It locks the exact decision matrix for static AST negative evidence, formalizes the evidence requirements for table references, ratifies the severity boundaries for persistence risk, and explicitly decides the scope of CRITICAL escalations for Phase H2.4-B.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        CORE ARCHITECTURAL RATIFICATIONS LOCKED                         │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ 1. Proof of Absence: Complete AST coverage with zero table references strictly        │
│    SUPPRESSES composite correlation (native database finding remains domain-isolated). │
│ 2. Terminology Locked: "active deterministic reference" is replaced with               │
│    CONFIRMED_STATIC_TABLE_REFERENCE.                                                   │
│ 3. Epistemic Boundary: Static code reference confirms STATIC CORRELATION only.         │
│    Causality is NOT_ESTABLISHED; runtime impact is UNVERIFIED.                        │
│ 4. Severity Policy: CORRELATED_PERSISTENCE_FAULT_RISK is locked at HIGH severity.      │
│    Automatic CRITICAL escalation is EXCLUDED from H2.4-B and deferred.                 │
│ 5. Table-Name Heuristics Banned: Table names (e.g. users, auth) never elevate severity.│
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Final NEG-05 Decision Matrix: AST Coverage & Reference Permutations

In accordance with the distinction between *absence of proof* and *proof of absence*, the composite reconciliation engine evaluates five exhaustive AST states:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        FINAL AST RECONCILIATION DECISION MATRIX                        │
├─────────────┬─────────────────────┬───────────────────┬─────────────┬──────────────────┤
│ Scenario    │ AST Coverage Status │ AST Reference     │ Severity    │ Governance       │
│             │                     │ Evidence State    │             │ Outcome          │
├─────────────┼─────────────────────┼───────────────────┼─────────────┼──────────────────┤
│ 1. NEG-05B  │ PARTIAL / DEGRADED  │ No reference node │ MEDIUM      │ UNRESOLVED_DB_   │
│ (Absence of │ (Incomplete coverage│ found in parsed   │             │ DEPENDENCY_RISK  │
│  Proof)     │  of repository code)│ files             │             │ (NEEDS_REVIEW)   │
├─────────────┼─────────────────────┼───────────────────┼─────────────┼──────────────────┤
│ 2. NEG-05C  │ PARTIAL / DEGRADED  │ Proven explicit   │ HIGH        │ CORRELATED_      │
│ (Proven Ref │ (Incomplete global  │ reference node for│ (Fixed)     │ PERSISTENCE_RISK │
│  in Partial)│  coverage)          │ target table      │             │ (CONFIRMED)      │
├─────────────┼─────────────────────┼───────────────────┼─────────────┼──────────────────┤
│ 3. NEG-05A+ │ COMPLETE            │ Zero reference    │ NONE        │ COMPOSITE        │
│ (Proof of   │ (100% of repository │ nodes found in    │ (Suppressed)│ CORRELATION      │
│  Absence)   │  code parsed)       │ entire codebase   │             │ SUPPRESSED       │
├─────────────┼─────────────────────┼───────────────────┼─────────────┼──────────────────┤
│ 4. NEG-05C  │ COMPLETE            │ Proven explicit   │ HIGH        │ CORRELATED_      │
│ (Proven Ref │ (100% of repository │ reference node for│ (Fixed)     │ PERSISTENCE_RISK │
│  in Complete│  code parsed)       │ target table      │             │ (CONFIRMED)      │
├─────────────┼─────────────────────┼───────────────────┼─────────────┼──────────────────┤
│ 5. NEG-05B  │ COMPLETE or         │ Dynamic / runtime │ MEDIUM      │ UNRESOLVED_DB_   │
│ (Dynamic    │ PARTIAL             │ expression (e.g.  │             │ DEPENDENCY_RISK  │
│  Ambiguity) │                     │ DB::table($var))  │             │ (NEEDS_REVIEW)   │
└─────────────┴─────────────────────┴───────────────────┴─────────────┴──────────────────┘
```

### Detailed Evaluation Logic:

1. **Scenario 1 (Partial Coverage + No Reference):**
   - *Epistemic Fact:* The extractor did not find a table reference, but unparsed files exist (due to dynamic imports or degraded parser). We have *absence of proof*, not proof of absence.
   - *Outcome:* Emits **`UNRESOLVED_DATABASE_DEPENDENCY_RISK`** (`Severity: MEDIUM`, `Confidence: NEEDS_REVIEW`).
2. **Scenario 2 (Partial Coverage + Explicit Reference):**
   - *Epistemic Fact:* Global coverage is partial, but for *this specific table*, an AST node deterministically references it (e.g. Model `$table = 'orders'`). Incomplete global coverage cannot invalidate an independently proven positive fact.
   - *Outcome:* Emits **`CORRELATED_PERSISTENCE_FAULT_RISK`** (`Severity: HIGH`, `Confidence: CONFIRMED` for static correlation, `ast_coverage = "PARTIAL_DYNAMIC"`).
3. **Scenario 3 (Complete Coverage + No Reference):**
   - *Epistemic Fact:* All repository source files were parsed 100%. No Eloquent model, Query Builder call, or raw SQL string references the missing table. We have **proof of absence** in static code.
   - *Outcome:* **Composite correlation is strictly SUPPRESSED.** The repository does not consume the drifted object. Native `LIVE_TABLE_MISSING` remains domain-isolated.
4. **Scenario 4 (Complete Coverage + Explicit Reference):**
   - *Epistemic Fact:* Full repository coverage confirms an explicit static reference to the drifted table.
   - *Outcome:* Emits **`CORRELATED_PERSISTENCE_FAULT_RISK`** (`Severity: HIGH`, `Confidence: CONFIRMED`, `ast_coverage = "COMPLETE"`).
5. **Scenario 5 (Dynamic / Ambiguous Table Reference):**
   - *Epistemic Fact:* AST encounters non-literal table references (e.g. `DB::table($tableName)` or string concatenation `DB::table(PREFIX . 'orders')`).
   - *Outcome:* Emits **`UNRESOLVED_DATABASE_DEPENDENCY_RISK`** (`Severity: MEDIUM`, `Confidence: NEEDS_REVIEW`), unless an independent deterministic static reference exists for that exact table.

> [!IMPORTANT]
> **Anti-Presumption Mandate:** Under no circumstances does a SQLite `DEPENDS_ON` graph edge or an environment `DB_DATABASE` declaration alone permit the inference of table consumption. Table consumption requires explicit AST node evidence.

---

## 3. Static Reference vs Runtime Activity: `CONFIRMED_STATIC_TABLE_REFERENCE`

To eliminate ambiguity, the term *active deterministic reference* is permanently deprecated and replaced by:

$$\mathbf{CONFIRMED\_STATIC\_TABLE\_REFERENCE}$$

### 3.1 What `CONFIRMED_STATIC_TABLE_REFERENCE` Proves
1. **Repository Graph Edge:** The application repository has a verified `DEPENDS_ON` relationship to the database schema in SQLite.
2. **Database Drift:** The database extractor confirmed `LIVE_TABLE_MISSING` or `LIVE_COLUMN_MISSING` in that schema.
3. **Static Syntax Proof:** The repository source code contains a deterministic AST node identifying the drifted table name:
   - Laravel Eloquent Model property: `protected $table = 'orders';`
   - Laravel Query Builder call: `DB::table('orders')->...`
   - Doctrine/Schema mapping: `#[ORM\Table(name: 'orders')]`
   - Literal SQL DML string: `SELECT ... FROM orders` or `INSERT INTO orders`

### 3.2 What `CONFIRMED_STATIC_TABLE_REFERENCE` Does NOT Prove
A static reference in source code **does not establish runtime execution or operational failure**:
- **Dead Code:** The reference may reside in a legacy class (e.g. `App\Legacy\OldOrderSync.php`) that is never instantiated, unmapped in the container, and never reached by any active HTTP route.
- **Conditional / Gated Branches:** The query may be guarded inside a feature toggle (`if (config('features.loyalty')) { ... }`) that is disabled in the sandbox environment.
- **Graceful Error Handling:** The query may execute inside a `try / catch (\Throwable $e)` block with an in-memory fallback, preventing fatal crashes.
- **Unused Models:** An Eloquent model file may exist in `app/Models/` from an unfinished feature or template boilerplate without active application invocation.

### 3.3 Locked Contract Attributes for NEG-05C:
```python
{
    "classification_code": "CORRELATED_PERSISTENCE_FAULT_RISK",
    "severity": "HIGH",                      # Fixed at HIGH by default
    "confidence": "CONFIRMED",               # Confirmed for STATIC CORRELATION only
    "causality_status": "NOT_ESTABLISHED",   # Runtime causality is NOT established
    "runtime_impact": "UNVERIFIED",          # Operational impact is unverified
    "correlation_metadata": {
        "ast_evidence_concept": "CONFIRMED_STATIC_TABLE_REFERENCE",
        "ast_node_type": "ELOQUENT_MODEL_DECLARATION",
        "ast_coverage": "COMPLETE",          # "COMPLETE" | "PARTIAL_DYNAMIC"
        "runtime_execution_proven": False
    }
}
```

---

## 4. CRITICAL Severity Escalation Boundary

### 4.1 Strict Exclusion from Phase H2.4-B

> [!CAUTION]
> **Ratified Decision:** **Automatic CRITICAL severity escalation for persistence faults is EXCLUDED from Phase H2.4-B.**
>
> In Phase H2.4-B, `CORRELATED_PERSISTENCE_FAULT_RISK` has a **strictly fixed severity of `HIGH`**.

### 4.2 Mandatory Evidence Gates for Future Boot-Path CRITICAL Escalation

If an automated CRITICAL escalation is implemented in a future phase (e.g. Phase H3 Runtime Governance), it must satisfy **all five mandatory evidence gates**:

1. **Verified Provider Registration:** The calling service provider must be explicitly registered in `config/app.php` (`providers` array) or `bootstrap/providers.php`.
2. **Mandatory Boot Invocation:** The query execution must occur inside the mandatory framework bootstrapping lifecycle (`register()` or `boot()` methods of the service provider).
3. **Unconditional Query Execution:** The query execution must be completely unconditional, or its condition must be independently proven true by static configuration (e.g. `APP_ENV=sandbox`).
4. **Absence of Neutralizing Error Handling:** The query must be unhandled (no `try/catch` catching `Throwable` or `PDOException`), guaranteeing that execution failure raises a fatal process crash.
5. **Deterministic Missing Object Link:** The fatal boot failure must be deterministically linked to the specific missing table reported by the database extractor.

### 4.3 Table-Name Heuristics Prohibition
Under no circumstances may a finding be escalated from `HIGH` to `CRITICAL` based on table naming heuristics (e.g. assuming that tables named `users`, `sessions`, `auth`, or `accounts` are critical). Such heuristics violate epistemic discipline and produce false-positive critical alarms.

---

## 5. Final Consistency Verification: The Nine Anchors

The implementation contract confirms that all nine foundational governance anchors remain 100% locked and verified:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        THE NINE GOVERNANCE ANCHORS (VERIFIED)                          │
├──────────────────────────────────┬─────────────────────────────────────────────────────┤
│ Anchor                           │ Ratified Specification Invariant                    │
├──────────────────────────────────┼─────────────────────────────────────────────────────┤
│ 1. 22 Native Drift Codes         │ Exactly 4 HTTP + 8 DB + 10 ENV. Verified 1:1.       │
│ 2. Domain Observations Decoupled │ Positive match outcomes isolated from drift findings│
│ 3. Composite Tier Separated      │ Composite findings isolated in composite_findings   │
│ 4. Injective Canonical URN       │ RFC 3986 percent-encoded Canonical JSON target dict │
│ 5. Deterministic Participants    │ Full 36-char UUIDs, deduplicated and sorted         │
│ 6. Source Absence Decoupled      │ SOURCE_UNAVAILABLE does not equal extractor crash   │
│ 7. Missing Config Blocks IN_SYNC │ Resource with missing primary config cannot be sync │
│ 8. Failure Isolation Preserved   │ Confirmed drift survives another domain's crash     │
│ 9. Zero Runtime Inferences       │ Static file absence never infers runtime death      │
└──────────────────────────────────┴─────────────────────────────────────────────────────┘
```

---

## 6. Implementation Regression Invariants for Test Suite

The test suite in `backend/tests/test_phase_h2_unified_classifier.py` must assert:

```python
# Invariant 1: Proof of Absence suppresses composite persistence finding
# Complete AST coverage with zero table references -> Zero composite finding emitted
assert not (complete_ast_coverage and zero_table_references and has_composite_persistence_finding), (
    "Violation: Proof of absence in complete AST must suppress composite correlation."
)

# Invariant 2: NEG-05C causality remains NOT_ESTABLISHED
# Correlated persistence fault risk must never assert runtime causality in H2.4-B
assert finding.correlation_metadata.get("causality_status") == "NOT_ESTABLISHED", (
    "Violation: Static AST table reference must not assert runtime causality."
)

# Invariant 3: CORRELATED_PERSISTENCE_FAULT_RISK severity is locked to HIGH
assert finding.severity == "HIGH", (
    "Violation: Persistence fault risk must not auto-escalate to CRITICAL in H2.4-B."
)

# Invariant 4: Incomplete parser coverage prevents COMPLETE audit completeness
assert not (has_incomplete_parser_coverage and audit_completeness == "COMPLETE"), (
    "Violation: Degraded or partial parser coverage cannot result in COMPLETE audit completeness."
)

# Invariant 5: SOURCE_UNAVAILABLE prevents IN_SYNC
assert not (has_source_unavailable and contract_status == "IN_SYNC"), (
    "Violation: Resource with SOURCE_UNAVAILABLE finding cannot be claimed as IN_SYNC."
)

# Invariant 6: NEEDS_REVIEW and UNVERIFIED prevent IN_SYNC
assert not (has_unverified_or_needs_review and contract_status == "IN_SYNC"), (
    "Violation: Ambiguous or unverified findings cannot qualify for IN_SYNC."
)
```

---

## 7. Remaining Limitations & Technical Debt

The locked baseline formally records the five accepted non-blocking technical debt items:

| Debt ID | Title | Domain | Current Mitigation in H2.4 | Target Resolution |
| :--- | :--- | :--- | :--- | :--- |
| **TD-H2.3-01** | Multiline & Quote State-Machine Parser | ENV | Live workspace has 0 multiline values. Synthetic errors trigger `DEGRADED`. | Post-H2 Hardening |
| **TD-H2.3-02** | Comprehensive File AST Evidence Hash | ALL | Digest defined as `Unified Finding & Domain Inventory Digest`. | Phase H2.5 / H2.6 |
| **TD-H2.1-01** | AST Dynamic Parameter Incomplete Extraction | HTTP | Dynamic route parameters assigned `UNVERIFIED` and excluded from alerts. | Post-H2 Hardening |
| **TD-H2.4-01** | Runtime Listener Port Observation Probe | COMPOSITE | Gateway $\longleftrightarrow$ ENV port mismatch marked `causality_status="NOT_ESTABLISHED"`. | Phase H3 (Runtime Governance) |
| **TD-H2.4-02** | Boot-Path AST Query Execution Analysis | COMPOSITE | Automated CRITICAL escalation excluded; persistence faults locked to `HIGH`. | Phase H3 (Runtime Governance) |

---

## 8. Explicit H2.4-B Authorization Recommendation

### **Verdict: GO — ARCHITECTURAL SPECIFICATION CLOSED & RATIFIED**

All design gates, mathematical invariants, graph paths, URN encoding formulas, AST correlation semantics, and epistemic boundaries are **100% resolved, mathematically closed, and ratified**:

1. **Complete AST Negative Evidence:** Explicitly handles all 5 AST coverage & reference states. Proof of absence under complete coverage suppresses composite correlation.
2. **Static Reference vs Runtime Activity:** Locked under `CONFIRMED_STATIC_TABLE_REFERENCE`, with `causality_status="NOT_ESTABLISHED"` and `runtime_impact="UNVERIFIED"`.
3. **CRITICAL Boundary:** Automatic CRITICAL escalation is excluded from H2.4-B; persistence faults are locked at `HIGH`. Table-name heuristics are strictly banned.
4. **Canonical Identity:** Injective Canonical JSON target encoding mathematically guarantees 0 collisions across all 4 domains.
5. **Epistemic Honesty:** Rule 3 is `SERVICE_CONFIGURATION_SOURCE_UNAVAILABLE` (`INFO`, `UNKNOWN` runtime health). Rule 1 is `POTENTIAL_SERVICE_PORT_MISMATCH` (`MEDIUM`, `NEEDS_REVIEW`). Rule 4 is formally deferred.
6. **Zero Side Effects:** Strictly zero code implemented, zero SQLite schema alterations, zero new tables, zero repository writes.

### Authorized Write Scope for Phase H2.4-B (Upon Authorization):
- `backend/app/domains/governance/classifier/unified_classifier.py`
- `backend/app/api/v1/router.py` (Register `GET /api/v1/workspaces/{workspace_id}/harness/unified-drift`)
- `backend/tests/test_phase_h2_unified_classifier.py`
- `document/PHASE_H2_4_B_IMPLEMENTATION_REPORT.md`
