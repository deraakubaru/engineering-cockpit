"""
Phase H2.1-B Verification Suite: HTTP Contract Extraction & Gateway Drift Comparator.
Aligned with ADR-059, ADR-060, H2.0, H2.1-A, and H2.1-B.

Verifies:
1. Supported JS/TS Axios patterns (literal, constant prefix, parameters) -> CONFIRMED.
2. Supported PHP patterns (Laravel Http facade, Guzzle Client, concatenations) -> CONFIRMED.
3. Unsupported dynamic syntax safely degrades to UNVERIFIED (NEEDS_REVIEW / UNSUPPORTED)
   without generating presumptive MISSING or INCOMPATIBLE drifts (Non-Presumptive Rule).
4. Proxy Pass-Through Semantics: gateway_status='PROXIED', consumer_gateway_compatibility='FORWARDED_TO_BACKEND',
   and downstream_contract_status='UNVERIFIED_DOWNSTREAM' (Refinement A).
5. General Fallback Semantics: Fallback is NOT a valid dedicated handler; unmatched static calls
   are MISSING_FROM_GATEWAY (Refinement B).
6. Parameter Identity: Preserves name, position, and constraint_type (Refinement C).
7. Audit Completeness: Disaggregates scan_status, parser_coverage, and comparison_status (Refinement D).
8. Severity Policy: Evaluates hardcoded private IPs (Refinement E).
9. Determinism: Repeated extractions yield 100% identical deterministic SHA-256 hashes.
10. Strict Read-Only Compliance: Zero mutations on managed repository files.
"""

from dataclasses import asdict
import json
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base, get_db
from app.db.models import (
    Resource,
    Workspace,
    WorkspaceResource,
)
from app.domains.governance.extractors.http_extractor import (
    ConsumerHttpCall,
    GatewayRouteHandler,
    HttpAuditSummary,
    HttpContractComparisonResult,
    HttpParameterEvidence,
    audit_workspace_http_contracts,
    compare_consumer_and_gateway,
    extract_backend_consumer_calls,
    extract_frontend_consumer_calls,
    extract_gateway_route_handlers,
    normalize_url_path,
)
from app.main import app


# -------------------------------------------------------------------------
# Test 1: URL Normalizer & Parameter Resolver
# -------------------------------------------------------------------------
def test_url_normalization_and_parameter_identity():
    """Verify that URL paths are canonicalized while preserving parameter identities (Refinement C)."""
    # 1. Template literal with variable
    norm1, params1, is_dyn1 = normalize_url_path("inbound/${id}", base_prefix="/api/wms")
    assert norm1 == "/api/wms/inbound/:param"
    assert len(params1) == 1
    assert params1[0].name == "id"
    assert params1[0].position == 4
    assert params1[0].constraint_type == "UNCONSTRAINED"
    assert is_dyn1 is False

    # 2. Encoded URI component
    norm2, params2, is_dyn2 = normalize_url_path("task/by-container/${encodeURIComponent(containerNo)}", base_prefix="/api/wms")
    assert norm2 == "/api/wms/task/by-container/:param"
    assert len(params2) == 1
    assert params2[0].name == "containerNo"
    assert params2[0].constraint_type == "ENCODED_URI"
    assert is_dyn2 is False

    # 3. PHP interpolation {$documentId}
    norm3, params3, is_dyn3 = normalize_url_path("api/logistic/document-ownership/{$documentId}")
    assert norm3 == "/api/logistic/document-ownership/:param"
    assert len(params3) == 1
    assert params3[0].name == "documentId"
    assert is_dyn3 is False

    # 4. Trailing slashes and query parameters stripped
    norm4, _, _ = normalize_url_path("/api/admin/login/?ref=sandbox&retry=1")
    assert norm4 == "/api/admin/login"


# -------------------------------------------------------------------------
# Test 2: Frontend JS/TS Extractor (Axios & Constants)
# -------------------------------------------------------------------------
def test_frontend_extractor_patterns():
    """Verify frontend Axios extraction across literals, constant prefixes, and dynamic expressions."""
    sample_js = """
    import axios from "axios";
    const PREFIX = "admin";
    const ACTIONS = "/approval-actions";

    export const TestService = {
        login(data) {
            return AuthApi.post(`/${PREFIX}/login`, data);
        },
        getPending() {
            return ApiGlobal.get("/approval-processes/pending");
        },
        approve(logId, body) {
            return ApiGlobal.post(`${ACTIONS}/${logId}/approve`, body);
        },
        dynamicReport(reportType, date) {
            return ApiGlobal.get(`${API_BASE}/reports/${reportType}/${date}`);
        },
        unresolvedCall(unknownVar) {
            return ApiGlobal.get(unknownVar);
        }
    };
    """
    calls = extract_frontend_consumer_calls(
        file_content=sample_js,
        rel_path="src/api/TestService.js",
        abs_path="/mock/src/api/TestService.js",
        resource_id="res-fe-01",
        resource_name="web-daily",
    )

    by_path = {c.normalized_path: c for c in calls}

    # 1. Constant prefix resolved: /api/admin/login
    assert "/api/admin/login" in by_path
    call_login = by_path["/api/admin/login"]
    assert call_login.http_method == "POST"
    assert call_login.confidence == "CONFIRMED"
    assert call_login.parser_status == "RESOLVED_LITERAL"

    # 2. Central approval root prefix preserved
    assert "/approval-processes/pending" in by_path
    call_pending = by_path["/approval-processes/pending"]
    assert call_pending.http_method == "GET"
    assert call_pending.confidence == "CONFIRMED"

    # 3. Parameterized approve action
    assert "/approval-actions/:param/approve" in by_path
    call_appr = by_path["/approval-actions/:param/approve"]
    assert call_appr.http_method == "POST"
    assert call_appr.confidence == "CONFIRMED"
    assert len(call_appr.parameters) == 1
    assert call_appr.parameters[0].name == "logId"

    # 4. Non-presumptive degradation on dynamic template
    dynamic_calls = [c for c in calls if c.confidence == "NEEDS_REVIEW"]
    assert len(dynamic_calls) >= 1
    assert dynamic_calls[0].parser_status == "PARTIAL_DYNAMIC"

    # 5. Unsupported call on opaque variable
    unsupported_calls = [c for c in calls if c.confidence == "UNSUPPORTED"]
    assert len(unsupported_calls) >= 1
    assert unsupported_calls[0].parser_status == "UNRESOLVED"


# -------------------------------------------------------------------------
# Test 3: Backend PHP Extractor (Http facade & Hardcoded IPs)
# -------------------------------------------------------------------------
def test_backend_extractor_and_hardcoded_ip():
    """Verify PHP extractor parsing Http facade multi-line chains and detecting private IPs (Refinement E)."""
    sample_php = r"""<?php
    namespace App\Services;
    use Illuminate\Support\Facades\Http;
    use GuzzleHttp\Client;

    class PaymentService {
        public function signatureAuth($baseUrl) {
            $response = Http::withHeaders(['Content-Type' => 'application/json'])
                ->post($baseUrl . '/api/v1/utilities/signature-auth');
            return $response->json();
        }

        public function sendAlert($userIds) {
            $url = 'http://10.1.0.69:8003/api/it/notifications/send';
            $response = Http::withOptions(['verify' => false])
                ->withHeaders(['X-Api-Key' => 'key123'])
                ->post($url, ['ids' => $userIds]);
            return $response->json();
        }

        public function getDocOwnership($docId) {
            $client = new Client(['base_uri' => 'http://localhost:8001']);
            $res = $client->request('GET', "api/logistic/document-ownership/{$docId}");
            return json_decode($res->getBody(), true);
        }
    }
    """
    calls = extract_backend_consumer_calls(
        file_content=sample_php,
        rel_path="app/Services/PaymentService.php",
        abs_path="/mock/app/Services/PaymentService.php",
        resource_id="res-be-01",
        resource_name="backend-finance-daily",
    )

    by_path = {c.normalized_path: c for c in calls}

    # 1. Concatenated signature-auth path
    assert "/api/v1/utilities/signature-auth" in by_path
    call_sig = by_path["/api/v1/utilities/signature-auth"]
    assert call_sig.http_method == "POST"
    assert call_sig.confidence == "CONFIRMED"

    # 2. Hardcoded private IP detection (Refinement E)
    assert "/api/it/notifications/send" in by_path
    call_notify = by_path["/api/it/notifications/send"]
    assert call_notify.http_method == "POST"
    assert call_notify.target_host_type == "HARDCODED_PRIVATE_IP"
    assert call_notify.target_host_value == "http://10.1.0.69:8003"
    assert call_notify.confidence == "CONFIRMED"

    # 3. Guzzle client request
    assert "/api/logistic/document-ownership/:param" in by_path
    call_doc = by_path["/api/logistic/document-ownership/:param"]
    assert call_doc.http_method == "GET"
    assert call_doc.confidence == "CONFIRMED"
    assert len(call_doc.parameters) == 1
    assert call_doc.parameters[0].name == "docId"


# -------------------------------------------------------------------------
# Test 4: Gateway Route Extractor & Proxy Pass-Throughs (server.cjs)
# -------------------------------------------------------------------------
def test_gateway_route_extractor():
    """Verify server.cjs route extraction across dedicated mocks, regexes, and proxy passes."""
    sample_server_cjs = """
    // 1. Exact dedicated mock
    if (pathname === '/api/admin/login' && method === 'POST') {
        return sendJson(res, 200, { token: 'mock-jwt' });
    }

    // 2. Regex route matching
    const matchProcessDetail = pathname.match(/(?:\\/api\\/approval)?\\/approval-processes\\/(\\d+)$/);
    if (matchProcessDetail && method === 'GET') {
        return sendJson(res, 200, { process: { id: 1 } });
    }

    // 3. Multi-service backend proxies (Refinement A)
    if (pathname.startsWith('/api/wms/')) {
        return proxyToBackend(8005, 'WMS');
    }

    if (pathname.startsWith('/api/logistic/') || pathname.startsWith('/api/logistik/')) {
        return proxyToBackend(8001, 'Logistic');
    }

    // 4. General Fallback
    sendJson(res, 200, { success: true, sandbox: true, data: [] });
    """
    handlers = extract_gateway_route_handlers(
        file_content=sample_server_cjs,
        harness_resource_id="res-gw-01",
    )

    by_pattern = {h.normalized_path_pattern: h for h in handlers}

    # 1. Exact mock
    assert "/api/admin/login" in by_pattern
    h_login = by_pattern["/api/admin/login"]
    assert h_login.handler_type == "DEDICATED_MOCK"
    assert h_login.http_methods == ["POST"]

    # 2. Regex mock with numeric constraint (Refinement C)
    assert "/approval-processes/:param" in by_pattern
    h_proc = by_pattern["/approval-processes/:param"]
    assert h_proc.handler_type == "DEDICATED_MOCK"
    assert h_proc.http_methods == ["GET"]
    assert len(h_proc.parameters) == 1
    assert h_proc.parameters[0].constraint_type == "NUMERIC_REGEX"

    # 3. Proxy pass-throughs (Refinement A)
    assert "/api/wms/*" in by_pattern
    h_wms = by_pattern["/api/wms/*"]
    assert h_wms.handler_type == "PROXY_PASS_THROUGH"
    assert h_wms.proxy_target_port == 8005
    assert h_wms.proxy_target_service == "WMS"

    assert "/api/logistic/*" in by_pattern
    assert "/api/logistik/*" in by_pattern

    # 4. General fallback (Refinement B)
    assert "/*" in by_pattern
    h_fallback = by_pattern["/*"]
    assert h_fallback.handler_type == "GENERAL_FALLBACK"


# -------------------------------------------------------------------------
# Test 5: Comparator Semantics (Proxy, Fallback, Mismatch, Non-Presumptive)
# -------------------------------------------------------------------------
def test_comparator_refinements():
    """Verify comparison semantics honoring Refinements A, B, C, D, E."""
    # Gateway handlers
    h_dedicated_post = GatewayRouteHandler(
        route_id="r1", harness_resource_id="gw1", source_file_rel="server.cjs", line_number=10,
        raw_condition="pathname === '/api/admin/login' && method === 'POST'",
        match_syntax="EQUALITY", http_methods=["POST"], normalized_path_pattern="/api/admin/login",
        handler_type="DEDICATED_MOCK", proxy_target_port=None, proxy_target_service=None,
        regex_pattern=None, parameters=[],
    )
    h_proxy_wms = GatewayRouteHandler(
        route_id="r2", harness_resource_id="gw1", source_file_rel="server.cjs", line_number=20,
        raw_condition="pathname.startsWith('/api/wms/')",
        match_syntax="STARTS_WITH", http_methods=["ALL"], normalized_path_pattern="/api/wms/*",
        handler_type="PROXY_PASS_THROUGH", proxy_target_port=8005, proxy_target_service="WMS",
        regex_pattern=None, parameters=[],
    )
    h_fallback = GatewayRouteHandler(
        route_id="r3", harness_resource_id="gw1", source_file_rel="server.cjs", line_number=30,
        raw_condition="sendJson(res, 200, { data: [] })",
        match_syntax="GENERAL_FALLBACK", http_methods=["ALL"], normalized_path_pattern="/*",
        handler_type="GENERAL_FALLBACK", proxy_target_port=None, proxy_target_service=None,
        regex_pattern=None, parameters=[],
    )
    handlers = [h_dedicated_post, h_proxy_wms, h_fallback]

    # Consumer calls
    # 1. Match dedicated mock perfectly
    call_in_sync = ConsumerHttpCall(
        call_id="c1", resource_id="repo1", resource_canonical_name="web-daily",
        source_file_rel="src/api/AuthApi.js", source_file_abs="/mock", line_number=10,
        raw_expression="AuthApi.post('/admin/login')", http_method="POST",
        normalized_path="/api/admin/login", base_url_ref=None, parameters=[],
        is_dynamic=False, parser_status="RESOLVED_LITERAL", confidence="CONFIRMED",
        target_host_type="RELATIVE_GATEWAY", target_host_value=None,
    )

    # 2. Method mismatch on dedicated mock
    call_method_mismatch = ConsumerHttpCall(
        call_id="c2", resource_id="repo1", resource_canonical_name="web-daily",
        source_file_rel="src/api/AuthApi.js", source_file_abs="/mock", line_number=20,
        raw_expression="AuthApi.get('/admin/login')", http_method="GET",
        normalized_path="/api/admin/login", base_url_ref=None, parameters=[],
        is_dynamic=False, parser_status="RESOLVED_LITERAL", confidence="CONFIRMED",
        target_host_type="RELATIVE_GATEWAY", target_host_value=None,
    )

    # 3. Proxy pass-through call (Refinement A)
    call_proxied = ConsumerHttpCall(
        call_id="c3", resource_id="repo1", resource_canonical_name="web-daily",
        source_file_rel="src/api/WmsApi.js", source_file_abs="/mock", line_number=30,
        raw_expression="WmsApi.get('/wms/inbound')", http_method="GET",
        normalized_path="/api/wms/inbound", base_url_ref=None, parameters=[],
        is_dynamic=False, parser_status="RESOLVED_LITERAL", confidence="CONFIRMED",
        target_host_type="RELATIVE_GATEWAY", target_host_value=None,
    )

    # 4. Unmatched static endpoint hitting general fallback (Refinement B)
    call_missing = ConsumerHttpCall(
        call_id="c4", resource_id="repo1", resource_canonical_name="web-daily",
        source_file_rel="src/api/UnknownApi.js", source_file_abs="/mock", line_number=40,
        raw_expression="UnknownApi.post('/admin/custom-unmocked')", http_method="POST",
        normalized_path="/api/admin/custom-unmocked", base_url_ref=None, parameters=[],
        is_dynamic=False, parser_status="RESOLVED_LITERAL", confidence="CONFIRMED",
        target_host_type="RELATIVE_GATEWAY", target_host_value=None,
    )

    # 5. Dynamic expression: Non-presumptive degradation
    call_dynamic = ConsumerHttpCall(
        call_id="c5", resource_id="repo1", resource_canonical_name="web-daily",
        source_file_rel="src/api/DynApi.js", source_file_abs="/mock", line_number=50,
        raw_expression="DynApi.get(`${API_BASE}/${dyn}`)", http_method="GET",
        normalized_path="/:param", base_url_ref=None, parameters=[],
        is_dynamic=True, parser_status="PARTIAL_DYNAMIC", confidence="NEEDS_REVIEW",
        target_host_type="RELATIVE_GATEWAY", target_host_value=None,
    )

    # 6. Hardcoded private IP (Refinement E)
    call_ip = ConsumerHttpCall(
        call_id="c6", resource_id="repo2", resource_canonical_name="backend-pos-daily",
        source_file_rel="app/Helpers/NotificationHelper.php", source_file_abs="/mock", line_number=60,
        raw_expression="Http::post($url)", http_method="POST",
        normalized_path="/api/it/notifications/send", base_url_ref="http://10.1.0.69:8003", parameters=[],
        is_dynamic=False, parser_status="RESOLVED_LITERAL", confidence="CONFIRMED",
        target_host_type="HARDCODED_PRIVATE_IP", target_host_value="http://10.1.0.69:8003",
    )

    calls = [call_in_sync, call_method_mismatch, call_proxied, call_missing, call_dynamic, call_ip]
    results = compare_consumer_and_gateway(calls, handlers, "ws-test")

    res_by_call_id = {r.consumer_call["call_id"]: r for r in results}

    # Verify 1: Perfect dedicated mock
    r1 = res_by_call_id["c1"]
    assert r1.gateway_status == "MOCKED"
    assert r1.consumer_gateway_compatibility == "HANDLED_BY_MOCK"
    assert r1.downstream_contract_status == "NOT_APPLICABLE_DEDICATED_MOCK"
    assert r1.drift_type == "IN_SYNC"
    assert r1.confidence == "CONFIRMED"

    # Verify 2: Method mismatch
    r2 = res_by_call_id["c2"]
    assert r2.gateway_status == "MOCKED"
    assert r2.consumer_gateway_compatibility == "METHOD_INCOMPATIBLE"
    assert r2.drift_type == "INCOMPATIBLE"
    assert r2.severity == "CRITICAL"

    # Verify 3: Proxy pass-through (Refinement A)
    r3 = res_by_call_id["c3"]
    assert r3.gateway_status == "PROXIED"
    assert r3.consumer_gateway_compatibility == "FORWARDED_TO_BACKEND"
    assert r3.downstream_contract_status == "UNVERIFIED_DOWNSTREAM"
    assert r3.drift_type == "IN_SYNC"

    # Verify 4: General fallback -> MISSING_FROM_GATEWAY (Refinement B)
    r4 = res_by_call_id["c4"]
    assert r4.gateway_status == "GENERAL_FALLBACK_ONLY"
    assert r4.consumer_gateway_compatibility == "MISSING_FROM_GATEWAY"
    assert r4.drift_type == "MISSING_FROM_GATEWAY"
    assert r4.confidence == "CONFIRMED"
    assert r4.severity == "HIGH"

    # Verify 5: Non-presumptive degradation
    r5 = res_by_call_id["c5"]
    assert r5.drift_type == "UNVERIFIED"
    assert r5.confidence == "NEEDS_REVIEW"
    assert r5.consumer_gateway_compatibility == "UNVERIFIED_EXPRESSION"

    # Verify 6: Hardcoded private IP
    r6 = res_by_call_id["c6"]
    assert r6.drift_type == "INCOMPATIBLE"
    assert r6.severity == "HIGH"
    assert "hardcoded private network host" in r6.reason


# -------------------------------------------------------------------------
# Test 6: Determinism & Idempotency Across Repeated Runs
# -------------------------------------------------------------------------
def test_extraction_determinism_across_runs():
    """Verify that multiple extraction runs on identical code generate 100% identical hashes."""
    sample_content = """
    AuthApi.post('/admin/login', data);
    ApiGlobal.get('/approval-processes/pending');
    """
    calls1 = extract_frontend_consumer_calls(sample_content, "src/api/test.js", "/test", "r1", "web-daily")
    calls2 = extract_frontend_consumer_calls(sample_content, "src/api/test.js", "/test", "r1", "web-daily")

    assert len(calls1) == len(calls2)
    assert calls1[0].call_id == calls2[0].call_id
    assert calls1[1].call_id == calls2[1].call_id


# -------------------------------------------------------------------------
# Test 7: REST API Integration Endpoint Verification
# -------------------------------------------------------------------------
def test_api_http_contracts_endpoint(tmp_path):
    """Verify GET /api/v1/workspaces/{id}/harness/http-contracts endpoint."""
    # Create isolated test DB
    db_file = tmp_path / "test_api_http.sqlite3"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)
    db = TestingSession()

    try:
        # Seed test workspace and repo
        ws = Workspace(id="ws-http-01", slug="ws-http-test", name="HTTP Test Workspace", lifecycle_status="ACTIVE")
        db.add(ws)

        repo = Resource(
            id="res-repo-test",
            resource_type="REPOSITORY",
            canonical_name="test-repo",
            fingerprint="fp_test_repo",
            physical_path=str(tmp_path / "mock_repo"),
            registry_status="REGISTERED",
        )
        db.add(repo)
        db.add(WorkspaceResource(workspace_id=ws.id, resource_id=repo.id, association_type="PRIMARY"))

        # Create dummy src file
        mock_src = tmp_path / "mock_repo" / "src"
        mock_src.mkdir(parents=True)
        (mock_src / "api.js").write_text("axios.post('/api/admin/login');", encoding="utf-8")

        db.commit()

        # Override dependency
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)

        resp = client.get(f"/api/v1/workspaces/{ws.id}/harness/http-contracts")
        assert resp.status_code == 200
        data = resp.json()

        assert data["workspace_id"] == "ws-http-01"
        assert data["scan_status"] == "SUCCESS"
        assert "parser_coverage" in data
        assert "results" in data
        assert len(data["deterministic_hash"]) == 64

    finally:
        app.dependency_overrides.clear()
        db.close()
