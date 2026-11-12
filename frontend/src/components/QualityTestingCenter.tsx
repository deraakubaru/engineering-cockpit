import React, { useEffect, useState, useCallback } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Code2,
  Cpu,
  FileCode2,
  History,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Terminal,
  Wrench,
  X,
} from 'lucide-react';
import { apiGet, apiPost } from '../lib/api';

interface QualityTestingCenterProps {
  selectedWorkspaceId?: string | null;
  initialRepoHint?: string | null;
  onSelectResource: (resourceId: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}

export const QualityTestingCenter: React.FC<QualityTestingCenterProps> = ({
  selectedWorkspaceId = null,
  initialRepoHint = null,
  onSelectResource,
  showToast,
}) => {
  const [activeTab, setActiveTab] = useState<'MATRIX' | 'SQL_LINTER' | 'HISTORY_ADAPTERS'>('MATRIX');
  const [registry, setRegistry] = useState<any[]>([]);
  const [history, setHistory] = useState<any[]>([]);
  const [adapters, setAdapters] = useState<any[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [runningRepo, setRunningRepo] = useState<string | null>(null);
  const [filterInputs, setFilterInputs] = useState<Record<string, string>>({});
  const [selectedTestRun, setSelectedTestRun] = useState<any | null>(null);

  // Phase C2 Pre-Flight Orchestration State (C0.B & C0.D1)
  const [preflightRepo, setPreflightRepo] = useState<string>(initialRepoHint || '');
  const [preflightIncludeImpacted, setPreflightIncludeImpacted] = useState<boolean>(false);
  const [preflightPreview, setPreflightPreview] = useState<any | null>(null);
  const [preflightResult, setPreflightResult] = useState<any | null>(null);
  const [preflightBusy, setPreflightBusy] = useState<boolean>(false);

  // SQL Portability Linter State
  const [sqlTargetRepo, setSqlTargetRepo] = useState<string>(initialRepoHint || 'ALL');
  const [sqlRunning, setSqlRunning] = useState<boolean>(false);
  const [sqlReport, setSqlReport] = useState<any | null>(null);

  // Custom Adapter Registration State (ADR-036 / ADR-037)
  const [showNewAdapter, setShowNewAdapter] = useState<boolean>(false);
  const [adapterForm, setAdapterForm] = useState({
    adapter_id: 'custom-pest-parallel-adapter',
    name: 'Local Pest Parallel Test Adapter',
    binary_resolved: 'C:/laragon/bin/php/php-8.3.30-Win32-vs16-x64/php.exe',
    capabilities: 'test.execute,test.parallel',
    description: 'Runs Pest suites with --parallel flag on SQLite :memory:',
  });

  useEffect(() => {
    if (initialRepoHint) {
      setSqlTargetRepo(initialRepoHint);
      setPreflightRepo(initialRepoHint);
      setPreflightPreview(null);
    }
  }, [initialRepoHint]);

  const loadQualityData = useCallback(async () => {
    setLoading(true);
    try {
      const wsQuery = selectedWorkspaceId
        ? `workspace_id=${encodeURIComponent(selectedWorkspaceId)}`
        : '';
      const regUrl = wsQuery ? `/quality/registry?${wsQuery}` : '/quality/registry';
      const histUrl = wsQuery
        ? `/quality/test-history?limit=40&${wsQuery}`
        : '/quality/test-history?limit=40';
      const [reg, hist, adp] = await Promise.all([
        apiGet<any[]>(regUrl),
        apiGet<any[]>(histUrl),
        apiGet<any[]>('/quality/adapters'),
      ]);
      setRegistry(reg || []);
      setHistory(hist || []);
      setAdapters(adp || []);
      if (reg && reg.length > 0) {
        setPreflightRepo((prev) =>
          prev && reg.some((r) => r.repo_name === prev) ? prev : reg[0].repo_name
        );
      } else {
        setPreflightRepo('');
      }
    } catch (err: any) {
      showToast(`Failed to load Quality Center data: ${err.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [selectedWorkspaceId, showToast]);

  useEffect(() => {
    loadQualityData();
  }, [loadQualityData]);

  const handleRunTests = async (repoName: string, defaultFilter?: string) => {
    setRunningRepo(repoName);
    try {
      const filterVal = (filterInputs[repoName] ?? defaultFilter ?? '').trim() || null;
      const wsQuery = selectedWorkspaceId
        ? `?workspace_id=${encodeURIComponent(selectedWorkspaceId)}`
        : '';
      const res = await apiPost<any>(`/quality/test/${repoName}/run${wsQuery}`, {
        test_filter: filterVal,
        test_file: null,
      });
      setSelectedTestRun(res);
      showToast(
        `[${res.status}] ${repoName}: ${res.passed_count} passed, ${res.failed_count} failed in ${res.duration_ms}ms (${res.regression_status})`,
        res.status === 'PASSED' ? 'info' : 'warn'
      );
      await loadQualityData();
    } catch (err: any) {
      showToast(`Test execution failed for ${repoName}: ${err.message}`, 'error');
    } finally {
      setRunningRepo(null);
    }
  };

  const handleRunSqlLinter = async () => {
    setSqlRunning(true);
    try {
      const params = new URLSearchParams();
      if (sqlTargetRepo && sqlTargetRepo !== 'ALL') {
        params.set('repo_name', sqlTargetRepo);
      }
      if (selectedWorkspaceId) {
        params.set('workspace_id', selectedWorkspaceId);
      }
      const query = params.toString() ? `?${params.toString()}` : '';
      const res = await apiPost<any>(`/quality/sql-portability${query}`, {});
      setSqlReport(res);
      showToast(
        `SQL Portability Scan complete: ${res.files_scanned} files scanned, ${res.total_violations} violations found.`,
        res.total_violations === 0 ? 'info' : 'warn'
      );
    } catch (err: any) {
      showToast(`SQL Portability Linter failed: ${err.message}`, 'error');
    } finally {
      setSqlRunning(false);
    }
  };

  const handleRegisterAdapter = async () => {
    try {
      await apiPost('/quality/adapters', {
        adapter_id: adapterForm.adapter_id,
        name: adapterForm.name,
        supported_resource_types: ['REPOSITORY', 'TEST_CONFIG'],
        capabilities: adapterForm.capabilities.split(',').map((s) => s.trim()),
        binary_resolved: adapterForm.binary_resolved,
        description: adapterForm.description,
      });
      showToast(`Registered LOCAL_CUSTOM adapter '${adapterForm.adapter_id}' (ADR-037)`, 'info');
      setShowNewAdapter(false);
      await loadQualityData();
    } catch (err: any) {
      showToast(`Adapter registration failed: ${err.message}`, 'error');
    }
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <CheckCircle2 className="w-5 h-5 text-emerald-400" />
            <h2 className="text-lg font-bold text-white">
              Quality, Testing & Validation Center
            </h2>
            <span className="px-2 py-0.5 text-[11px] font-mono rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
              ADR-030 · ADR-036 · ADR-037 · ADR-049
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Integrated with <code className="text-cyan-300">test-runner-registry.cjs</code> & <code className="text-cyan-300">check-sql-portability.cjs</code> · Enforces Laragon PHP 8.3.30 (<code className="text-emerald-300">pdo_sqlite</code>) & isolated <code className="text-emerald-300">:memory:</code> test execution.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {[
            { id: 'MATRIX', label: '1. Test Runner Matrix (13 Repos)' },
            { id: 'SQL_LINTER', label: '2. SQL Portability Linter (SQL-01..05)' },
            { id: 'HISTORY_ADAPTERS', label: '3. Regression History & Adapter SDK' },
          ].map((tab) => (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id as any)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
                activeTab === tab.id
                  ? 'bg-cyan-500/20 text-cyan-300 border-cyan-500/40'
                  : 'bg-slate-800/80 text-slate-400 border-slate-700 hover:text-slate-200'
              }`}
            >
              {tab.label}
            </button>
          ))}
          <button
            onClick={loadQualityData}
            disabled={loading}
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
            title="Refresh Quality Center"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin text-cyan-400' : ''}`} />
          </button>
        </div>
      </div>

      {/* TAB 1: CANONICAL TEST RUNNER MATRIX (ADR-030) */}
      {activeTab === 'MATRIX' && (
        <div className="space-y-4">
          {/* Bounded Pre-Flight Readiness Bar (Phase C0.B & C0.D1) */}
          <div className="p-4 rounded-xl bg-slate-900/90 border border-cyan-500/30 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="text-xs font-bold text-cyan-300 flex items-center gap-1.5">
                  <ShieldCheck className="w-4 h-4" />
                  Pre-Flight Readiness & Sequential Runner (C0.D1 · Max 3 Repos · Stop-On-Fail)
                </div>
                <div className="text-[11px] text-slate-400 mt-0.5">
                  Preview exact eligible targets before running. Concurrent runner calls return HTTP 409 safely.
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <select
                  value={preflightRepo}
                  onChange={(e) => {
                    setPreflightRepo(e.target.value);
                    setPreflightPreview(null);
                  }}
                  className="px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-700 text-slate-200 font-mono"
                >
                  {registry
                    .filter((r) => r.official_test_command !== '[NO_TEST_RUNNER]')
                    .map((r) => (
                      <option key={r.repo_name} value={r.repo_name}>
                        {r.repo_name}
                      </option>
                    ))}
                </select>
                <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-950 border border-slate-800 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={preflightIncludeImpacted}
                    onChange={(e) => {
                      setPreflightIncludeImpacted(e.target.checked);
                      setPreflightPreview(null);
                    }}
                  />
                  + Impacted (Max 3)
                </label>
                <button
                  disabled={!preflightRepo || preflightBusy}
                  onClick={async () => {
                    try {
                      const p = new URLSearchParams({
                        repo_name: preflightRepo,
                        include_impacted: String(preflightIncludeImpacted),
                      });
                      if (selectedWorkspaceId) p.set('workspace_id', selectedWorkspaceId);
                      const data = await apiGet<any>(`/quality/preflight/preview?${p.toString()}`);
                      setPreflightPreview(data);
                    } catch (err: any) {
                      showToast(`Preview failed: ${err.message}`, 'error');
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700"
                >
                  Preview Targets
                </button>
                <button
                  disabled={!preflightRepo || preflightBusy}
                  onClick={async () => {
                    setPreflightBusy(true);
                    try {
                      const res = await apiPost<any>('/quality/preflight', {
                        repo_name: preflightRepo,
                        include_impacted: preflightIncludeImpacted,
                        workspace_id: selectedWorkspaceId || null,
                      });
                      setPreflightResult(res);
                      showToast(
                        `Pre-Flight [${res.status}] completed (${res.steps?.length || 0} repos in ${res.duration_ms}ms)`,
                        res.status === 'PASSED' ? 'info' : 'warn'
                      );
                      await loadQualityData();
                    } catch (err: any) {
                      showToast(`Pre-Flight failed: ${err.message}`, 'error');
                    } finally {
                      setPreflightBusy(false);
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-semibold"
                >
                  {preflightBusy
                    ? 'Running Pre-Flight...'
                    : preflightIncludeImpacted
                    ? 'Run Pre-Flight + Impacted Repositories'
                    : 'Run Pre-Flight (Selected Repo)'}
                </button>
                {preflightBusy && (
                  <button
                    onClick={async () => {
                      try {
                        const res = await apiPost<any>(
                          selectedWorkspaceId
                            ? `/quality/preflight/cancel?workspace_id=${encodeURIComponent(selectedWorkspaceId)}`
                            : '/quality/preflight/cancel',
                          {}
                        );
                        showToast(`Runner cancel requested (${res.status})`, 'warn');
                      } catch (err: any) {
                        showToast(`Cancel error: ${err.message}`, 'error');
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-lg bg-rose-600/25 hover:bg-rose-600/35 text-rose-300 border border-rose-500/40 font-semibold"
                  >
                    Cancel Runner
                  </button>
                )}
              </div>
            </div>

            {preflightPreview && (
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-[11px] space-y-1.5">
                <div className="font-semibold text-slate-200">
                  Planned Serial Targets ({preflightPreview.eligible_targets?.length || 0}/3 · Stop-On-Fail):{' '}
                  <span className="font-mono text-cyan-300">
                    {(preflightPreview.eligible_targets || []).map((t: any) => t.repo_name).join(' → ')}
                  </span>
                </div>
                {(preflightPreview.skipped_candidates || []).length > 0 && (
                  <div className="text-slate-400">
                    Skipped:{' '}
                    {preflightPreview.skipped_candidates
                      .map((s: any) => `${s.repo_name} (${s.reason})`)
                      .join(', ')}
                  </div>
                )}
              </div>
            )}

            {preflightResult && (
              <div className="p-3 rounded-lg bg-slate-950 border border-slate-800 text-[11px] flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-bold text-white mr-2">Last Pre-Flight:</span>
                  <span className="font-mono text-cyan-300">{preflightResult.primary_repo}</span> →{' '}
                  <strong className={preflightResult.status === 'PASSED' ? 'text-emerald-300' : 'text-rose-300'}>
                    {preflightResult.status}
                  </strong>{' '}
                  ({preflightResult.duration_ms}ms)
                </div>
                <span className="font-mono text-slate-400">Audit: {preflightResult.audit_id || 'N/A'}</span>
              </div>
            )}
          </div>

          <div className="bg-slate-900/85 border border-slate-800 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold uppercase tracking-wider text-slate-200">
              Canonical 13-Repository Test & Build Runner Matrix (`test-runner-registry.cjs`)
            </span>
            <span className="text-[11px] text-emerald-300 font-mono">
              DB Guard: DB_CONNECTION=sqlite · DB_DATABASE=:memory: (Zero Corporate Network Exposure)
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-800 text-[11px] font-semibold uppercase text-slate-400 bg-slate-950/50">
                  <th className="py-2.5 px-4">Repository & Domain</th>
                  <th className="py-2.5 px-3">Framework & Config</th>
                  <th className="py-2.5 px-3">Resolved Toolchain (ADR-049)</th>
                  <th className="py-2.5 px-3">Latest Run & Regression</th>
                  <th className="py-2.5 px-4 text-right">Execute Test Suite</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 text-xs">
                {registry.length === 0 && (
                  <tr>
                    <td colSpan={5} className="py-6 px-4 text-center text-slate-400">
                      No canonical test runners belong to the active workspace yet.
                    </td>
                  </tr>
                )}
                {registry.map((item) => {
                  const isRunning = runningRepo === item.repo_name;
                  const last = item.last_run;
                  const canRunTests = item.official_test_command !== '[NO_TEST_RUNNER]';
                  const isHinted = Boolean(initialRepoHint && item.repo_name === initialRepoHint);

                  return (
                    <tr
                      key={item.repo_name}
                      className={`transition ${
                        isHinted
                          ? 'bg-cyan-950/30 ring-1 ring-inset ring-cyan-500/40'
                          : 'hover:bg-slate-800/30'
                      }`}
                    >
                      <td className="py-3 px-4">
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() =>
                              item.repository_resource_id &&
                              onSelectResource(item.repository_resource_id)
                            }
                            className="font-bold text-slate-100 hover:text-cyan-300 transition"
                          >
                            {item.repo_name}
                          </button>
                          {item.config_verified_on_disk && (
                            <span className="px-1.5 py-0.5 text-[9px] font-mono rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                              {item.config_file}
                            </span>
                          )}
                        </div>
                        <div className="text-[11px] text-slate-400 mt-0.5">{item.domain}</div>
                      </td>

                      <td className="py-3 px-3">
                        <div className="font-semibold text-slate-200">{item.test_framework}</div>
                        <div className="text-[10px] font-mono text-slate-400 mt-0.5">
                          {item.test_db_tier}
                        </div>
                      </td>

                      <td className="py-3 px-3 font-mono text-[11px] text-cyan-300">
                        <div className="truncate max-w-[230px]" title={item.resolved_toolchain}>
                          {item.resolved_toolchain}
                        </div>
                        <div className="text-[10px] text-slate-500">
                          Cmd: {item.official_test_command}
                        </div>
                      </td>

                      <td className="py-3 px-3">
                        {!last ? (
                          <span className="text-[11px] text-slate-500">Not executed yet</span>
                        ) : (
                          <div className="space-y-1">
                            <div className="flex items-center gap-1.5">
                              <span
                                className={`px-2 py-0.5 text-[10px] font-bold rounded border ${
                                  last.status === 'PASSED'
                                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                                    : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                                }`}
                              >
                                {last.status} ({last.passed_count}P / {last.failed_count}F)
                              </span>
                                <span
                                className={`px-1.5 py-0.5 text-[9px] font-mono rounded ${
                                  last.regression_status === 'REGRESSION'
                                    ? 'bg-rose-600/30 text-rose-200 border border-rose-500'
                                    : last.regression_status === 'FIXED'
                                    ? 'bg-emerald-600/30 text-emerald-200'
                                    : 'bg-slate-800 text-slate-300'
                                }`}
                              >
                                {last.regression_status}
                              </span>
                              {item.evidence_freshness?.status && (
                                <span
                                  title={item.evidence_freshness.reason}
                                  className={`px-1.5 py-0.5 text-[9px] font-mono rounded border ${
                                    item.evidence_freshness.status === 'FRESH'
                                      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                                      : item.evidence_freshness.status === 'DIRTY_AT_TEST'
                                      ? 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                                      : 'bg-slate-800 text-slate-300 border-slate-700'
                                  }`}
                                >
                                  {item.evidence_freshness.status}
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-2 text-[10px] text-slate-400 font-mono">
                              <span>{last.duration_ms}ms</span>
                              <button
                                onClick={() => setSelectedTestRun(last)}
                                className="text-cyan-400 hover:underline"
                              >
                                View Output
                              </button>
                            </div>
                          </div>
                        )}
                      </td>

                      <td className="py-3 px-4 text-right">
                        {canRunTests ? (
                          <div className="flex items-center justify-end gap-1.5">
                            <input
                              type="text"
                              value={filterInputs[item.repo_name] ?? 'ExampleTest'}
                              onChange={(e) =>
                                setFilterInputs({
                                  ...filterInputs,
                                  [item.repo_name]: e.target.value,
                                })
                              }
                              placeholder="--filter (optional)"
                              className="w-32 px-2 py-1 rounded bg-slate-950 border border-slate-700 text-[11px] font-mono text-slate-200"
                              title="Test class or method filter (leave empty for full suite)"
                            />
                            <button
                              onClick={() => handleRunTests(item.repo_name, 'ExampleTest')}
                              disabled={isRunning}
                              className="flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30 text-xs font-medium transition disabled:opacity-50"
                            >
                              <Play className="w-3 h-3" />
                              {isRunning ? 'Running...' : 'Run Tests'}
                            </button>
                          </div>
                        ) : (
                          <span className="text-[11px] font-mono text-slate-500">
                            Build-Only ({item.build_command})
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          </div>
        </div>
      )}

      {/* TAB 2: SQL PORTABILITY STATIC LINTER (check-sql-portability.cjs) */}
      {activeTab === 'SQL_LINTER' && (
        <div className="space-y-4">
          <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h3 className="text-sm font-bold text-white">
                SQL Portability Static Linter (`check-sql-portability.cjs`)
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Scans Laravel <code className="text-cyan-300">app/</code> and <code className="text-cyan-300">database/</code> directories for SQL Server constructs (`COLLATE DATABASE_DEFAULT`, `STRING_AGG`, `+` string concat, raw `EXEC`, 3-part `Database.dbo.Table`) incompatible with SQLite/MySQL.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <select
                value={sqlTargetRepo}
                onChange={(e) => setSqlTargetRepo(e.target.value)}
                className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-slate-200"
              >
                <option value="ALL">All 8 Laravel Backends</option>
                <option value="backend-audit">backend-audit</option>
                <option value="backend-finance-daily">backend-finance-daily</option>
                <option value="backend-it-daily">backend-it-daily</option>
                <option value="backend-logistic-daily">backend-logistic-daily</option>
                <option value="backend-marketing-daily">backend-marketing-daily</option>
                <option value="backend-operational-daily">backend-operational-daily</option>
                <option value="backend-pos-daily">backend-pos-daily</option>
                <option value="backend-wms-daily">backend-wms-daily</option>
              </select>
              <button
                onClick={handleRunSqlLinter}
                disabled={sqlRunning}
                className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-cyan-500/20 hover:bg-cyan-500/30 text-cyan-300 border border-cyan-500/30 text-xs font-semibold transition"
              >
                <Play className="w-3.5 h-3.5" />
                {sqlRunning ? 'Scanning PHP AST/Files...' : 'Run SQL Portability Scan'}
              </button>
            </div>
          </div>

          {sqlReport && (
            <div className="space-y-4">
              {/* Rule Summary Cards */}
              <div className="grid grid-cols-2 md:grid-cols-6 gap-3">
                <div className="p-3 rounded-xl bg-slate-900 border border-slate-800">
                  <div className="text-[11px] text-slate-400">Files Scanned</div>
                  <div className="text-lg font-bold text-white mt-0.5">
                    {sqlReport.files_scanned}
                  </div>
                  <div className="text-[10px] font-mono text-slate-500">
                    {sqlReport.duration_ms}ms
                  </div>
                </div>
                {[
                  { code: 'SQL-01', label: 'COLLATE DATABASE_DEFAULT' },
                  { code: 'SQL-02', label: 'STRING_AGG w/o Fallback' },
                  { code: 'SQL-03', label: "Raw '+' String Concat" },
                  { code: 'SQL-04', label: 'Direct EXEC Procedure' },
                  { code: 'SQL-05', label: 'Cross-DB Dot Notation' },
                ].map((r) => {
                  const count = sqlReport.rule_summary?.[r.code] ?? 0;
                  return (
                    <div
                      key={r.code}
                      className={`p-3 rounded-xl border ${
                        count > 0
                          ? 'bg-amber-950/20 border-amber-500/40'
                          : 'bg-slate-900 border-slate-800'
                      }`}
                    >
                      <div className="text-[11px] font-mono font-bold text-cyan-300">{r.code}</div>
                      <div
                        className={`text-lg font-bold mt-0.5 ${
                          count > 0 ? 'text-amber-300' : 'text-emerald-400'
                        }`}
                      >
                        {count}
                      </div>
                      <div className="text-[10px] text-slate-400 truncate">{r.label}</div>
                    </div>
                  );
                })}
              </div>

              {/* Violations List */}
              <div className="bg-slate-900/90 border border-slate-800 rounded-xl overflow-hidden">
                <div className="px-4 py-2.5 border-b border-slate-800 flex items-center justify-between text-xs">
                  <span className="font-semibold text-slate-200">
                    Detected Portability Violations ({sqlReport.total_violations})
                  </span>
                  <span className="font-mono text-[11px] text-slate-400">
                    Scope: {sqlReport.scope}
                  </span>
                </div>
                {sqlReport.violations?.length === 0 ? (
                  <div className="p-8 text-center text-xs text-emerald-400">
                    Zero SQL portability violations detected in {sqlReport.scope}.
                  </div>
                ) : (
                  <div className="divide-y divide-slate-800/70 max-h-[50vh] overflow-y-auto text-xs">
                    {sqlReport.violations.map((v: any, idx: number) => (
                      <div key={idx} className="p-3 hover:bg-slate-800/30 space-y-1">
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-semibold text-amber-300">
                            [{v.rule}] {v.file}:{v.line}
                          </span>
                        </div>
                        <pre className="p-2 rounded bg-slate-950 border border-slate-800 font-mono text-[11px] text-cyan-200 overflow-x-auto">
                          {v.snippet}
                        </pre>
                        <div className="text-[11px] text-slate-400">{v.issue}</div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: REGRESSION HISTORY & MODULAR ADAPTER SDK (ADR-036, ADR-037) */}
      {activeTab === 'HISTORY_ADAPTERS' && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {/* Left: Test Result History & Regression Tracking */}
          <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <History className="w-4 h-4 text-cyan-400" />
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Test Execution & Regression History
                </h3>
              </div>
              <span className="text-[11px] text-slate-400">{history.length} recorded runs</span>
            </div>

            <div className="space-y-2 max-h-[60vh] overflow-y-auto pr-1">
              {history.length === 0 ? (
                <div className="text-xs text-slate-500 py-8 text-center">
                  No test runs recorded yet. Execute a test suite from Tab 1.
                </div>
              ) : (
                history.map((run) => (
                  <div
                    key={run.run_id}
                    className="p-3 rounded-lg bg-slate-950/80 border border-slate-800 flex items-center justify-between gap-2 text-xs"
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="font-bold text-slate-100">{run.repo_name}</span>
                        <span
                          className={`px-1.5 py-0.5 text-[10px] font-bold rounded ${
                            run.status === 'PASSED'
                              ? 'bg-emerald-500/20 text-emerald-300'
                              : 'bg-rose-500/20 text-rose-300'
                          }`}
                        >
                          {run.status}
                        </span>
                        <span className="px-1.5 py-0.5 text-[10px] font-mono rounded bg-slate-800 text-cyan-300">
                          {run.regression_status}
                        </span>
                      </div>
                      <div className="text-[11px] font-mono text-slate-400 mt-1">
                        {run.passed_count} passed · {run.failed_count} failed ·{' '}
                        {run.assertions_count} assertions · {run.duration_ms}ms
                      </div>
                    </div>
                    <button
                      onClick={() => setSelectedTestRun(run)}
                      className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-cyan-300 text-[11px]"
                    >
                      Inspect
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>

          {/* Right: Modular Adapter SDK & 3-Tier Trust Policy (ADR-036, ADR-037) */}
          <div className="bg-slate-900/85 border border-slate-800 rounded-xl p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 text-emerald-400" />
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-200">
                  Modular Adapter SDK & Trust Policy (ADR-036 · ADR-037)
                </h3>
              </div>
              <button
                onClick={() => setShowNewAdapter((v) => !v)}
                className="flex items-center gap-1 px-2.5 py-1 rounded bg-cyan-500/15 hover:bg-cyan-500/25 text-cyan-300 border border-cyan-500/30 text-[11px] font-medium"
              >
                <Plus className="w-3 h-3" />
                Register Custom Adapter
              </button>
            </div>

            {showNewAdapter && (
              <div className="p-3.5 rounded-lg bg-slate-950 border border-cyan-500/40 space-y-2.5 text-xs">
                <div className="font-semibold text-cyan-300">
                  Register Local Custom Adapter (`LOCAL_CUSTOM` Trust Tier)
                </div>
                <input
                  type="text"
                  value={adapterForm.adapter_id}
                  onChange={(e) => setAdapterForm({ ...adapterForm, adapter_id: e.target.value })}
                  placeholder="Adapter ID"
                  className="w-full px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-200 font-mono"
                />
                <input
                  type="text"
                  value={adapterForm.name}
                  onChange={(e) => setAdapterForm({ ...adapterForm, name: e.target.value })}
                  placeholder="Display Name"
                  className="w-full px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-200"
                />
                <input
                  type="text"
                  value={adapterForm.binary_resolved}
                  onChange={(e) =>
                    setAdapterForm({ ...adapterForm, binary_resolved: e.target.value })
                  }
                  placeholder="Executable / Script Path"
                  className="w-full px-2.5 py-1 rounded bg-slate-900 border border-slate-700 text-slate-200 font-mono"
                />
                <div className="flex justify-end gap-2">
                  <button
                    onClick={handleRegisterAdapter}
                    className="px-3 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-semibold"
                  >
                    Save Adapter Manifest
                  </button>
                </div>
              </div>
            )}

            <div className="space-y-2.5 max-h-[55vh] overflow-y-auto pr-1">
              {adapters.map((adp) => (
                <div
                  key={adp.adapter_id}
                  className="p-3 rounded-lg bg-slate-950/80 border border-slate-800 space-y-1.5 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold text-slate-100">{adp.name}</span>
                    <span
                      className={`px-2 py-0.5 text-[10px] font-mono font-bold rounded border ${
                        adp.trust_tier === 'OFFICIAL'
                          ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                          : adp.trust_tier === 'VERIFIED'
                          ? 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30'
                          : 'bg-purple-500/15 text-purple-300 border-purple-500/30'
                      }`}
                    >
                      {adp.trust_tier}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-400">{adp.description}</p>
                  <div className="flex flex-wrap items-center justify-between text-[10px] font-mono text-slate-500 pt-1">
                    <span>ID: {adp.adapter_id}</span>
                    <span>Risk: {adp.risk_level}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Modal: Structured Test Run Output Inspector */}
      {selectedTestRun && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-3xl w-full p-5 space-y-4 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div>
                <div className="flex items-center gap-2">
                  <span
                    className={`px-2 py-0.5 text-xs font-bold rounded ${
                      selectedTestRun.status === 'PASSED'
                        ? 'bg-emerald-500/20 text-emerald-300'
                        : 'bg-rose-500/20 text-rose-300'
                    }`}
                  >
                    {selectedTestRun.status}
                  </span>
                  <h4 className="text-sm font-bold text-white">
                    {selectedTestRun.repo_name} — {selectedTestRun.framework}
                  </h4>
                  <span className="px-2 py-0.5 text-[10px] font-mono rounded bg-slate-800 text-cyan-300">
                    {selectedTestRun.regression_status}
                  </span>
                </div>
                <p className="text-[11px] font-mono text-slate-400 mt-1">
                  Toolchain: {selectedTestRun.toolchain_binary} · Duration:{' '}
                  {selectedTestRun.duration_ms}ms · Passed: {selectedTestRun.passed_count} · Failed:{' '}
                  {selectedTestRun.failed_count} · Assertions: {selectedTestRun.assertions_count}
                </p>
              </div>
              <button
                onClick={() => setSelectedTestRun(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <pre className="p-4 rounded-lg bg-slate-950 border border-slate-800 font-mono text-xs text-slate-200 max-h-[55vh] overflow-y-auto whitespace-pre-wrap">
              {selectedTestRun.output_excerpt || 'No console output captured.'}
            </pre>

            <div className="flex justify-end">
              <button
                onClick={() => setSelectedTestRun(null)}
                className="px-4 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200"
              >
                Close Output
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

