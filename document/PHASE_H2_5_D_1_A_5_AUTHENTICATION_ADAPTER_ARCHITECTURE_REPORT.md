# Phase H2.5-D.1-A.5 — Trusted ASGI Authentication Adapter Architecture Audit & Design Report
## Gate D.1-A.5: Architectural Contract, Runtime Request Lifecycle, Trust Boundaries & Profile-Separated Identity Strategy

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.5  
**Mode:** STRICT READ-ONLY ARCHITECTURAL AUDIT & DESIGN  
**Architecture Authority:** ADR-021, ADR-040, ADR-049, ADR-059, ADR-060, Phases H1–H2.4-B.2, Phases H2.5-A through H2.5-D.1-A.4  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Date:** 2026-11-18  

---

## 1. Executive Summary

Phase H2.5-D.1-A.5 resolves the fundamental architectural gap identified in Phase H2.5-D.1-A.2 (**SEC-H25-01: Missing ASGI Authentication Middleware**). 

While Phase H2.5-D.1-A.3 successfully locked the authorization evaluation contract and Phase H2.5-D.1-A.4 hardened the LOCAL CORS boundary, the application currently lacks an internal authentication pipeline capable of establishing a trusted principal in `request.state.user`. In a live standalone server, every call to mutative baseline endpoints unconditionally returns `HTTP 401 Unauthorized` because `request.state.user` is never populated.

This document establishes the **formal architectural design, trust boundary definitions, and profile-separated implementation contract** for the future ASGI Authentication Adapter without executing application source-code mutations, database writes, or workspace modifications.

---

## 2. Scope & Non-Mutation Attestation

### 2.1 Scope Compliance
- **Mode:** STRICT READ-ONLY ARCHITECTURAL AUDIT & DESIGN.
- **Application Source Files Modified:** Exactly **0 files** (0 lines modified).
- **Package Installations / Updates:** **0 packages** installed.
- **Database / Schema Mutations:** **0 migrations, 0 records modified** in `.cockpit_data/cockpit.sqlite3`.
- **Baseline Lifecycle Operations:** **0 candidate creations, 0 promotions, 0 deactivations**.
- **Managed Repositories (`C:\laragon\www\*`):** **0 file mutations**.
- **Execution Gate Status:** H2.5-D.2 (Concurrency) and H2.5-D.3 (Candidate Capture) remain **HELD**.

### 2.2 Working-Tree Integrity Baseline
- **Git HEAD:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Pre-Existing Dirty State:** The repository working tree contains pre-existing modifications and untracked artifacts from Phase C, H1, H2.1–H2.4, H2.5-D.1-A.3, and A.4. These were preserved in their exact pre-existing states.
- **A.5 Modifications:** Exactly **0 source-code modifications**. Only the architectural report document and artifact were generated.

---

## 3. Investigation A — Existing Authentication Architecture Inventory

A comprehensive inspection of the backend source code, configuration models, dependencies, and runtime lifecycle hooks establishes the following empirical reality:

### 3.1 Ten Architectural Questions & Empirical Evidence

```
===================================================================================================================
#   Architectural Question                                    Empirical Finding & Code Evidence
===================================================================================================================
1   Does an authentication mechanism currently exist?        [VERIFIED FACT: NO]
                                                              No authentication engine, middleware, or handler exists.
2   Is there an IdP, token issuer, or session manager?       [VERIFIED FACT: NO]
                                                              No OAuth2 server, OIDC client, session store, or IdP exists.
3   Does any ASGI middleware populate request.state.user?    [VERIFIED FACT: NO]
                                                              In backend/app/main.py, only CORSMiddleware is mounted.
4   Is there a verified JWT validation path?                 [VERIFIED FACT: NO]
                                                              No JWT validation functions exist. No JWT library is installed.
5   Are issuer, audience, alg, exp, or keys validated?       [VERIFIED FACT: NO]
                                                              Zero claim verification or cryptographic key discovery logic.
6   Is there a trusted session-cookie mechanism?             [VERIFIED FACT: NO]
                                                              No session cookie signing, encryption, or validation exists.
7   Are there existing user and role database records?        [VERIFIED FACT: NO]
                                                              backend/app/db/models.py has no User, Account, or Role tables.
8   Is authz data sourced from server-side authority?        [VERIFIED FACT: NO]
                                                              require_permission reads directly from unanchored request.state.user.
9   Can a reverse proxy currently establish identity?        [VERIFIED FACT: NO]
                                                              Cockpit lacks any middleware to extract or verify proxy headers.
10  Difference between test overrides and runtime auth?      [VERIFIED FACT: CRITICAL DISPARITY]
                                                              Tests use app.dependency_overrides[get_current_user] = lambda: {...}.
                                                              In actual runtime, overrides are empty; request.state.user is None;
                                                              all mutative requests fail closed with HTTP 401 Unauthorized.
===================================================================================================================
```

### 3.2 Dependency & Package Declarations (`pyproject.toml`)
Inspection of `backend/pyproject.toml` and `backend/requirements.txt` confirms:
- **Declared:** `fastapi`, `uvicorn[standard]`, `sqlalchemy`, `aiosqlite`, `pydantic`, `pydantic-settings`, `psutil`.
- **Absent:** Zero security/crypto packages: no `pyjwt`, no `python-jose`, no `authlib`, no `cryptography`, no `passlib`, no `itsdangerous`.
- **Installed Packages:** Direct inspection of `backend/.venv` via `pip list` confirms no JWT or cryptographic authentication libraries are present in the virtual environment.

### 3.3 Database Models (`backend/app/db/models.py`)
The database contains eleven canonical tables: `workspaces`, `resources`, `workspace_resources`, `resource_relationships`, `resource_configs`, `resource_current_states`, `historical_events`, `monitoring_snapshots`, `alerts`, `audit_logs`, and `engineering_sessions`.
- `audit_logs` and `historical_events` record an `actor` string (e.g. `actor = "local_dev"`), but there is **no persistent user, principal, credential, or RBAC table** in SQLite.
- `engineering_sessions` tracks contextual developer tasks (git snapshots, prompts, handoff notes), not user authentication sessions.

---

## 4. Investigation B — Trusted Principal Contract

The hardened authorization contract established in Phase H2.5-D.1-A.3 must remain completely intact. The purpose of the Authentication Adapter is to populate `request.state.user` with a verified `TrustedPrincipal` dictionary before request processing reaches the endpoint dependencies.

### 4.1 Principal Attribute Contract

| Principal Attribute | Classification | Source of Truth | Validation & Enforcement |
| :--- | :--- | :--- | :--- |
| **`sub` (Subject ID)** | Mandatory | IdP claim or local system | Non-empty string uniquely identifying the principal. |
| **`username`** | Mandatory | IdP claim / OS user / account | Non-empty string used for audit logging (`actor`). |
| **`role` / `roles`** | Mandatory | Server-side role mapping | Mapped strictly to canonical catalog (`operator`, `lead_engineer`, `promoter`, `deactivator`, `author`, `viewer`, `guest`). The adapter must emit identical values for `role` and `roles` to prevent collision rejection. |
| **`permissions`** | Optional | Derived server-side | Bounded strictly by `role_envelope` under A.3 rules. Caller-controlled permissions are discarded or validated against allowable envelope. |
| **`is_operator`** | Mandatory | Server-side authority | Boolean. If `False`, immediately triggers A.3 explicit revocation (HTTP 403). |
| **`auth_method`** | Mandatory (Audit) | Adapter provenance | Enum: `LOCAL_TOKEN`, `LOCAL_SESSION`, `PROXY_HMAC`, `OIDC_BEARER`. |
| **`issuer` (`iss`)** | Mandatory (Networked) | Verified Token / Proxy | Must match configured `settings.auth_trusted_issuer`. |
| **`audience` (`aud`)** | Mandatory (Networked) | Verified Token | Must match configured `settings.auth_expected_audience`. |
| **`expires_at` (`exp`)** | Mandatory | Token / Session timestamp | Validated by adapter; expired credentials rejected with HTTP 401. |
| **`authenticated_at`** | Optional (Audit) | Token / Session timestamp | Records when authentication occurred. |

### 4.2 Adapter-to-Authorization Handshake
The adapter populates ASGI `scope["state"]["user"]` directly during middleware execution:
```python
# In ASGI Authentication Middleware (Conceptual Contract)
scope["state"]["user"] = {
    "sub": validated_claims["sub"],
    "username": validated_claims["username"],
    "role": primary_role,
    "roles": mapped_roles_list,
    "permissions": role_envelope_permissions,
    "is_operator": is_operator_flag,
    "auth_method": auth_method_identifier,
}
```
Because `get_current_user(request: Request)` extracts `getattr(request.state, "user", None)`, this dictionary flows seamlessly into `require_permission()` without modifying a single line of A.3 authorization logic.

---

## 5. Investigation C — Authentication Architecture Options

Four candidate authentication patterns were evaluated against repository constraints, operational complexity, and security guarantees:

```mermaid
flowchart TD
    subgraph Option1 ["Option 1: Local-Only Workstation Token (LOCAL Profile)"]
        WorkstationSecret[".cockpit_data/local_token (chmod 600)"] --> LocalMiddleware["LocalTokenAuthMiddleware"]
        FrontendLocal["Cockpit Frontend (:5175)"] -- "Authorization: Bearer <local_token>" --> LocalMiddleware
        LocalMiddleware --> StateUser1["scope['state']['user']"]
    end

    subgraph Option2 ["Option 2: Trusted Reverse-Proxy HMAC (SERVER Profile)"]
        ReverseProxy["Reverse Proxy (Nginx / Traefik / OAuth2-Proxy)"]
        ReverseProxy -- "X-Cockpit-User + HMAC Signature" --> ProxyMiddleware["ProxyHMACAuthMiddleware"]
        ProxyMiddleware --> StateUser2["scope['state']['user']"]
    end

    subgraph Option3 ["Option 3: OIDC Bearer Token Validation (CLOUD Profile)"]
        IdP["Enterprise OIDC Provider (Keycloak / Okta / Google)"]
        JWKS["/.well-known/jwks.json"] --> OIDCMiddleware["OIDCAuthMiddleware"]
        ClientToken["Authorization: Bearer <JWT>"] --> OIDCMiddleware
        OIDCMiddleware --> StateUser3["scope['state']['user']"]
    end
```

### 5.1 Comparative Architecture Evaluation

| Criterion | Option 1: Local Workstation Token | Option 2: Reverse-Proxy HMAC Header | Option 3: OIDC Bearer Token (JWKS) | Option 4: Unverified Header Forwarding |
| :--- | :--- | :--- | :--- | :--- |
| **Primary Deployment** | `LOCAL` | `SERVER` / `SELF_HOSTED` | `CLOUD` / Enterprise | **REJECTED (INSECURE)** |
| **Trust Anchor** | Workstation filesystem file | Pre-shared HMAC key (`proxy_secret`) | IdP Cryptographic Keypair (JWKS) | None (Untrusted client input) |
| **Credential Transport** | `Authorization: Bearer <local_token>` | `X-Cockpit-Identity` + `X-Cockpit-HMAC` | `Authorization: Bearer <JWT>` | `X-User`, `X-Role`, etc. |
| **Signature Validation** | Constant-time string comparison | HMAC-SHA256 signature verification | RS256/ES256 cryptographic verification | **None (Easily Spoofed)** |
| **Role Provenance** | System configuration (`config.py`) | Server-side mapping from proxy groups | Server-side mapping from JWT claims | Client-asserted claims |
| **External Dependencies** | Zero external packages | Standard library `hmac`, `hashlib` | Requires `pyjwt[crypto]` + network access | Zero |
| **Implementation Complexity** | Low (Self-contained) | Medium (Proxy configuration required) | High (IdP configuration, JWKS caching) | Trivial (but catastrophic risk) |
| **Security Verdict** | **APPROVED for LOCAL** | **APPROVED for SERVER** | **APPROVED for CLOUD** | **STRICTLY PROHIBITED** |

### 5.2 Explicit Rejection of Header-Only Forwarding
Any design that relies on unauthenticated, unsigned HTTP headers (such as `X-User`, `X-Actor`, `X-Operator-Principal`, or `X-Role`) without cryptographic signature verification or strict mutual TLS is **EXPLICITLY REJECTED**. An attacker or unauthorized process could trivially bypass all authentication by transmitting arbitrary header strings.

---

## 6. Investigation D — Deployment Profile Separation

In accordance with ADR-040, security requirements are strictly bifurcated by deployment profile:

### 6.1 `DeploymentProfile.LOCAL` (Workstation Developer Profile)
- **Binding:** `127.0.0.1:8765` (loopback only).
- **Topology:** Single-user workstation running alongside Laragon and Docker.
- **Identity Mechanism:** **Local Workstation Developer Token**.
  - On first boot, Cockpit generates a cryptographically secure 256-bit token stored in `.cockpit_data/local_token` (file permissions restricted to current OS user).
  - The Cockpit frontend reads the token via Vite proxy / local initial bootstrap, or the engineer provides it via local environment / UI prompt.
  - The frontend attaches `Authorization: Bearer <local_token>` to all mutative baseline requests.
  - In-process `LocalAuthMiddleware` verifies the token using `hmac.compare_digest`.
  - Roles and permissions are sourced strictly from `settings.local_operator_role` (defaults to `operator`).
- **Read-Only Endpoints:** Remain accessible on loopback without tokens, protected against browser cross-origin exfiltration by the hardened CORS allowlist (A.4).

### 6.2 `DeploymentProfile.SERVER` (Multi-User On-Premise Profile)
- **Binding:** Private network interface or container bridge behind an enterprise reverse proxy.
- **Topology:** Shared developer team server.
- **Identity Mechanism:** **Signed Proxy HMAC Header Adapter**.
  - The reverse proxy (e.g. Traefik or Nginx with OAuth2-Proxy/Authentik) authenticates the user.
  - The proxy injects `X-Cockpit-Identity: base64(json({sub, username, groups, exp}))`.
  - The proxy signs the identity payload: `X-Cockpit-Signature: hex(hmac_sha256(identity, proxy_shared_secret))`.
  - `ProxyHMACAuthMiddleware` validates the signature, rejects expired payloads, maps enterprise groups to Domain G roles, and populates `scope["state"]["user"]`.
- **Read-Only Endpoints:** Restricted to authenticated principals carrying the `baseline:read` permission. Anonymous access is strictly prohibited.

### 6.3 `DeploymentProfile.CLOUD` (Multi-Tenant Cloud Profile)
- **Binding:** Container environment behind Cloud Ingress.
- **Topology:** Managed cloud deployment with external Identity Provider.
- **Identity Mechanism:** **OIDC Bearer Token (JWKS) Adapter**.
  - Frontend or API client authenticates against external IdP (e.g. Keycloak, Auth0, Google Workspace) via OAuth2 Authorization Code Flow with PKCE.
  - Client transmits JWT in `Authorization: Bearer <token>`.
  - `OIDCAuthMiddleware` validates signature via cached JWKS, checks `iss`, `aud`, and `exp`, extracts claims, maps roles, and populates `scope["state"]["user"]`.
- **Read-Only Endpoints:** Strictly gated behind authenticated reader tokens (`baseline:read`).

---

## 7. Investigation E — Threat Model & Residual Risk Matrix

Fifteen critical threat vectors were systematically evaluated across the request lifecycle:

| Threat ID | Threat Description | Attack Vector / Path | Preventive Control | Current Posture | Residual Risk Posture |
| :---: | :--- | :--- | :--- | :---: | :---: |
| **T-01** | Forged Identity Headers | Attacker transmits `X-Actor: root` via HTTP | Zero trust in client headers; ignored by router | **Mitigated (A.3)** | None |
| **T-02** | Forged / Unsigned Token | Attacker sends `alg: none` or self-signed token | Cryptographic HMAC / RS256 signature verification | Unimplemented | Mitigated in design |
| **T-03** | Token Wrong Issuer / Audience | Token from different app reused against Cockpit | Explicit assertion of `iss` and `aud` configuration | Unimplemented | Mitigated in design |
| **T-04** | Expired Token Replay | Stolen token replayed after expiration | Strict `exp` validation with $\le 60$s clock skew | Unimplemented | Mitigated in design |
| **T-05** | Key Rotation Stale Keys | IdP rotates public keys; auth fails | Background JWKS cache with TTL and auto-refresh | Unimplemented | Mitigated in design |
| **T-06** | Role Claim Escalation | Attacker modifies role claims in token | Signature verification; server-side role mapping | **Mitigated (A.3)** | Mitigated in design |
| **T-07** | Permission Escalation | Attacker injects `baseline:promote` in claims | Role envelope capping (A.3); perms derived server-side | **Mitigated (A.3)** | None |
| **T-08** | Direct Backend Bypass | Attacker connects to port 8765 bypassing proxy | Shared secret HMAC signature validation on proxy headers | Unimplemented | Mitigated in design |
| **T-09** | Session Theft & Replay | Stolen local token / bearer credential | TLS mandatory in SERVER/CLOUD; token lifetime bounded | Unimplemented | Low / Accepted in LOCAL |
| **T-10** | CSRF via Browser Cookies | Malicious site triggers mutation via cookie | Bearer token architecture (no ambient credentials); CORS allowlist | **Mitigated (A.4)** | None |
| **T-11** | CORS Misconfiguration | Malicious website reads baseline telemetry | Explicit origin allowlist (5175, 8765) without wildcard | **Mitigated (A.4)** | None |
| **T-12** | Identity Provider Outage | IdP unavailable; authentication stalls | Fail-closed with HTTP 503; cached JWKS for active tokens | Unimplemented | Managed in design |
| **T-13** | Missing / Malformed Principal | Request lacks auth or claims malformed | Fail-closed with HTTP 401 (missing) or HTTP 403 (malformed) | **Mitigated (A.3)** | None |
| **T-14** | Middleware Ordering Fault | Route executes before auth middleware | Explicit ASGI middleware stack ordering in `main.py` | Unimplemented | Controlled in design |
| **T-15** | Test Fixtures Masking Real Auth | Tests pass via overrides while prod auth fails | End-to-end integration tests without dependency overrides | **Identified** | Resolved in test plan |

---

## 8. Investigation F — Endpoint Compatibility Matrix

The compatibility of all baseline endpoints with the proposed Authentication Adapter is established below:

| Endpoint Path | Method | Operation Type | Current Auth & Authz | Proposed LOCAL Behavior | Proposed SERVER/CLOUD Behavior |
| :--- | :---: | :--- | :--- | :--- | :--- |
| `/workspaces/{id}/harness/baseline/candidate` | POST | Baseline Candidate Creation | `Depends(get_candidate_operator)` (`baseline:candidate:create`) | Requires valid Local Token; maps to `operator` | Requires authenticated session; requires `baseline:candidate:create` |
| `/workspaces/{id}/harness/baseline/validate` | POST | Candidate Audit & Gating | `Depends(get_db)` (Read-only audit) | Public on loopback (protected by CORS allowlist) | Requires authenticated reader session (`baseline:read`) |
| `/workspaces/{id}/harness/baseline/promote` | POST | Active Baseline Promotion | `Depends(get_promote_operator)` (`baseline:promote`) | Requires valid Local Token; maps to `operator` | Requires authenticated promoter session (`baseline:promote`) |
| `/workspaces/{id}/harness/baseline/active` | GET | Active Baseline Query | `Depends(get_db)` (Read-only query) | Public on loopback (protected by CORS allowlist) | Requires authenticated reader session (`baseline:read`) |
| `/workspaces/{id}/harness/baseline/deactivate` | POST | Baseline Deactivation | `Depends(get_deactivate_operator)` (`baseline:deactivate`) | Requires valid Local Token; maps to `operator` | Requires authenticated deactivator session (`baseline:deactivate`) |
| `/workspaces/{id}/harness/baseline/history` | GET | Revision History Query | `Depends(get_db)` (Read-only query) | Public on loopback (protected by CORS allowlist) | Requires authenticated reader session (`baseline:read`) |

---

## 9. Architectural Decision Recommendation

Based on the verified reality of the Engineering Cockpit codebase (single-workstation primary deployment, zero external cryptographic libraries currently installed, ADR-040 local-first architectural mandate):

### 9.1 Recommended Architecture: Phased Dual-Adapter Pattern
1. **Phase 1 (LOCAL Profile — Immediate Need):** Implement the **Local Workstation Developer Token Adapter**.
   - Zero external library dependencies (uses Python standard library `secrets`, `hmac`).
   - Automatically generates a local token in `.cockpit_data/local_token` on startup.
   - ASGI `LocalAuthMiddleware` extracts `Authorization: Bearer <token>`, validates via `hmac.compare_digest`, and injects the canonical `operator` principal into `scope["state"]["user"]`.
   - Immediately enables live standalone testing and frontend mutation execution without requiring third-party identity infrastructure.
2. **Phase 2 (SERVER / CLOUD Profiles — Future Enterprise Need):** Implement the **Pluggable Identity Provider Adapter**.
   - Configurable via `settings.auth_adapter_type` (`LOCAL`, `PROXY_HMAC`, `OIDC`).
   - In `PROXY_HMAC` mode, validates reverse-proxy HMAC signatures.
   - In `OIDC` mode, validates bearer JWTs against external IdP JWKS.

---

## 10. Unresolved Decisions & External Dependencies

The following architectural decisions are identified as **UNRESOLVED** and must be ratified prior to enterprise multi-user implementation:

| Decision Item | Nature of Dependency | Impacted Profile | Required Resolution |
| :--- | :--- | :---: | :--- |
| **Enterprise Identity Provider Selection** | External Corporate Infrastructure | SERVER / CLOUD | Identify corporate IdP (Keycloak vs. Google Workspace vs. Okta). |
| **Corporate Group-to-Role Mapping** | Governance Policy | SERVER / CLOUD | Ratify mapping between corporate Active Directory groups and Domain G roles. |
| **Cryptographic Library Selection** | Package Dependency | SERVER / CLOUD | Approve installation of `pyjwt[crypto]` or `authlib` in `pyproject.toml`. |
| **Frontend Local Token Storage** | Frontend UX Architecture | LOCAL | Decide whether frontend reads token via local dev config or prompts user. |

---

## 11. Proposed Implementation Boundaries for Future Implementation Gate

When Phase H2.5-D.1-A.5 is subsequently authorized for implementation, the execution must be strictly bounded by the following criteria:

### 11.1 Allowed Files for Implementation
1. `backend/app/core/config.py` (add `auth_token_path`, `auth_adapter_type` settings).
2. `backend/app/core/auth_adapter.py` (new isolated module: `LocalAuthMiddleware`, `TrustedPrincipal`).
3. `backend/app/main.py` (mount `LocalAuthMiddleware` in ASGI pipeline).
4. `backend/tests/test_phase_h2_5_auth_adapter.py` (new targeted test file).

### 11.2 Strictly Forbidden Changes
- **Zero changes to `backend/app/api/v1/router.py`:** The A.3 authorization contract is locked.
- **Zero changes to `baseline_service.py` or `canonical_hasher.py`**.
- **Zero database migrations or SQLite persistent mutations**.
- **Zero workspace file modifications**.

### 11.3 Test Strategy for Implementation
- Unit tests verifying token generation, constant-time validation, and expiry.
- Integration tests executing live HTTP calls against `/candidate`, `/promote`, and `/deactivate` **without dependency overrides**, asserting HTTP 200 with valid local token and HTTP 401 with missing/invalid token.
- Regression verification ensuring all 116 Domain G tests remain 100% green.

---

## 12. Final Gate Verdict

$$\mathbf{READY\_FOR\_IMPLEMENTATION\_DESIGN\_LOCK}$$

### Verdict Rationale:
1. The actual authentication state of the application has been exhaustively proven from source evidence (currently unintegrated in live runtime).
2. The missing principal injection path is precisely identified at the ASGI scope boundary (`scope["state"]["user"]`).
3. The trust boundary is formally documented, explicitly rejecting insecure header spoofing shortcuts.
4. The proposed principal contract is 100% compatible with the locked A.3 authorization engine.
5. Deployment profile requirements are cleanly separated (LOCAL vs. SERVER vs. CLOUD).
6. A defensible, zero-dependency local adapter design is recommended for LOCAL profile, accompanied by clear enterprise options for networked profiles.
7. Application code, SQLite records, schema, and managed workspaces remain **100% untouched (zero mutations)**.

**H2.5-D.2 (Concurrency Stress Testing) and H2.5-D.3 (Candidate Capture) remain strictly HELD.**
