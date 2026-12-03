"""
Domain G — Phase H2.1-B: HTTP Contract Extraction & Gateway Drift Comparator.
Aligned with ADR-059, ADR-060, H2.0, and H2.1-A.

Key Refinements Enforced:
1. Proxy Pass-Through Semantics: Gateway forwarding proves proxy capability, NOT downstream implementation.
   Maintains separate fields: gateway_status, consumer_gateway_compatibility, downstream_contract_status.
2. General Fallback Semantics: Fallback is NOT a valid dedicated handler. Unmatched endpoints classified
   as MISSING_FROM_GATEWAY only when statically confirmed.
3. Parameter Identity: Preserves parameter names, positions, and constraints (e.g. numeric regex vs unconstrained).
4. Audit Completeness: Distinguishes scan_status, parser_coverage, and comparison_status.
5. Severity Policy: Evaluates hardcoded private IPs based on target host, context, and sandbox ports.
6. Non-Presumptive Rule: Unresolved dynamic syntax degrades strictly to UNVERIFIED with NEEDS_REVIEW / UNSUPPORTED.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse
from sqlalchemy.orm import Session

from app.db.models import (
    Resource,
    Workspace,
    WorkspaceResource,
)


@dataclass
class HttpParameterEvidence:
    name: str  # Original parameter name (e.g. "id", "containerNo", "param_1")
    position: int  # 0-indexed path segment position
    constraint_type: str  # UNCONSTRAINED | NUMERIC_REGEX | ENCODED_URI | DYNAMIC_EXPRESSION
    raw_segment: str  # e.g. "${id}", "(\d+)", "{$documentId}"


@dataclass
class ConsumerHttpCall:
    call_id: str
    resource_id: str
    resource_canonical_name: str
    source_file_rel: str
    source_file_abs: str
    line_number: int
    raw_expression: str
    http_method: str  # GET | POST | PUT | DELETE | PATCH | ALL
    normalized_path: str  # e.g. "/api/admin/login", "/approval-processes/:id"
    base_url_ref: str | None
    parameters: list[HttpParameterEvidence]
    is_dynamic: bool
    parser_status: str  # RESOLVED_LITERAL | RESOLVED_TEMPLATE | PARTIAL_DYNAMIC | UNRESOLVED
    confidence: str  # CONFIRMED | NEEDS_REVIEW | UNSUPPORTED
    target_host_type: str  # RELATIVE_GATEWAY | HARDCODED_PRIVATE_IP | HARDCODED_EXTERNAL | DYNAMIC
    target_host_value: str | None


@dataclass
class GatewayRouteHandler:
    route_id: str
    harness_resource_id: str
    source_file_rel: str
    line_number: int
    raw_condition: str
    match_syntax: str  # EQUALITY | INCLUDES | STARTS_WITH | ENDS_WITH | REGEX | GENERAL_FALLBACK
    http_methods: list[str]  # e.g. ["POST"] or ["ALL"]
    normalized_path_pattern: str  # e.g. "/api/admin/login", "/approval-processes/:param", "/api/wms/*"
    handler_type: str  # DEDICATED_MOCK | PROXY_PASS_THROUGH | GENERAL_FALLBACK
    proxy_target_port: int | None
    proxy_target_service: str | None
    regex_pattern: str | None
    parameters: list[HttpParameterEvidence]


@dataclass
class HttpContractComparisonResult:
    comparison_id: str
    finding_identity: str  # consumer_id:harness_id:HTTP:METHOD:normalized_path
    consumer_call: dict[str, Any]
    matched_gateway_handler: dict[str, Any] | None

    # Refinement A: Decoupled Status Fields
    gateway_status: str  # MOCKED | PROXIED | GENERAL_FALLBACK_ONLY | UNMATCHED_404
    consumer_gateway_compatibility: str  # HANDLED_BY_MOCK | FORWARDED_TO_BACKEND | METHOD_INCOMPATIBLE | MISSING_FROM_GATEWAY | UNVERIFIED_EXPRESSION
    downstream_contract_status: str  # UNVERIFIED_DOWNSTREAM | NOT_APPLICABLE_DEDICATED_MOCK | OFFLINE_FALLBACK_POSSIBLE

    drift_type: str  # IN_SYNC | INCOMPATIBLE | MISSING_FROM_GATEWAY | UNVERIFIED | EXTRA
    confidence: str  # CONFIRMED | NEEDS_REVIEW | UNSUPPORTED
    severity: str  # CRITICAL | HIGH | MEDIUM | LOW
    reason: str


@dataclass
class HttpAuditSummary:
    workspace_id: str
    workspace_name: str
    scan_status: str  # SUCCESS | PARTIAL_READ_FAILURES | FAILED
    parser_coverage: dict[str, Any]
    comparison_status: str  # COMPLETE | INCOMPLETE_UNVERIFIED_PRESENT
    total_consumer_calls: int
    dedicated_mock_matched: int
    proxy_pass_matched: int
    method_incompatible: int
    missing_from_gateway: int
    unverified_calls: int
    hardcoded_ip_calls: int
    results: list[dict[str, Any]]
    audit_run_id: str
    deterministic_hash: str
    executed_at: str


# -------------------------------------------------------------------------
# URL Normalizer & Parameter Resolver
# -------------------------------------------------------------------------

def normalize_url_path(raw_path: str, base_prefix: str | None = None) -> tuple[str, list[HttpParameterEvidence], bool]:
    """
    Normalizes a path string into a canonical representation while capturing parameter identities.
    Returns: (normalized_path, parameters, is_dynamic)
    """
    cleaned = raw_path.strip().strip("'\"`")
    is_dynamic = False
    parameters: list[HttpParameterEvidence] = []

    # Strip query parameters (?query=...)
    if "?" in cleaned:
        cleaned = cleaned.split("?", 1)[0]

    # Prepend base prefix if provided and path is relative
    if base_prefix:
        prefix_clean = base_prefix.strip().strip("'\"`")
        if prefix_clean.startswith("http://") or prefix_clean.startswith("https://"):
            parsed = urlparse(prefix_clean)
            prefix_path = parsed.path.rstrip("/")
        else:
            prefix_path = prefix_clean.rstrip("/")
        if prefix_path and not cleaned.startswith("/"):
            cleaned = f"{prefix_path}/{cleaned}"
        elif prefix_path and not cleaned.startswith(prefix_path):
            cleaned = f"{prefix_path}{cleaned}"

    # Ensure leading slash
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"

    segments = cleaned.split("/")
    norm_segments: list[str] = []

    for idx, seg in enumerate(segments):
        if not seg:
            continue
        # Parameter patterns:
        # 1. JS Template ${encodeURIComponent(param)} or ${param}
        match_js = re.match(r"^\$\{(?:encodeURIComponent\()?([a-zA-Z0-9_]+)\)?\}$", seg)
        if match_js:
            p_name = match_js.group(1)
            is_encoded = "encodeURIComponent" in seg
            parameters.append(HttpParameterEvidence(
                name=p_name,
                position=len(norm_segments) + 1,
                constraint_type="ENCODED_URI" if is_encoded else "UNCONSTRAINED",
                raw_segment=seg,
            ))
            norm_segments.append(":param")
            continue

        # 2. PHP Interpolation {$param} or $param
        match_php = re.match(r"^\{?\$([a-zA-Z0-9_]+)\}?$", seg)
        if match_php:
            p_name = match_php.group(1)
            parameters.append(HttpParameterEvidence(
                name=p_name,
                position=len(norm_segments) + 1,
                constraint_type="UNCONSTRAINED",
                raw_segment=seg,
            ))
            norm_segments.append(":param")
            continue

        # 3. Numeric regex or colon :id or {id}
        match_colon = re.match(r"^:([a-zA-Z0-9_]+)$", seg)
        if match_colon:
            parameters.append(HttpParameterEvidence(
                name=match_colon.group(1),
                position=len(norm_segments) + 1,
                constraint_type="UNCONSTRAINED",
                raw_segment=seg,
            ))
            norm_segments.append(":param")
            continue

        match_bracket = re.match(r"^\{([a-zA-Z0-9_]+)\}$", seg)
        if match_bracket:
            parameters.append(HttpParameterEvidence(
                name=match_bracket.group(1),
                position=len(norm_segments) + 1,
                constraint_type="UNCONSTRAINED",
                raw_segment=seg,
            ))
            norm_segments.append(":param")
            continue

        # 4. Partial dynamic segment e.g. "prefix_${var}" or complex
        if "$" in seg or "{" in seg or "}" in seg:
            is_dynamic = True
            parameters.append(HttpParameterEvidence(
                name=f"dynamic_{idx}",
                position=len(norm_segments) + 1,
                constraint_type="DYNAMIC_EXPRESSION",
                raw_segment=seg,
            ))
            norm_segments.append(":param")
            continue

        norm_segments.append(seg)

    norm_path = "/" + "/".join(norm_segments) if norm_segments else "/"
    return norm_path, parameters, is_dynamic


# -------------------------------------------------------------------------
# Consumer HTTP Extractor (Frontend JS/TS & Backend PHP)
# -------------------------------------------------------------------------

def extract_frontend_consumer_calls(
    file_content: str,
    rel_path: str,
    abs_path: str,
    resource_id: str,
    resource_name: str,
) -> list[ConsumerHttpCall]:
    """
    Extracts HTTP calls from frontend JavaScript/TypeScript files (e.g. web-daily/src/api).
    Parses Axios instances, constant prefixes, template literals, and parameters.
    """
    calls: list[ConsumerHttpCall] = []
    lines = file_content.splitlines()

    # 1. Detect base URL context and prefix definitions in file
    # In web-daily SPA, all domain clients (Accounting, Audit, Auth, Finance, Hris, Inventory,
    # IT, Logistik, Marketing, Master, MRP, Operational, Purchasing) use /api base prefix,
    # while Central Approval Service uses root prefix (/approval-processes, /approval-actions)
    # and BCA SNAP uses /openapi/v1.0.
    base_prefix = None
    if "VITE_APPROVAL_BASE_URL" in file_content or "approval-processes" in file_content:
        base_prefix = ""
    else:
        base_prefix = "/api"

    # Check for local PREFIX or constant declarations e.g. const PREFIX = "admin";
    constant_map: dict[str, str] = {}
    for line in lines:
        match_const = re.search(r'const\s+([A-Z0-9_]+)\s*=\s*["\'`]([^"\'`]+)["\'`]', line)
        if match_const:
            constant_map[match_const.group(1)] = match_const.group(2)

    # 2. Match Axios / HTTP client invocations across single-line and multi-line patterns
    # Examples:
    #   AuthApi.post(`/${PREFIX}/login`, payload)
    #   ApiGlobal.get(`${PROCESSES}/pending`)
    #   InventoryGlobalApi.get(`${PREFIX}/inbound/${id}`)
    #   axios.get("/api/admin/v2/me")
    method_pattern = re.compile(
        r'(?:([a-zA-Z0-9_$]+)\.)?(get|post|put|delete|patch)\s*\(\s*([`\'"][^,)]+[`\'"]|\$[a-zA-Z0-9_]+|[a-zA-Z0-9_]+)',
        re.MULTILINE
    )

    for line_idx, line in enumerate(lines):
        for match in method_pattern.finditer(line):
            caller_client = match.group(1) or ""
            method_str = match.group(2).upper()
            raw_arg = match.group(3).strip()

            # Ignore non-http method names on generic objects if caller is clearly not an HTTP client
            if caller_client and caller_client in ("console", "window", "router", "history", "state"):
                continue

            # Resolve template literal or constants inside raw_arg
            # e.g. `/${PREFIX}/login` with constant_map[PREFIX] = "admin" -> `/admin/login`
            resolved_path_expr = raw_arg.strip("`'\"")
            has_unresolved_var = False

            # Replace known constants
            for cname, cval in constant_map.items():
                if f"${{{cname}}}" in resolved_path_expr:
                    resolved_path_expr = resolved_path_expr.replace(f"${{{cname}}}", cval.strip("/"))
                elif resolved_path_expr == cname:
                    resolved_path_expr = cval

            # Check if there are unresolved dynamic expressions left
            # Allowed parameter patterns: ${id}, ${encodeURIComponent(foo)}
            if resolved_path_expr.startswith("${"):
                has_unresolved_var = True

            remaining_interpolations = re.findall(r"\$\{([^}]+)\}", resolved_path_expr)
            for interp in remaining_interpolations:
                if interp.upper() in ("API_BASE", "API_URL", "BASE_URL", "HOST", "VITE_APP_BASEURL"):
                    has_unresolved_var = True
                elif not re.match(r"^[a-zA-Z0-9_]+$", interp) and not re.match(r"^encodeURIComponent\([a-zA-Z0-9_]+\)$", interp):
                    has_unresolved_var = True

            norm_path, params, is_dyn = normalize_url_path(resolved_path_expr)

            # In web-daily SPA:
            # Endpoints under /approval-processes, /approval-actions, /openapi/, /health hang off root.
            # All other domain routes (admin, wms, pos, logistic, marketing, etc.) hang off /api.
            if not norm_path.startswith(("/api", "/approval-processes", "/approval-actions", "/openapi", "/health", "/up")):
                norm_path = f"/api{norm_path}"
                for p in params:
                    p.position += 1

            # Classify Confidence & Parser Status
            if has_unresolved_var or is_dyn:
                parser_status = "PARTIAL_DYNAMIC"
                confidence = "NEEDS_REVIEW"
                is_dynamic = True
            elif not raw_arg.startswith(("`", "'", '"')):
                parser_status = "UNRESOLVED"
                confidence = "UNSUPPORTED"
                is_dynamic = True
            elif params:
                parser_status = "RESOLVED_TEMPLATE"
                confidence = "CONFIRMED"
                is_dynamic = True
            else:
                parser_status = "RESOLVED_LITERAL"
                confidence = "CONFIRMED"
                is_dynamic = False

            call_id = hashlib.sha256(
                f"{resource_id}:{rel_path}:{line_idx + 1}:{method_str}:{norm_path}".encode("utf-8")
            ).hexdigest()

            calls.append(ConsumerHttpCall(
                call_id=call_id,
                resource_id=resource_id,
                resource_canonical_name=resource_name,
                source_file_rel=rel_path,
                source_file_abs=abs_path,
                line_number=line_idx + 1,
                raw_expression=line.strip(),
                http_method=method_str,
                normalized_path=norm_path,
                base_url_ref=base_prefix,
                parameters=params,
                is_dynamic=is_dynamic,
                parser_status=parser_status,
                confidence=confidence,
                target_host_type="RELATIVE_GATEWAY",
                target_host_value=None,
            ))

    return calls


def extract_backend_consumer_calls(
    file_content: str,
    rel_path: str,
    abs_path: str,
    resource_id: str,
    resource_name: str,
) -> list[ConsumerHttpCall]:
    """
    Extracts outbound HTTP calls from backend PHP files (e.g. backend-*/app).
    Parses Laravel Http facade (including multi-line fluent chains), Guzzle Client,
    and detects hardcoded private IPs.
    """
    calls: list[ConsumerHttpCall] = []

    # 1. Match Laravel Http facade calls (supporting multi-line fluent method chaining)
    # Examples:
    #   Http::withOptions(['verify' => false])->withHeaders([...])->post($url, ...)
    #   Http::withHeaders($headers)->post($baseUrl . '/api/v1/utilities/signature-auth')
    #   Http::acceptJson()->withHeaders($headers)->post($baseUrl, $payload)
    facade_pattern = re.compile(
        r'Http::(?:[^;]*?->)*?(get|post|put|delete|patch)\s*\(\s*([^,\);\n]+)',
        re.DOTALL
    )

    # 2. Match Guzzle Client request
    # Example: $client->request('GET', "api/logistic/document-ownership/{$documentId}", ...)
    guzzle_pattern = re.compile(
        r'->request\s*\(\s*[\'"](GET|POST|PUT|DELETE|PATCH)[\'"]\s*,\s*([^,\);\n]+)',
        re.DOTALL
    )

    all_matches: list[tuple[int, str, str, str]] = []  # (start_pos, method, arg, raw_expr)

    for match in facade_pattern.finditer(file_content):
        # Check if line is commented out
        line_start = file_content.rfind("\n", 0, match.start()) + 1
        line_prefix = file_content[line_start:match.start()].strip()
        if line_prefix.startswith("//") or line_prefix.startswith("#"):
            continue
        m_method = match.group(1).upper()
        m_arg = match.group(2).strip()
        raw_expr = file_content[line_start:min(len(file_content), match.end() + 40)].split(";")[0].strip()
        all_matches.append((match.start(), m_method, m_arg, raw_expr))

    for match in guzzle_pattern.finditer(file_content):
        line_start = file_content.rfind("\n", 0, match.start()) + 1
        line_prefix = file_content[line_start:match.start()].strip()
        if line_prefix.startswith("//") or line_prefix.startswith("#"):
            continue
        m_method = match.group(1).upper()
        m_arg = match.group(2).strip()
        raw_expr = file_content[line_start:min(len(file_content), match.end() + 40)].split(";")[0].strip()
        all_matches.append((match.start(), m_method, m_arg, raw_expr))

    for start_pos, matched_method, matched_arg, raw_expr in all_matches:
        line_num = file_content[:start_pos].count("\n") + 1
        target_host_type = "RELATIVE_GATEWAY"
        target_host_val: str | None = None
        raw_path_expr = matched_arg.strip("'\"")

        # Resolve variables backwards in file e.g. $url = '...' or $baseUrl = env(...)
        resolved_url_str = None
        if matched_arg.startswith("$"):
            var_name = matched_arg.lstrip("$")
            prior_text = file_content[:start_pos]

            # Direct string assignment e.g. $url = 'http://10.1.0.69:8003/...'
            m_assigns = re.findall(rf"\${var_name}\s*=\s*['\"]([^'\"]+)['\"]", prior_text)
            if m_assigns:
                resolved_url_str = m_assigns[-1]
            else:
                m_envs = re.findall(rf"\${var_name}\s*=\s*env\([^,]+,\s*['\"]([^'\"]+)['\"]\)", prior_text)
                if m_envs:
                    resolved_url_str = m_envs[-1]

        target_candidate = resolved_url_str or matched_arg
        if "http://" in target_candidate or "https://" in target_candidate:
            parsed = urlparse(target_candidate.strip("'\""))
            target_host_val = f"{parsed.scheme}://{parsed.netloc}"
            raw_path_expr = parsed.path or "/"

            # Detect private IP
            if re.search(r"10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2[0-9]|3[0-1])\.\d+\.\d+", parsed.netloc):
                target_host_type = "HARDCODED_PRIVATE_IP"
            elif "localhost" in parsed.netloc or "127.0.0.1" in parsed.netloc:
                target_host_type = "RELATIVE_GATEWAY"
            else:
                target_host_type = "HARDCODED_EXTERNAL"

        # Check string concatenation e.g. $baseUrl . '/api/v1/utilities/signature-auth'
        if "." in matched_arg and ("'" in matched_arg or '"' in matched_arg):
            concat_parts = [p.strip().strip("'\"") for p in matched_arg.split(".")]
            path_part = next((p for p in concat_parts if p.startswith("/")), None)
            if path_part:
                raw_path_expr = path_part

        norm_path, params, is_dyn = normalize_url_path(raw_path_expr)

        # Non-presumptive degradation
        if matched_arg.startswith("$") and not target_host_val and not raw_path_expr.startswith("/"):
            parser_status = "UNRESOLVED"
            confidence = "UNSUPPORTED"
            is_dynamic = True
        elif is_dyn:
            parser_status = "PARTIAL_DYNAMIC"
            confidence = "NEEDS_REVIEW"
            is_dynamic = True
        elif params:
            parser_status = "RESOLVED_TEMPLATE"
            confidence = "CONFIRMED"
            is_dynamic = True
        else:
            parser_status = "RESOLVED_LITERAL"
            confidence = "CONFIRMED"
            is_dynamic = False

        call_id = hashlib.sha256(
            f"{resource_id}:{rel_path}:{line_num}:{matched_method}:{norm_path}".encode("utf-8")
        ).hexdigest()

        calls.append(ConsumerHttpCall(
            call_id=call_id,
            resource_id=resource_id,
            resource_canonical_name=resource_name,
            source_file_rel=rel_path,
            source_file_abs=abs_path,
            line_number=line_num,
            raw_expression=raw_expr.replace("\n", " ").strip(),
            http_method=matched_method,
            normalized_path=norm_path,
            base_url_ref=target_host_val,
            parameters=params,
            is_dynamic=is_dynamic,
            parser_status=parser_status,
            confidence=confidence,
            target_host_type=target_host_type,
            target_host_value=target_host_val,
        ))

    return calls


# -------------------------------------------------------------------------
# Gateway Route Extractor (server.cjs)
# -------------------------------------------------------------------------

def extract_gateway_route_handlers(
    file_content: str,
    harness_resource_id: str,
    rel_path: str = "mock-services/server.cjs",
) -> list[GatewayRouteHandler]:
    """
    Extracts all route registrations, dedicated mock handlers, and proxy pass-throughs from server.cjs.
    """
    handlers: list[GatewayRouteHandler] = []

    # 1. Microservice Proxy Pass-Throughs (Multi-line block search)
    proxy_pattern = re.compile(
        r"if\s*\((.*?pathname\.startsWith.*?)\)\s*\{[^{}]*?proxyToBackend\((\d+),\s*['\"]([^\"']+)['\"]\)",
        re.DOTALL
    )
    for p_match in proxy_pattern.finditer(file_content):
        cond_text = p_match.group(1)
        port = int(p_match.group(2))
        svc_name = p_match.group(3)
        line_num = file_content[:p_match.start()].count("\n") + 1
        prefixes = re.findall(r"pathname\.startsWith\(['\"]([^\"']+)['\"]\)", cond_text)
        for prefix in prefixes:
            prefix_clean = prefix.rstrip("/")
            handlers.append(GatewayRouteHandler(
                route_id=hashlib.sha256(f"{harness_resource_id}:{line_num}:PROXY:{prefix_clean}".encode()).hexdigest(),
                harness_resource_id=harness_resource_id,
                source_file_rel=rel_path,
                line_number=line_num,
                raw_condition=f"pathname.startsWith('{prefix}') -> proxyToBackend({port}, '{svc_name}')",
                match_syntax="STARTS_WITH",
                http_methods=["ALL"],
                normalized_path_pattern=f"{prefix_clean}/*",
                handler_type="PROXY_PASS_THROUGH",
                proxy_target_port=port,
                proxy_target_service=svc_name,
                regex_pattern=None,
                parameters=[],
            ))

    # 2. Line-by-line checks for Dedicated Mock Handlers
    lines = file_content.splitlines()
    for idx, line in enumerate(lines):
        line_num = idx + 1
        line_s = line.strip()

        # 2. Exact equality routes e.g. if (pathname === '/api/admin/login' && method === 'POST')
        m_exact = re.search(r"pathname\s*===\s*['\"]([^\"']+)['\"]", line_s)
        if m_exact:
            exact_path = m_exact.group(1)
            # Check method guard in same line or next line
            method_match = re.search(r"method\s*===\s*['\"](GET|POST|PUT|DELETE|PATCH)['\"]", line_s)
            methods = [method_match.group(1)] if method_match else ["ALL"]

            norm_path, params, _ = normalize_url_path(exact_path)
            handlers.append(GatewayRouteHandler(
                route_id=hashlib.sha256(f"{harness_resource_id}:{line_num}:EXACT:{norm_path}".encode()).hexdigest(),
                harness_resource_id=harness_resource_id,
                source_file_rel=rel_path,
                line_number=line_num,
                raw_condition=line_s,
                match_syntax="EQUALITY",
                http_methods=methods,
                normalized_path_pattern=norm_path,
                handler_type="DEDICATED_MOCK",
                proxy_target_port=None,
                proxy_target_service=None,
                regex_pattern=None,
                parameters=params,
            ))
            continue

        # 3. Path Regex Match e.g. const matchApprove = pathname.match(/(?:\/api\/approval)?\/approval-actions\/(\d+)\/approve$/);
        m_regex = re.search(r"pathname\.match\((/(?:\\/|[^/])+/[a-z]*)\)", line_s)
        if m_regex:
            raw_regex = m_regex.group(1)
            # Find associated method guard in adjacent lines
            methods = ["ALL"]
            for adj_i in range(idx, min(len(lines), idx + 3)):
                m_adj = re.search(r"method\s*===\s*['\"](GET|POST|PUT|DELETE|PATCH)['\"]", lines[adj_i])
                if m_adj:
                    methods = [m_adj.group(1)]
                    break

            # Translate regex into normalized path pattern
            # e.g. /(?:\/api\/approval)?\/approval-processes\/(\d+)$/ -> /approval-processes/:param
            body = raw_regex[1:raw_regex.rfind('/')].rstrip("$")
            clean_pattern = re.sub(r"\(\?:[^\)]+\)\?", "", body)
            clean_pattern = re.sub(r"\([^\)]+\)", ":param", clean_pattern).replace(r"\/", "/")
            if not clean_pattern.startswith("/"):
                clean_pattern = f"/{clean_pattern}"

            norm_path, params, _ = normalize_url_path(clean_pattern)
            # Mark numeric constraint (Refinement C)
            for p in params:
                p.constraint_type = "NUMERIC_REGEX"
            for p in params:
                p.constraint_type = "NUMERIC_REGEX"

            handlers.append(GatewayRouteHandler(
                route_id=hashlib.sha256(f"{harness_resource_id}:{line_num}:REGEX:{norm_path}".encode()).hexdigest(),
                harness_resource_id=harness_resource_id,
                source_file_rel=rel_path,
                line_number=line_num,
                raw_condition=line_s,
                match_syntax="REGEX",
                http_methods=methods,
                normalized_path_pattern=norm_path,
                handler_type="DEDICATED_MOCK",
                proxy_target_port=None,
                proxy_target_service=None,
                regex_pattern=raw_regex,
                parameters=params,
            ))
            continue

        # 4. Path includes e.g. if (pathname.includes('/approval-processes/summary'))
        m_includes = re.search(r"pathname\.includes\(['\"]([^\"']+)['\"]\)", line_s)
        if m_includes:
            inc_path = m_includes.group(1)
            method_match = re.search(r"method\s*===\s*['\"](GET|POST|PUT|DELETE|PATCH)['\"]", line_s)
            methods = [method_match.group(1)] if method_match else ["ALL"]

            norm_path, params, _ = normalize_url_path(inc_path)
            handlers.append(GatewayRouteHandler(
                route_id=hashlib.sha256(f"{harness_resource_id}:{line_num}:INCLUDES:{norm_path}".encode()).hexdigest(),
                harness_resource_id=harness_resource_id,
                source_file_rel=rel_path,
                line_number=line_num,
                raw_condition=line_s,
                match_syntax="INCLUDES",
                http_methods=methods,
                normalized_path_pattern=norm_path,
                handler_type="DEDICATED_MOCK",
                proxy_target_port=None,
                proxy_target_service=None,
                regex_pattern=None,
                parameters=params,
            ))

    # Add General Fallback anchor (L1607)
    handlers.append(GatewayRouteHandler(
        route_id=hashlib.sha256(f"{harness_resource_id}:FALLBACK:/*".encode()).hexdigest(),
        harness_resource_id=harness_resource_id,
        source_file_rel=rel_path,
        line_number=1607,
        raw_condition="sendJson(res, 200, { success: true, sandbox: true, data: [] })",
        match_syntax="GENERAL_FALLBACK",
        http_methods=["ALL"],
        normalized_path_pattern="/*",
        handler_type="GENERAL_FALLBACK",
        proxy_target_port=None,
        proxy_target_service=None,
        regex_pattern=None,
        parameters=[],
    ))

    return handlers


# -------------------------------------------------------------------------
# HTTP Contract Comparator & Drift Classifier
# -------------------------------------------------------------------------

def compare_consumer_and_gateway(
    consumer_calls: list[ConsumerHttpCall],
    gateway_handlers: list[GatewayRouteHandler],
    workspace_id: str,
) -> list[HttpContractComparisonResult]:
    """
    Compares consumer HTTP calls against gateway handlers with non-presumptive 2-axis classification.
    Adheres strictly to Refinements A, B, C, D, E.
    """
    results: list[HttpContractComparisonResult] = []

    # Partition gateway handlers into dedicated mocks vs proxy passes vs fallback
    dedicated_mocks = [h for h in gateway_handlers if h.handler_type == "DEDICATED_MOCK"]
    proxy_passes = [h for h in gateway_handlers if h.handler_type == "PROXY_PASS_THROUGH"]
    fallback_handler = next((h for h in gateway_handlers if h.handler_type == "GENERAL_FALLBACK"), None)

    for call in consumer_calls:
        # Non-presumptive degradation guard
        if call.confidence != "CONFIRMED":
            results.append(HttpContractComparisonResult(
                comparison_id=hashlib.sha256(f"{call.call_id}:UNVERIFIED".encode()).hexdigest(),
                finding_identity=f"{call.resource_id}:harness:HTTP:{call.http_method}:{call.normalized_path}",
                consumer_call=asdict(call),
                matched_gateway_handler=None,
                gateway_status="UNMATCHED_404",
                consumer_gateway_compatibility="UNVERIFIED_EXPRESSION",
                downstream_contract_status="UNVERIFIED_DOWNSTREAM",
                drift_type="UNVERIFIED",
                confidence=call.confidence,
                severity="MEDIUM" if call.confidence == "NEEDS_REVIEW" else "LOW",
                reason=(
                    f"Expression '{call.raw_expression}' contains dynamic parameters or variables "
                    f"that cannot be resolved deterministically (parser_status: {call.parser_status}). "
                    f"Preserved as UNVERIFIED without presumptive alert per Non-Presumptive Rule."
                ),
            ))
            continue

        # Check Hardcoded Private IP (Refinement E)
        if call.target_host_type == "HARDCODED_PRIVATE_IP":
            results.append(HttpContractComparisonResult(
                comparison_id=hashlib.sha256(f"{call.call_id}:HARDCODED_IP".encode()).hexdigest(),
                finding_identity=f"{call.resource_id}:harness:HTTP:HARDCODED_IP:{call.normalized_path}",
                consumer_call=asdict(call),
                matched_gateway_handler=None,
                gateway_status="UNMATCHED_404",
                consumer_gateway_compatibility="MISSING_FROM_GATEWAY",
                downstream_contract_status="UNVERIFIED_DOWNSTREAM",
                drift_type="INCOMPATIBLE",
                confidence="CONFIRMED",
                severity="HIGH",  # High because it breaches sandbox isolation boundary without environment resolution
                reason=(
                    f"Outbound HTTP call targets hardcoded private network host '{call.target_host_value}' "
                    f"instead of the local sandbox gateway (:8090). Breaches sandbox isolation boundary."
                ),
            ))
            continue

        matched_dedicated = None
        method_mismatch = False

        # 1. Match against Dedicated Mocks
        for mock in dedicated_mocks:
            path_matches = False

            # Exact or parameter-aligned match
            if mock.normalized_path_pattern == call.normalized_path:
                path_matches = True
            elif mock.match_syntax == "INCLUDES" and mock.normalized_path_pattern in call.normalized_path:
                path_matches = True
            elif mock.match_syntax == "REGEX" and mock.regex_pattern:
                # Test call's raw or normalized path against regex
                test_str = call.normalized_path.replace(":param", "123")
                if re.search(mock.regex_pattern, test_str):
                    path_matches = True

            if path_matches:
                if "ALL" in mock.http_methods or call.http_method in mock.http_methods:
                    matched_dedicated = mock
                    break
                else:
                    matched_dedicated = mock
                    method_mismatch = True

        if matched_dedicated:
            if method_mismatch:
                results.append(HttpContractComparisonResult(
                    comparison_id=hashlib.sha256(f"{call.call_id}:{matched_dedicated.route_id}:METHOD_MISMATCH".encode()).hexdigest(),
                    finding_identity=f"{call.resource_id}:{matched_dedicated.harness_resource_id}:HTTP:{call.http_method}:{call.normalized_path}",
                    consumer_call=asdict(call),
                    matched_gateway_handler=asdict(matched_dedicated),
                    gateway_status="MOCKED",
                    consumer_gateway_compatibility="METHOD_INCOMPATIBLE",
                    downstream_contract_status="NOT_APPLICABLE_DEDICATED_MOCK",
                    drift_type="INCOMPATIBLE",
                    confidence="CONFIRMED",
                    severity="CRITICAL",
                    reason=(
                        f"Path '{call.normalized_path}' is supported by gateway mock handler ({matched_dedicated.source_file_rel}:L{matched_dedicated.line_number}), "
                        f"but HTTP method '{call.http_method}' is unsupported (gateway expects {matched_dedicated.http_methods})."
                    ),
                ))
            else:
                results.append(HttpContractComparisonResult(
                    comparison_id=hashlib.sha256(f"{call.call_id}:{matched_dedicated.route_id}:IN_SYNC".encode()).hexdigest(),
                    finding_identity=f"{call.resource_id}:{matched_dedicated.harness_resource_id}:HTTP:{call.http_method}:{call.normalized_path}",
                    consumer_call=asdict(call),
                    matched_gateway_handler=asdict(matched_dedicated),
                    gateway_status="MOCKED",
                    consumer_gateway_compatibility="HANDLED_BY_MOCK",
                    downstream_contract_status="NOT_APPLICABLE_DEDICATED_MOCK",
                    drift_type="IN_SYNC",
                    confidence="CONFIRMED",
                    severity="LOW",
                    reason=(
                        f"Fully handled by dedicated mock handler in {matched_dedicated.source_file_rel}:L{matched_dedicated.line_number} "
                        f"(syntax: {matched_dedicated.match_syntax})."
                    ),
                ))
            continue

        # 2. Match against Proxy Pass-Throughs (Refinement A)
        matched_proxy = None
        for proxy in proxy_passes:
            prefix = proxy.normalized_path_pattern.rstrip("/*")
            if call.normalized_path.startswith(prefix):
                matched_proxy = proxy
                break

        if matched_proxy:
            results.append(HttpContractComparisonResult(
                comparison_id=hashlib.sha256(f"{call.call_id}:{matched_proxy.route_id}:PROXIED".encode()).hexdigest(),
                finding_identity=f"{call.resource_id}:{matched_proxy.harness_resource_id}:HTTP:{call.http_method}:{call.normalized_path}",
                consumer_call=asdict(call),
                matched_gateway_handler=asdict(matched_proxy),
                gateway_status="PROXIED",
                consumer_gateway_compatibility="FORWARDED_TO_BACKEND",
                downstream_contract_status="UNVERIFIED_DOWNSTREAM",
                drift_type="IN_SYNC",
                confidence="CONFIRMED",
                severity="LOW",
                reason=(
                    f"Gateway forwards path to microservice '{matched_proxy.proxy_target_service}' on port {matched_proxy.proxy_target_port}. "
                    f"Downstream implementation is not proven by gateway forwarding alone (Refinement A)."
                ),
            ))
            continue

        # 3. Hits Unmatched General Fallback (Refinement B)
        results.append(HttpContractComparisonResult(
            comparison_id=hashlib.sha256(f"{call.call_id}:FALLBACK_MISSING".encode()).hexdigest(),
            finding_identity=f"{call.resource_id}:harness:HTTP:{call.http_method}:{call.normalized_path}",
            consumer_call=asdict(call),
            matched_gateway_handler=asdict(fallback_handler) if fallback_handler else None,
            gateway_status="GENERAL_FALLBACK_ONLY",
            consumer_gateway_compatibility="MISSING_FROM_GATEWAY",
            downstream_contract_status="UNVERIFIED_DOWNSTREAM",
            drift_type="MISSING_FROM_GATEWAY",
            confidence="CONFIRMED",
            severity="HIGH",
            reason=(
                f"Static endpoint '{call.http_method} {call.normalized_path}' has no dedicated mock handler or "
                f"microservice proxy route in server.cjs; hits general dummy fallback (L1607)."
            ),
        ))

    return results


# -------------------------------------------------------------------------
# Audit Orchestrator for Workspace
# -------------------------------------------------------------------------

def audit_workspace_http_contracts(
    db: Session,
    workspace_id: str,
) -> HttpAuditSummary:
    """
    Executes a comprehensive, strictly read-only HTTP Contract extraction and drift audit
    across the active workspace.
    """
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    if not workspace:
        raise ValueError(f"Workspace '{workspace_id}' not found")

    # Fetch consumer repositories and harness gateway in this workspace
    workspace_assocs = (
        db.query(WorkspaceResource, Resource)
        .join(Resource, WorkspaceResource.resource_id == Resource.id)
        .filter(WorkspaceResource.workspace_id == workspace_id)
        .all()
    )

    consumer_repos = [
        res for assoc, res in workspace_assocs
        if res.resource_type == "REPOSITORY" and assoc.association_type == "PRIMARY"
    ]

    gateway_res = next(
        (res for _, res in workspace_assocs if "gateway" in res.canonical_name.lower() or "local-sandbox" in res.canonical_name.lower()),
        None
    )
    if not gateway_res:
        # Search global registry if not linked
        gateway_res = db.query(Resource).filter(Resource.fingerprint == "svc_local_sandbox_gateway_8090").first()

    harness_id = gateway_res.id if gateway_res else "harness-gateway-unknown"
    gateway_file_path = None
    if gateway_res and gateway_res.physical_path:
        gateway_file_path = Path(gateway_res.physical_path) / "mock-services" / "server.cjs"
    else:
        gateway_file_path = Path("C:/laragon/www/web-daily/local-sandbox/mock-services/server.cjs")

    # Extract gateway handlers
    gateway_handlers: list[GatewayRouteHandler] = []
    if gateway_file_path.exists():
        content_gw = gateway_file_path.read_text(encoding="utf-8")
        gateway_handlers = extract_gateway_route_handlers(content_gw, harness_resource_id=harness_id)

    all_consumer_calls: list[ConsumerHttpCall] = []
    scan_errors: list[str] = []

    # Scan consumer repositories (STRICT READ-ONLY)
    for repo in consumer_repos:
        if not repo.physical_path or not Path(repo.physical_path).exists():
            scan_errors.append(f"Repository '{repo.canonical_name}' path not found: {repo.physical_path}")
            continue

        rpath = Path(repo.physical_path)

        # 1. Scan Frontend src/ (JS/TS)
        src_dir = rpath / "src"
        if src_dir.exists():
            for root, _, files in os.walk(src_dir):
                if any(ignored in root for ignored in ("node_modules", "dist", ".git", "scratch")):
                    continue
                for f in files:
                    if f.endswith((".js", ".jsx", ".ts", ".tsx")):
                        fpath = Path(root) / f
                        try:
                            content = fpath.read_text(encoding="utf-8")
                            rel_p = str(fpath.relative_to(rpath)).replace("\\", "/")
                            calls = extract_frontend_consumer_calls(
                                file_content=content,
                                rel_path=rel_p,
                                abs_path=str(fpath),
                                resource_id=repo.id,
                                resource_name=repo.canonical_name,
                            )
                            all_consumer_calls.extend(calls)
                        except Exception as e:
                            scan_errors.append(f"Failed to read {fpath}: {str(e)}")

        # 2. Scan Backend app/ (PHP)
        app_dir = rpath / "app"
        if app_dir.exists():
            for root, _, files in os.walk(app_dir):
                if any(ignored in root for ignored in ("vendor", "storage", ".git")):
                    continue
                for f in files:
                    if f.endswith(".php"):
                        fpath = Path(root) / f
                        try:
                            content = fpath.read_text(encoding="utf-8")
                            rel_p = str(fpath.relative_to(rpath)).replace("\\", "/")
                            calls = extract_backend_consumer_calls(
                                file_content=content,
                                rel_path=rel_p,
                                abs_path=str(fpath),
                                resource_id=repo.id,
                                resource_name=repo.canonical_name,
                            )
                            all_consumer_calls.extend(calls)
                        except Exception as e:
                            scan_errors.append(f"Failed to read {fpath}: {str(e)}")

    # Perform contract comparison
    comparison_results = compare_consumer_and_gateway(all_consumer_calls, gateway_handlers, workspace_id)

    # Compute Coverage and Completeness
    total_calls = len(all_consumer_calls)
    confirmed_calls = sum(1 for c in all_consumer_calls if c.confidence == "CONFIRMED")
    needs_review_calls = sum(1 for c in all_consumer_calls if c.confidence == "NEEDS_REVIEW")
    unsupported_calls = sum(1 for c in all_consumer_calls if c.confidence == "UNSUPPORTED")

    coverage_ratio = round(confirmed_calls / total_calls, 4) if total_calls > 0 else 1.0
    scan_status = "SUCCESS" if not scan_errors else "PARTIAL_READ_FAILURES"
    comparison_status = "COMPLETE" if (needs_review_calls + unsupported_calls == 0) else "INCOMPLETE_UNVERIFIED_PRESENT"

    dedicated_count = sum(1 for r in comparison_results if r.gateway_status == "MOCKED" and r.consumer_gateway_compatibility == "HANDLED_BY_MOCK")
    proxy_count = sum(1 for r in comparison_results if r.gateway_status == "PROXIED")
    method_mismatch_count = sum(1 for r in comparison_results if r.consumer_gateway_compatibility == "METHOD_INCOMPATIBLE")
    missing_count = sum(1 for r in comparison_results if r.consumer_gateway_compatibility == "MISSING_FROM_GATEWAY")
    unverified_count = sum(1 for r in comparison_results if r.drift_type == "UNVERIFIED")
    hardcoded_ip_count = sum(1 for c in all_consumer_calls if c.target_host_type == "HARDCODED_PRIVATE_IP")

    now_iso = datetime.now(timezone.utc).isoformat()
    audit_run_id = hashlib.sha256(f"{workspace_id}:{now_iso}:{total_calls}".encode()).hexdigest()[:16]

    # Deterministic hash of the comparison results
    sorted_summaries = sorted([
        f"{r.consumer_call['resource_canonical_name']}:{r.consumer_call['http_method']}:{r.consumer_call['normalized_path']}->{r.consumer_gateway_compatibility}"
        for r in comparison_results
    ])
    deterministic_hash = hashlib.sha256(json.dumps(sorted_summaries).encode("utf-8")).hexdigest()

    return HttpAuditSummary(
        workspace_id=workspace_id,
        workspace_name=workspace.name,
        scan_status=scan_status,
        parser_coverage={
            "total_expressions": total_calls,
            "confirmed_count": confirmed_calls,
            "needs_review_count": needs_review_calls,
            "unsupported_count": unsupported_calls,
            "coverage_ratio": coverage_ratio,
        },
        comparison_status=comparison_status,
        total_consumer_calls=total_calls,
        dedicated_mock_matched=dedicated_count,
        proxy_pass_matched=proxy_count,
        method_incompatible=method_mismatch_count,
        missing_from_gateway=missing_count,
        unverified_calls=unverified_count,
        hardcoded_ip_calls=hardcoded_ip_count,
        results=[asdict(r) for r in comparison_results],
        audit_run_id=audit_run_id,
        deterministic_hash=deterministic_hash,
        executed_at=now_iso,
    )
