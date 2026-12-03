# Phase H2.5-D.1-A.2 — Authorization Policy Consistency & ASGI Trust-Boundary Verification Report
## Gate D.1-A.2: Precedence Semantics, ASGI Provenance, Role Catalog Authority & LOCAL Threat Model

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.2  
**Architecture Authority:** ADR-021, ADR-040, ADR-049, ADR-059, ADR-060, Phase H1–H2.4-B.2, Phases H2.5-A through H2.5-D.1-A.1  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Mode:** STRICT READ-ONLY ARCHITECTURAL & SECURITY VERIFICATION  
**Date:** 2026-11-18  

---

## 1. Executive Summary & Verification Context

Phase H2.5-D.1-A.2 was executed as a **strict read-only architectural and security verification** to resolve underlying contradictions, assumptions, and security gaps identified during the H2.5-D.1-A.1 review.

### Strict Scope Adherence & Non-Mutation Attestation
- **Git HEAD Baseline:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Application Code Mutations:** Exactly **0 lines** modified.
- **Database / SQLite Mutations:** Exactly **0 mutations** executed against `.cockpit_data/cockpit.sqlite3`.
- **Baseline Revisions:** Anchor Gateway retains exactly Revision 1 (`is_active = 0`) and Revision 2 (`is_active = 1`). Revision 3 candidate creation remains **unexecuted**.
- **Managed Workspaces:** `C:\laragon\www\*` remains strictly untouched.

### Exact Files Inspected
1. `backend/app/api/v1/router.py` (lines 2914–3110: `get_current_user`, `get_current_actor`, `require_permission`, baseline endpoints)
2. `backend/app/main.py` (FastAPI initialization, middleware chain, lifespan bootstrap)
3. `backend/app/core/config.py` (Deployment profile, host/port bindings, configuration scopes)
4. `backend/app/core/security.py` (ActionRiskLevel registry, payload sanitization)
5. `backend/tests/test_phase_h2_5_baseline_lifecycle.py` (dependency override patterns and test fixtures)
6. `document/ADR_Reconciliation` (ADR-001 through ADR-060 canonical decision register)
7. `document/PHASE_H2_5_B_BASELINE_LIFECYCLE_DESIGN.md` (H2.5 design baseline)
8. `document/PHASE_H2_5_C_IMPLEMENTATION_REPORT.md` (H2.5-C implementation evidence)

---

## 2. Authorization Precedence & Conflict Verification

An empirical trace and execution test of `require_permission()` in `backend/app/api/v1/router.py` was conducted across 12 distinct identity and claim variations.

### 2.1 The Specific Conflict: Auditor with Viewer Role and Explicit Promote Permission
**Input Payload:**
```json
{
  "username": "auditor",
  "role": "viewer",
  "permissions": ["baseline:promote"]
}
```
- **Actual Runtime Outcome:** **ALLOWED (HTTP 200)**. The dependency returns actor `"auditor"` and authorizes execution of `POST /harness/baseline/promote`.
- **Root Cause Analysis:**
  1. In `require_permission()`:
     ```python
     user_permissions: set[str] = set()
     raw_perms = user.get("permissions")
     if raw_perms is not None:
         for p in raw_perms:
             user_permissions.add(p.strip())
     ```
     `user_permissions` is initialized with `{"baseline:promote"}`.
  2. Role evaluation then proceeds:
     ```python
     raw_role = user.get("role") or user.get("roles")
     ...
     user_permissions.update(ROLE_PERMISSIONS_CATALOG[role_key])
     ```
     `ROLE_PERMISSIONS_CATALOG["viewer"]` is defined as `set()`. The update operation executes `user_permissions.update(set())`, which leaves `user_permissions` unchanged as `{"baseline:promote"}`.
  3. Positive check:
     ```python
     if required_permission not in user_permissions:
         raise HTTPException(status_code=403, ...)
     ```
     Because `"baseline:promote"` is present, authorization succeeds.
- **Architectural Determination:**
  - `viewer` and `guest` are **NOT** explicit negative restrictions (guards). They are merely zero-privilege entries in an **additive union (OR) model**.
  - As a result, explicit permission claims **can and do override** the intended zero-privilege status of `viewer` or `guest`.
  - **Security Implication:** In an environment where `viewer` is intended to signify a read-only persona prohibited from mutating baselines, this behavior constitutes an **unintended privilege escalation**. Contradictory claims are silently merged rather than rejected.

### 2.2 Independent Verification of Permission Claims
- **Claim Provenance:** `permissions` claims inside `request.state.user` are **NOT independently verified or cryptographically signed** by the application.
- If an upstream token or untrusted claim generator places arbitrary strings into `permissions`, `require_permission()` trusts them verbatim.

### 2.3 Role Claim Collision: `role` vs. `roles`
The implementation uses:
```python
raw_role = user.get("role") or user.get("roles")
```
- **Outcome:** If both `role` and `roles` are present:
  - If `role` is truthy (e.g. `role: "viewer"`, `roles: ["operator"]`), `user.get("role")` returns `"viewer"`. The `roles` field is **silently shadowed and completely ignored**.
  - If `role` is falsy (e.g. `role: ""`, `roles: ["operator"]`), `user.get("roles")` is evaluated.
  - Conflicting `role` and `roles` claims are **NOT rejected with an error**. They resolve non-deterministically based on Python truthiness order.

### 2.4 Comprehensive Precedence Behavior Matrix

| Test Scenario | Input Claims | Target Operation | Actual Behavior | Security Evaluation |
| :--- | :--- | :--- | :--- | :--- |
| **Auditor with Viewer + Promote** | `role: "viewer"`, `perms: ["baseline:promote"]` | `baseline:promote` | **ALLOWED (200)** | **FAIL (Privilege Escalation):** Zero-privilege role overridden by unverified claim. |
| **Guest + Deactivate** | `role: "guest"`, `perms: ["baseline:deactivate"]` | `baseline:deactivate` | **ALLOWED (200)** | **FAIL (Privilege Escalation):** Guest granted destructive lifecycle right. |
| **Conflicting `role` vs `roles` (1)** | `role: "viewer"`, `roles: ["operator"]` | `baseline:promote` | **DENIED (403)** | **WARN:** `role` silently shadows `roles`. No explicit conflict detection. |
| **Conflicting `role` vs `roles` (2)** | `role: "operator"`, `roles: ["viewer"]` | `baseline:promote` | **ALLOWED (200)** | **WARN:** `role` silently shadows `roles`. |
| **Falsy `role` fallback** | `role: ""`, `roles: ["operator"]` | `baseline:promote` | **ALLOWED (200)** | **WARN:** Implicit fallback to `roles`. |
| **Explicit Revocation** | `is_operator: False`, `role: "operator"`, `perms: ["*"]` | `baseline:promote` | **DENIED (403)** | **PASS:** `is_operator: False` strictly overrides all claims. |
| **Unknown Role** | `role: "super_admin_custom"`, `perms: ["baseline:promote"]` | `baseline:promote` | **DENIED (403)** | **PASS:** Unknown role immediately fails closed. |
| **Non-String Permission** | `role: "operator"`, `perms: [123]` | `baseline:promote` | **DENIED (403)** | **PASS:** Malformed type rejected. |
| **Malformed Perms Type** | `role: "operator"`, `perms: 123` | `baseline:promote` | **DENIED (403)** | **PASS:** Malformed container rejected. |
| **Empty Perms with Viewer** | `role: "viewer"`, `perms: []` | `baseline:promote` | **DENIED (403)** | **PASS:** Zero-privilege fails closed. |
| **Empty Perms, No Role** | `role: None`, `perms: []` | `baseline:promote` | **DENIED (403)** | **PASS:** Zero claims fails closed. |

---

## 3. ASGI Principal Provenance Verification & Trust Boundary Reality

### 3.1 Codebase Inspection: `backend/app/main.py`
Inspection of `backend/app/main.py` reveals the following complete middleware registration:
```python
app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description="Hybrid Local-first Engineering Command Center (ADR-001 through ADR-056)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router)
```

### 3.2 Four-Layer Identity Distinction
To establish the exact trust boundary, the four identity layers are classified:

```
[External Client / Attacker]
       |
       | (1) Untrusted HTTP Request (Raw headers: X-Actor, X-Role, Authorization)
       v
[Reverse Proxy / Ingress Gateway (e.g. Nginx, Traefik, Envoy)]
       |
       | (2) Injected HTTP Request Headers (e.g. X-Forwarded-User, X-Remote-User)
       v
[Network Boundary / TCP Socket (:8765)]
       |
       | (3) ASGI Server (Uvicorn) -> ASGI scope dictionary
       |     * Starlette/FastAPI creates: scope["state"] = {}
       |     * MISSING: No ASGI Middleware parses headers or populates scope["state"]["user"]
       v
[FastAPI Request Execution]
       |
       | (4) request.state.user is ALWAYS None in live runtime
       v
[get_current_user Dependency]
       |
       +--> if user is None: RAISE HTTP 401 Unauthorized
```

1. **HTTP headers received from a client:** Completely untrusted. Correctly ignored by `get_current_user` and `require_permission`.
2. **Headers injected by a trusted reverse proxy:** HTTP headers transmitted over the network (e.g. `X-Forwarded-User`). An ordinary reverse proxy communicates exclusively via HTTP. **A reverse proxy CANNOT directly populate Python in-memory ASGI scope state.**
3. **ASGI middleware-generated `scope["state"]["user"]`:** In an ASGI application, translating HTTP headers or JWTs into `scope["state"]["user"]` requires an in-process Python ASGI middleware callable (e.g. `AuthenticationMiddleware`). **No such middleware exists anywhere in the codebase.**
4. **FastAPI `request.state.user`:** Reads from `scope["state"]["user"]`. Because step 3 does not exist, `request.state.user` is **always `None`** in any live server execution.

### 3.3 Reality vs. Architectural Assumption
- **Inspected Reality:** The reported "SERVER/SELF_HOSTED/CLOUD principal injection mechanism" **DOES NOT EXIST** in the codebase. It is strictly an **unimplemented architectural assumption**.
- **Test Reality:** In the test suite (`test_phase_h2_5_baseline_lifecycle.py`), authenticated identity is provided **exclusively via FastAPI dependency overrides**:
  ```python
  app.dependency_overrides[get_current_user] = lambda: {"username": "lead_operator", "role": "operator"}
  ```
- **Live Runtime Implication:** In a real running instance of Cockpit (`uvicorn app.main:app`), every direct HTTP request to `/candidate`, `/promote`, or `/deactivate` **unconditionally fails closed with `HTTP 401 Unauthorized`**. It is currently impossible for any human operator or automation to authenticate against a live deployed server without modifying the code or adding an ASGI authentication middleware.

---

## 4. Role Catalog Authority Verification

Inspection of `document/ADR_Reconciliation` and all governance documentation confirms:

### 4.1 Scope of ADR-060
ADR-060 (*Drift Baseline Lifecycle & Reconciliation Contract*) ratifies exactly five architectural decisions:
1. **Baseline Ground Truth Decoupling:** Decouples `Last Known Good Baseline` (`VALIDATED`) from `Audit Snapshot` and `Drift Evidence`.
2. **Baseline Lifecycle & Immutability:** Lifecycle states `CANDIDATE` $\to$ `VALIDATED` $\to$ `SUPERSEDED` / `INVALIDATED`, snapshot payload immutability, and state management via `is_active = False` in `ResourceConfig`.
3. **Concurrency & Atomicity Strategy:** SQLite `BEGIN IMMEDIATE` write lock serialization, local `_BASELINE_PROMOTION_LOCK` mutex (`HTTP 409 Conflict`), and re-verification of active baseline inside the lock.
4. **Database Triple-Comparison:** Triple-source schema comparison.
5. **Zero New Tables for H1/H2:** Storage reuse across existing tables.

### 4.2 Authority Classification of `ROLE_PERMISSIONS_CATALOG`
- ADR-060 contains **ZERO** mention of the roles `operator`, `governance_officer`, `lead_engineer`, `promoter`, `deactivator`, `author`, `viewer`, `guest`, or granular baseline permissions (`baseline:promote`, etc.).
- The catalog was authored directly inside `backend/app/api/v1/router.py` during Phase H2.5-D.1-A to replace an ad-hoc denylist.
- **Authoritative Classification:** **`Implementation-defined policy`**.
- It is **NOT** an ADR-ratified policy. Attributing RBAC authority to ADR-060 was an architectural inaccuracy.

---

## 5. LOCAL Deployment Threat Model Assessment

### 5.1 Deployment & Binding Configuration
From `backend/app/core/config.py`:
- `deployment_profile = DeploymentProfile.LOCAL`
- `host = "127.0.0.1"`
- `port = 8765`

From `backend/app/main.py`:
- `allow_origins = ["*"]`
- `allow_credentials = True`
- `allow_methods = ["*"]`
- `allow_headers = ["*"]`

### 5.2 Three-Tier Threat Assessment

```mermaid
flowchart LR
    subgraph ExternalNetwork ["External Network (WAN/LAN)"]
        RemoteAttacker["Remote Attacker"]
    end

    subgraph HostWorkstation ["Host Workstation (Engineer Machine)"]
        LocalProcess["Local Unprivileged Process / Malware"]
        WebBrowser["Web Browser (Engineer Browsing Web)"]
        MaliciousSite["https://evil.example.com"]
        
        subgraph CockpitProcess ["Cockpit Process (:8765)"]
            Loopback["127.0.0.1:8765"]
            CORS["CORSMiddleware (allow_origins=['*'])"]
            ReadOnlyEndpoints["/active, /history, /validate"]
            MutativeEndpoints["/candidate, /promote, /deactivate"]
        end
    end

    RemoteAttacker -- "TCP SYN (Blocked by loopback)" --> Loopback
    LocalProcess -- "Direct HTTP GET (Unrestricted)" --> ReadOnlyEndpoints
    MaliciousSite -- "fetch('http://127.0.0.1:8765/api/v1/...')" --> WebBrowser
    WebBrowser -- "Cross-Origin GET / POST (Permitted by wildcard CORS)" --> CORS
    CORS --> ReadOnlyEndpoints
```

1. **Remote Network Access (Isolation: VERIFIED):**
   Binding to `127.0.0.1` physically prevents connections from external machines across the network.
2. **Local Process Access (Isolation: UNPROTECTED):**
   Any process running locally under any user context on the workstation can connect to `127.0.0.1:8765` and invoke the unauthenticated read-only endpoints without credentials.
3. **Browser-Originated Cross-Origin Requests (Isolation: CRITICALLY COMPROMISED):**
   Because `main.py` sets `allow_origins=["*"]`, if an engineer is running Cockpit locally while browsing the web in Chrome or Firefox:
   - Any visited malicious webpage (e.g. `https://evil-site.com`) can execute asynchronous `fetch("http://127.0.0.1:8765/api/v1/workspaces/{id}/harness/baseline/history")` or `/active`.
   - The browser sends the request to `localhost:8765`.
   - Cockpit responds with `Access-Control-Allow-Origin: *`.
   - The malicious script in the browser reads the full JSON response, exfiltrating:
     - Local absolute repository directory paths.
     - Git commit SHAs, author emails, and branch names.
     - CCBH-1 baseline hashes and drift findings.
     - Cryptographic evidence digests and database schema metadata.

### 5.3 Threat Model Verdict
The current LOCAL policy is: **`Insufficiently specified`** (with an active, demonstrable cross-origin exfiltration vulnerability created by the combination of wildcard CORS and unauthenticated read-only endpoints).

---

## 6. Classified Security Findings

| Finding ID | Severity | Category | Summary Description |
| :---: | :---: | :--- | :--- |
| **SEC-H25-01** | **CRITICAL** | Architecture Gap | **Missing ASGI Authentication Middleware:** `request.state.user` is never set in real server runtime. Without an in-app ASGI middleware, upstream reverse proxies cannot inject identity into ASGI scope, causing all mutative endpoints to fail closed with HTTP 401 in production. |
| **SEC-H25-02** | **HIGH** | Information Disclosure | **Cross-Origin Telemetry Exfiltration via Wildcard CORS:** `CORSMiddleware` allows all origins (`*`) while `/active`, `/history`, and `/validate` are unauthenticated, allowing any malicious website visited by the engineer to exfiltrate baseline and repository telemetry. |
| **SEC-H25-03** | **HIGH** | Authorization Bypass | **Additive Permission Model Overrides Zero-Privilege Roles:** Explicit permissions in `permissions` are unioned with role permissions without negative restriction checks, allowing a user with `role: "viewer"` or `"guest"` to obtain promotion or deactivation rights. |
| **SEC-H25-04** | **MEDIUM** | Claim Integrity | **Non-Deterministic Shadowing of `roles` by `role`:** If an incoming claim provides both `role` and `roles`, the scalar `role` silently shadows `roles` without validation or collision rejection. |
| **SEC-H25-05** | **MEDIUM** | Governance Governance | **Overstated Architectural Authority:** `ROLE_PERMISSIONS_CATALOG` was incorrectly documented as an ADR-060 ratified standard; it is strictly an implementation-defined policy. |
| **SEC-H25-06** | **INFO** | Verification Success | **Verified Fail-Closed Controls:** Explicit revocation (`is_operator: False`), unknown roles, and malformed permissions claims consistently fail closed with HTTP 403. |
| **SEC-H25-07** | **INFO** | Data Integrity | **Zero Live Mutations:** Live database `.cockpit_data/cockpit.sqlite3` remains pristine with exactly Revisions 1 and 2. |

---

## 7. Exact Closure Conditions for Phase H2.5-D.1

Before Phase H2.5-D.1 can be unconditionally closed and H2.5-D.2 authorized, the following bounded remediations must be ratified:

1. **Enforce Role-Restricted Permission Union (Fix SEC-H25-03):**
   - Update `require_permission()` so that restricted roles (`viewer`, `guest`) act as strict boundary caps (e.g. `effective_permissions = user_permissions & ROLE_PERMISSIONS_CATALOG[role]` or explicit rejection if `role in {"viewer", "guest"}` attempts to assert mutative permissions).
2. **Reject Conflicting `role` vs `roles` Claims (Fix SEC-H25-04):**
   - If both `role` and `roles` are present in `request.state.user` and conflict, fail closed with `HTTP 403 Forbidden`.
3. **Restrict LOCAL CORS Origins (Fix SEC-H25-02):**
   - In `backend/app/main.py`, restrict `allow_origins` from wildcard `["*"]` to explicitly authorized local origins (e.g. `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:8765`, `http://127.0.0.1:8765`).
4. **Document Architectural Identity Provider Adapter (Fix SEC-H25-01):**
   - Explicitly document that an ASGI Authentication Middleware (or Reverse-Proxy Header Mapping Middleware) must be implemented before Cockpit is deployed in networked profiles (`SERVER`, `CLOUD`).
5. **Formally Reclassify Role Catalog (Fix SEC-H25-05):**
   - Ratify `ROLE_PERMISSIONS_CATALOG` as a **Domain G Harness Governance Specification** rather than citing ADR-060.

---

## 8. Confirmation of Strict Non-Mutation

- **Application code modified:** `0` files.
- **Database schema modified:** `0` tables.
- **SQLite records modified:** `0` records.
- **Candidate baselines created:** `0`.
- **Managed repositories modified:** `0` files in `C:\laragon\www\*`.
- **H2.5-D.2 Multi-Process Concurrency Stress Testing:** **NOT STARTED** (held pending gate review).
