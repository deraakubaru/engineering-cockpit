# Phase H2.5-D.1-A.4 — LOCAL Security Boundary Hardening Report
## Gate D.1-A.4: Empirical Frontend Origin Discovery, CORS Allowlist Hardening & Read-Only Exposure Threat Model

**Project:** Engineering Cockpit — Domain G (Autonomous Engineering Harness Governance)  
**Phase:** H2.5-D.1-A.4  
**Architecture Authority:** ADR-021, ADR-040, ADR-049, ADR-059, ADR-060, Phase H1–H2.4-B.2, Phases H2.5-A through H2.5-D.1-A.3.1  
**Target Workspace:** `anyar-retail-daily-app` (`3a4ecffb-f52a-496a-9f6e-01138c1f31f5`)  
**Anchor Gateway:** `local-sandbox-gateway` (`7b0502bf-5b9f-4931-acb7-fe5a48f8538f`)  
**Mode:** BOUNDED IMPLEMENTATION & THREAT-MODEL AUDIT  
**Date:** 2026-11-18  

---

## 1. Executive Summary & Scope Attestation

Phase H2.5-D.1-A.4 was executed to remediate **SEC-H25-02 (Wildcard CORS on Read-Only Endpoints)** and establish a formal, defensible threat model for LOCAL deployment without expanding scope into authentication adapters (deferred to A.5) or touching the completed authorization evaluation logic from A.3.

### Strict Scope & Non-Mutation Attestation
- **Git HEAD Baseline:** `5667ac9bec2fde6c6c764abf51043ce8529b6b09`
- **Production Files Modified:** Exactly **2 files**:
  1. [`backend/app/core/config.py`](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/core/config.py) (added `cors_origins` configuration field to `CockpitSettings`)
  2. [`backend/app/main.py`](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/app/main.py) (replaced `allow_origins=["*"]` with `allow_origins=settings.cors_origins`)
- **Test Files Modified:** Exactly **1 file**:
  - [`backend/tests/test_phase_h2_5_baseline_lifecycle.py`](file:///c:/Users/IT-DEVELOPMENT/Documents/Engineering%20Cockpit/backend/tests/test_phase_h2_5_baseline_lifecycle.py) (added `test_auth_18` and `test_auth_19`)
- **Components Untouched (Zero Mutation):**
  - `backend/app/api/v1/router.py`: Untouched (A.3 contracts preserved).
  - `baseline_service.py`, `canonical_hasher.py`, extractors, classifiers: Untouched.
  - SQLite persistent database (`.cockpit_data/cockpit.sqlite3`): **0 record mutations, 0 migrations**.
  - Managed repositories in `C:\laragon\www\*`: **0 file mutations**.
- **Gate Status:** D.2 (Multi-process Concurrency) and D.3 (Candidate Capture) remain **HELD**.

---

## 2. Empirical Frontend Origin Discovery

Rather than guessing standard developer ports (such as 3000 or 5173), direct inspection of the frontend repository configuration was conducted.

### 2.1 Configuration Evidence
1. **`frontend/vite.config.ts`:**
   ```typescript
   export default defineConfig({
     plugins: [react()],
     server: {
       port: 5175,
       proxy: {
         '/api': {
           target: 'http://127.0.0.1:8765',
           changeOrigin: true,
         },
       },
     },
   })
   ```
2. **`frontend/package.json`:**
   ```json
   "scripts": {
     "dev": "vite --port 5175",
     "preview": "vite preview --port 5175",
     ...
   }
   ```
3. **Frontend API Invocations:**
   - `frontend/src/lib/api.ts`: `const API_BASE = 'http://127.0.0.1:8765/api/v1';`
   - `frontend/src/App.tsx`: `new EventSource('http://127.0.0.1:8765/api/v1/stream/events');`
   - `frontend/src/components/LiveLogViewer.tsx`: `new EventSource('http://127.0.0.1:8765/api/v1/stream/logs?...');`

### 2.2 Discovered Origin Inventory
The empirical runtime origins required for Engineering Cockpit operation are:
- `http://localhost:5175` (Frontend dev/preview server accessed via `localhost`)
- `http://127.0.0.1:5175` (Frontend dev/preview server accessed via IPv4 loopback)
- `http://localhost:8765` (Backend FastAPI Swagger UI/OpenAPI docs accessed via `localhost`)
- `http://127.0.0.1:8765` (Backend FastAPI Swagger UI/OpenAPI docs accessed via IPv4 loopback)

---

## 3. CORS Allowlist Implementation & Hardening

### 3.1 Architectural Changes
In `backend/app/core/config.py`:
```python
class CockpitSettings(BaseModel):
    ...
    host: str = "127.0.0.1"
    port: int = 8765
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5175",
            "http://127.0.0.1:5175",
            "http://localhost:8765",
            "http://127.0.0.1:8765",
        ]
    )
```

In `backend/app/main.py`:
```python
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
```

### 3.2 Security Implications & Standards Compliance
1. **Elimination of Wildcard Reflection:** External origins (e.g. `https://evil.example.com`) no longer receive `Access-Control-Allow-Origin` headers. The browser's Same-Origin Policy (SOP) strictly forbids the calling page from reading the response.
2. **Preflight OPTIONS Blocking:** Disallowed origins attempting preflight OPTIONS requests fail with `HTTP 400 Bad Request` without an allow-origin header.
3. **Credentials Safety:** Starlette and modern W3C Fetch standards prohibit `Access-Control-Allow-Credentials: true` with wildcard `*`. By replacing `*` with an explicit origin allowlist, credentials and cookies can be safely handled without browser policy violations.

---

## 4. Read-Only Endpoint Exposure & LOCAL Threat Model Assessment

### 4.1 Endpoint Inventory Under Evaluation
- `POST /workspaces/{id}/harness/baseline/validate` (Read-only gating report)
- `GET /workspaces/{id}/harness/baseline/active` (Read-only active baseline snapshot)
- `GET /workspaces/{id}/harness/baseline/history` (Read-only revision history and events)

### 4.2 Comprehensive 3-Tier Threat Vector Analysis

```mermaid
flowchart TD
    subgraph Vector1 ["Threat Vector 1: Remote Network Attacker (WAN / LAN)"]
        Remote["Remote Machine (192.168.x.x / Public Internet)"]
        Loopback["127.0.0.1:8765 Binding"]
        Remote -- "TCP SYN" --> Loopback
        Loopback -- "RST / Connection Refused" --> Remote
    end

    subgraph Vector2 ["Threat Vector 2: Browser Cross-Origin (Drive-By / Malicious Site)"]
        MalWeb["https://evil.example.com"]
        Browser["Engineer's Web Browser"]
        CORS["CORSMiddleware (Explicit Allowlist: :5175, :8765)"]
        MalWeb -- "fetch('http://127.0.0.1:8765/api/v1/baseline/history')" --> Browser
        Browser -- "Origin: https://evil.example.com" --> CORS
        CORS -- "No ACAO Header / 400 Preflight" --> Browser
        Browser -- "Blocked by Same-Origin Policy (0 Data Leaked)" --> MalWeb
    end

    subgraph Vector3 ["Threat Vector 3: Local Process (Workstation CLI / Script)"]
        LocalProc["Local Developer CLI / curl / Postman on Workstation"]
        Endpoint["FastAPI Read-Only Endpoint"]
        LocalProc -- "GET /api/v1/baseline/history" --> Endpoint
        Endpoint -- "HTTP 200 OK (Developer Velocity Preserved)" --> LocalProc
    end
```

### 4.3 Threat Model Assessment Matrix

| Threat Vector | Pre-A.4 Posture | Post-A.4 Posture | Residual Risk Level | Assessment & Rationale |
| :--- | :---: | :---: | :---: | :--- |
| **1. Remote Network Access** | Protected | **Protected** | **NONE** | Bounded strictly by `127.0.0.1` binding. Remote packets cannot reach Cockpit. |
| **2. Browser Cross-Origin Exfiltration** | **VULNERABLE** (`*`) | **PROTECTED** (Allowlist) | **MINIMAL** | Untrusted websites cannot read baseline telemetry or repository paths. Preflights are rejected. |
| **3. Local CLI / Process Access** | Accessible | **Accessible** | **LOW / ACCEPTED** | In `DeploymentProfile.LOCAL`, single-tenant developer access via local CLI tools is necessary for workstation ergonomic velocity. |
| **4. Networked Profile Exposure (`SERVER`/`CLOUD`)** | N/A | **N/A (Pending A.5)** | **DEFERRED** | When Cockpit is deployed in multi-user networked environments, read-only endpoints must be gated behind `baseline:read` permissions and authenticated sessions. |

### 4.4 Boundary Disambiguation: CORS vs. Authentication vs. CSRF
- **CORS is NOT Authentication:** CORS allowlisting controls which web origins the *browser* permits to read HTTP responses. It does not identify or authenticate the caller.
- **CORS is NOT CSRF Protection:** Mutative endpoints are protected by the positive authorization contract (`get_candidate_operator`, `get_promote_operator`, `get_deactivate_operator`), which strictly fails closed without an in-memory authenticated session.
- **Authentication Adapter Role (A.5):** Injecting trusted identities into `request.state.user` remains the responsibility of the forthcoming ASGI Authentication Adapter in Phase H2.5-D.1-A.5.

---

## 5. Verification & Test Inventory Reconciliation

Two new targeted security tests were added to `backend/tests/test_phase_h2_5_baseline_lifecycle.py`:
1. `test_auth_18_cors_allowed_frontend_origin_receives_access_control_headers`: Asserts that `http://localhost:5175` and `http://127.0.0.1:5175` receive matching `Access-Control-Allow-Origin` headers.
2. `test_auth_19_cors_malicious_origin_rejected_without_access_control_headers`: Asserts that `https://evil.example.com` receives no `Access-Control-Allow-Origin` header on GET requests and is rejected with `HTTP 400` on preflight OPTIONS requests.

### 5.1 Test Inventory Arithmetic Reconciliation
$$\text{Previous Total (H2.5-D.1-A.3.1)} = \mathbf{114} \text{ tests}$$
$$\text{New CORS Security Tests Added} = +\mathbf{2} \text{ tests } (\texttt{test\_auth\_18}, \texttt{test\_auth\_19})$$
$$\text{Updated Total} = 114 + 2 = \mathbf{116} \text{ tests}$$

### 5.2 Full Domain G Pytest Execution
All 116 tests executed and passed cleanly under Python 3.14.6:

```
=================================== Domain G Test Execution ===================================
backend/tests/test_phase_h1_harness_mapping.py            9 PASSED
backend/tests/test_phase_h2_http_extraction.py            7 PASSED
backend/tests/test_phase_h2_db_extraction.py             23 PASSED
backend/tests/test_phase_h2_env_extraction.py            15 PASSED
backend/tests/test_phase_h2_unified_classifier.py        12 PASSED
backend/tests/test_phase_h2_5_baseline_lifecycle.py      50 PASSED (48 pre-existing + 2 new)
------------------------------------------------------------------------------------------------
Total Executed Tests:                                   116 PASSED (100% GREEN)
Execution Duration:                                      53.36s
Failures / Errors / Regressions:                          0
================================================================================================
```

---

## 6. Persistent State & Workspace Non-Mutation Proof

- **SQLite Database (`.cockpit_data/cockpit.sqlite3`):**
  - Table `resource_configs` count: **12**.
  - Anchor Gateway `7b0502bf-5b9f-4931-acb7-fe5a48f8538f`: exactly Revision 1 (`is_active = 0`) and Revision 2 (`is_active = 1`).
  - Persistent candidate Revision 3 rows: **0**.
  - Database schema migrations: **0**.
- **Managed Repositories (`C:\laragon\www\*`):**
  - **Zero file mutations** introduced.

---

## 7. Status & Phased Roadmap Progression

| Phase | Milestone Description | Status |
| :--- | :--- | :---: |
| **H2.5-D.1-A.3** | Authorization Contract & Precedence Hardening | **CLOSED** |
| **H2.5-D.1-A.3.1** | Scope Evidence & Endpoint Matrix Audit | **CLOSED** |
| **H2.5-D.1-A.4** | **LOCAL Security Boundary Hardening (CORS & Read-only Threat Model)** | **CLOSED (Verified)** |
| **H2.5-D.1-A.5** | **Authentication Adapter Architecture (Trusted ASGI Middleware)** | **QUEUED (Next)** |
| **H2.5-D.1-A.6** | **Governance Policy Ratification (Domain G Specification)** | **QUEUED** |
| **H2.5-D.1 Overall** | **Final Security Matrix & Verification Closure** | **QUEUED** |
| **H2.5-D.2** | **Multi-Process Concurrency Stress Testing** | **HELD** |
| **H2.5-D.3** | **First Modern Baseline Candidate Capture** | **HELD** |
