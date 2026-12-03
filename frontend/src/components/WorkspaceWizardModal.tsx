import React, { useState, useEffect } from 'react';
import {
  X,
  ChevronRight,
  ChevronLeft,
  Check,
  Folder,
  GitBranch,
  Server,
  Shield,
  AlertTriangle,
  Layers,
  RefreshCw,
  Plus,
  ArrowRight,
  Globe,
  Database,
} from 'lucide-react';
import { ApiError, apiGet, apiPost, describeApiError } from '../lib/api';

export interface WorkspaceWizardModalProps {
  isOpen: boolean;
  onClose: () => void;
  existingWorkspaces: { id: string; name: string; slug: string }[];
  onSuccess: (newWorkspaceId: string, workspaceName: string) => void;
  showToast: (text: string, kind?: 'info' | 'warn' | 'error') => void;
}

interface DiscoveredItem {
  fingerprint: string;
  canonical_name: string;
  resource_type: string;
  physical_path: string;
  languages?: string[];
  frameworks?: string[];
  branch?: string;
  is_dirty?: boolean;
  last_commit?: string;
  git_initialized?: boolean;
  service_kind?: string;
  detected_port?: number;
  test_runner?: string;
  governance_files?: string[];
  is_ntfs_junction?: boolean;
  is_existing?: boolean;
  existing_id?: string | null;
  current_primary_workspace?: string | null;
  recommended_association?: 'PRIMARY' | 'SHARED';
  // Monorepo & Sub-project metadata (ADR-003 & ADR-015)
  is_subproject?: boolean;
  subfolder_name?: string;
  parent_repo_name?: string;
  is_monorepo?: boolean;
  subproject_count?: number;
  // Selected state in wizard
  selected: boolean;
  association: 'PRIMARY' | 'SHARED';
  is_custom_linked?: boolean;
}

const STEPS = [
  { id: 1, title: 'Identity', desc: 'Name & Slug' },
  { id: 2, title: 'Roots', desc: 'Scan Paths' },
  { id: 3, title: 'Discovery', desc: 'Membership Matrix' },
  { id: 4, title: 'Policy', desc: 'Isolation & Safety' },
  { id: 5, title: 'Confirm', desc: 'Review & Create' },
];

export const WorkspaceWizardModal: React.FC<WorkspaceWizardModalProps> = ({
  isOpen,
  onClose,
  existingWorkspaces,
  onSuccess,
  showToast,
}) => {
  const [currentStep, setCurrentStep] = useState<number>(1);

  // Step 1: Identity
  const [name, setName] = useState<string>('');
  const [slug, setSlug] = useState<string>('');
  const [slugCustomized, setSlugCustomized] = useState<boolean>(false);
  const [description, setDescription] = useState<string>('');
  const [categoryTag, setCategoryTag] = useState<string>('Development');

  // Step 2: Root Paths
  const [rootPathsText, setRootPathsText] = useState<string>('C:\\laragon\\www');
  const [validPaths, setValidPaths] = useState<string[]>([]);
  const [invalidPaths, setInvalidPaths] = useState<{ path: string; reason: string }[]>([]);
  const [isScanning, setIsScanning] = useState<boolean>(false);
  const [scanError, setScanError] = useState<string | null>(null);
  const [scanPerformed, setScanPerformed] = useState<boolean>(false);

  // Step 3: Discovered Resources & Membership
  const [discoveredItems, setDiscoveredItems] = useState<DiscoveredItem[]>([]);
  const [matrixFilter, setMatrixFilter] = useState<'ALL' | 'NEW' | 'EXISTING' | 'LINKED' | 'SUBPROJECTS'>('ALL');
  const [availableGlobalResources, setAvailableGlobalResources] = useState<any[]>([]);
  const [selectedGlobalResId, setSelectedGlobalResId] = useState<string>('');
  const [isLoadingGlobals, setIsLoadingGlobals] = useState<boolean>(false);

  // Step 4: Isolation Policy
  const [enforceBoundary, setEnforceBoundary] = useState<boolean>(true);
  const [readOnlyDefault, setReadOnlyDefault] = useState<boolean>(true);
  const [preferredToolchain, setPreferredToolchain] = useState<string>('Laragon PHP 8.3 / Node 22 (Auto-detected)');

  // Step 5: Submitting
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  // Auto-generate slug from name if not manually modified
  useEffect(() => {
    if (!slugCustomized) {
      const generated = name
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9-]+/g, '-')
        .replace(/^-+|-+$/g, '');
      setSlug(generated);
    }
  }, [name, slugCustomized]);

  // Load available global resources once when opened
  useEffect(() => {
    if (!isOpen) return;
    void (async () => {
      setIsLoadingGlobals(true);
      try {
        const list = await apiGet<any[]>('/registry/resources?registry_status=REGISTERED');
        setAvailableGlobalResources(list || []);
      } catch {
        // Fallback or silent
      } finally {
        setIsLoadingGlobals(false);
      }
    })();
  }, [isOpen]);

  if (!isOpen) return null;

  const isSlugDuplicate = existingWorkspaces.some((w) => w.slug === slug.trim().toLowerCase());

  // Execute dry-run preview scan
  const handleRunPreviewScan = async (): Promise<boolean> => {
    const rawPaths = rootPathsText
      .split(/[\n,]+/)
      .map((p) => p.trim())
      .filter(Boolean);

    if (rawPaths.length === 0) {
      showToast('Please specify at least one root directory path.', 'warn');
      return false;
    }

    setIsScanning(true);
    setScanError(null);
    try {
      const res = await apiPost<{
        valid_paths: string[];
        invalid_paths: { path: string; reason: string }[];
        discovered_items: any[];
      }>('/workspaces/preview-scan', { root_paths: rawPaths });

      setValidPaths(res.valid_paths || []);
      setInvalidPaths(res.invalid_paths || []);
      setScanPerformed(true);

      const items: DiscoveredItem[] = (res.discovered_items || []).map((raw) => ({
        ...raw,
        selected: true,
        association: raw.recommended_association || (raw.is_existing ? 'SHARED' : 'PRIMARY'),
        is_custom_linked: false,
      }));

      setDiscoveredItems(items);
      return (res.valid_paths || []).length > 0;
    } catch (err: any) {
      // Shown inline: a toast would render behind this modal.
      setScanError(
        err instanceof ApiError && err.status === 401
          ? 'Scanning needs the operator key. Enter it in the prompt, then run the scan again.'
          : `Preview scan failed: ${describeApiError(err)}`,
      );
      return false;
    } finally {
      setIsScanning(false);
    }
  };

  // Step navigation
  const handleNext = async () => {
    if (currentStep === 1) {
      if (!name.trim()) {
        showToast('Workspace Name is required.', 'warn');
        return;
      }
      if (!slug.trim()) {
        showToast('Valid slug is required.', 'warn');
        return;
      }
      if (isSlugDuplicate) {
        showToast(`Slug '${slug}' is already used by another workspace.`, 'error');
        return;
      }
      setCurrentStep(2);
      return;
    }

    if (currentStep === 2) {
      if (!scanPerformed) {
        const ok = await handleRunPreviewScan();
        if (!ok) return;
      }
      setCurrentStep(3);
      return;
    }

    if (currentStep === 3) {
      setCurrentStep(4);
      return;
    }

    if (currentStep === 4) {
      setCurrentStep(5);
      return;
    }
  };

  const handleBack = () => {
    if (currentStep > 1) {
      setCurrentStep((prev) => prev - 1);
    }
  };

  // Toggle item selection in Step 3
  const handleToggleItem = (fp: string) => {
    setDiscoveredItems((prev) =>
      prev.map((it) => (it.fingerprint === fp ? { ...it, selected: !it.selected } : it))
    );
  };

  const handleSelectAll = (select: boolean) => {
    setDiscoveredItems((prev) => prev.map((it) => ({ ...it, selected: select })));
  };

  // Toggle item association type in Step 3
  const handleToggleAssociation = (fp: string) => {
    setDiscoveredItems((prev) =>
      prev.map((it) => {
        if (it.fingerprint === fp) {
          const nextAssoc = it.association === 'PRIMARY' ? 'SHARED' : 'PRIMARY';
          return { ...it, association: nextAssoc };
        }
        return it;
      })
    );
  };

  // Add external global resource in Step 3
  const handleAddExternalGlobalResource = () => {
    if (!selectedGlobalResId) return;
    const found = availableGlobalResources.find((r) => r.id === selectedGlobalResId);
    if (!found) return;

    if (discoveredItems.some((it) => it.existing_id === found.id || it.fingerprint === found.fingerprint)) {
      showToast(`Resource '${found.canonical_name}' is already in the list.`, 'info');
      return;
    }

    const newItem: DiscoveredItem = {
      fingerprint: found.fingerprint || `fp_${found.id}`,
      canonical_name: found.canonical_name,
      resource_type: found.resource_type,
      physical_path: found.physical_path || 'External Global Resource',
      is_existing: true,
      existing_id: found.id,
      selected: true,
      association: 'SHARED',
      is_custom_linked: true,
      current_primary_workspace: 'Existing Cockpit Registry',
    };

    setDiscoveredItems((prev) => [newItem, ...prev]);
    setSelectedGlobalResId('');
    showToast(`Linked '${found.canonical_name}' as SHARED member.`, 'info');
  };

  // Final Atomic Submit
  const handleFinishCreate = async () => {
    setIsSubmitting(true);
    try {
      const selectedMembers = discoveredItems
        .filter((it) => it.selected)
        .map((it) => ({
          resource_id: it.existing_id || undefined,
          discovered_fingerprint: it.fingerprint,
          canonical_name: it.canonical_name,
          resource_type: it.resource_type,
          physical_path: it.physical_path,
          association_type: it.association,
          auto_register: true,
          metadata: {
            languages: it.languages || [],
            frameworks: it.frameworks || [],
            service_kind: it.service_kind,
          },
        }));

      const payload = {
        name: name.trim(),
        slug: slug.trim(),
        description: description.trim(),
        root_paths: validPaths.length > 0 ? validPaths : rootPathsText.split(/[\n,]+/).map((s) => s.trim()).filter(Boolean),
        isolation_policy: {
          enforce_workspace_boundary: enforceBoundary,
          read_only_default: readOnlyDefault,
        },
        initial_members: selectedMembers,
      };

      const res = await apiPost<{
        workspace: { id: string; name: string; slug: string };
        initial_members_assigned: number;
      }>('/workspaces', payload);

      showToast(
        `Workspace '${res.workspace.name}' successfully registered with ${res.initial_members_assigned} initial resource(s)!`,
        'info'
      );
      onSuccess(res.workspace.id, res.workspace.name);
      onClose();
    } catch (err: any) {
      showToast(`Failed to register workspace: ${err.message}`, 'error');
    } finally {
      setIsSubmitting(false);
    }
  };

  // Filtered items in Step 3
  const filteredDiscoveredItems = discoveredItems.filter((it) => {
    if (matrixFilter === 'NEW') return !it.is_existing && !it.is_custom_linked;
    if (matrixFilter === 'EXISTING') return it.is_existing && !it.is_custom_linked;
    if (matrixFilter === 'LINKED') return it.is_custom_linked;
    if (matrixFilter === 'SUBPROJECTS') return it.is_subproject;
    return true;
  });

  const selectedCount = discoveredItems.filter((it) => it.selected).length;
  const primaryCount = discoveredItems.filter((it) => it.selected && it.association === 'PRIMARY').length;
  const sharedCount = discoveredItems.filter((it) => it.selected && it.association === 'SHARED').length;

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="bg-slate-900 border border-slate-700/80 rounded-2xl w-full max-w-3xl max-h-[90vh] flex flex-col shadow-2xl overflow-hidden animate-in fade-in duration-150">
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-800 flex items-center justify-between bg-slate-950/50">
          <div>
            <div className="flex items-center gap-2">
              <span className="px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono text-[10px] uppercase font-bold tracking-wider">
                ADR-005 Guided Setup
              </span>
              <h2 className="text-base font-bold text-white">Register New Engineering Workspace</h2>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Logical Engineering Environment & Resource Association Pipeline
            </p>
          </div>
          <button
            onClick={onClose}
            className="p-1 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Step Indicator Bar */}
        <div className="px-6 py-3 bg-slate-900 border-b border-slate-800 flex items-center justify-between gap-2 overflow-x-auto">
          {STEPS.map((s, idx) => {
            const isActive = currentStep === s.id;
            const isPassed = currentStep > s.id;
            return (
              <React.Fragment key={s.id}>
                <div className="flex items-center gap-2 shrink-0">
                  <div
                    className={`w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold transition ${
                      isPassed
                        ? 'bg-emerald-600 text-white'
                        : isActive
                        ? 'bg-blue-600 text-white ring-2 ring-blue-400/40'
                        : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {isPassed ? <Check className="w-3.5 h-3.5" /> : s.id}
                  </div>
                  <div className="text-left hidden sm:block">
                    <p
                      className={`text-xs font-semibold ${
                        isActive ? 'text-white' : isPassed ? 'text-slate-300' : 'text-slate-500'
                      }`}
                    >
                      {s.title}
                    </p>
                    <p className="text-[10px] text-slate-500">{s.desc}</p>
                  </div>
                </div>
                {idx < STEPS.length - 1 && (
                  <div className={`flex-1 h-0.5 min-w-[16px] ${isPassed ? 'bg-emerald-500/60' : 'bg-slate-800'}`} />
                )}
              </React.Fragment>
            );
          })}
        </div>

        {/* Modal Body / Steps */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {/* STEP 1: Metadata */}
          {currentStep === 1 && (
            <div className="space-y-4 text-xs">
              <div className="p-3 rounded-lg bg-blue-950/20 border border-blue-500/20 text-blue-200">
                <p className="font-semibold flex items-center gap-1.5">
                  <Layers className="w-4 h-4 text-blue-400" /> Logical Engineering Boundary (ADR-003)
                </p>
                <p className="text-[11px] text-slate-400 mt-1">
                  A Workspace in Engineering Cockpit is a logical grouping of repositories, services, databases, and AI
                  task contexts, rather than just a single folder.
                </p>
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">
                  Workspace Name <span className="text-red-400">*</span>
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. WMS Logistics & Inbound Slice"
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-slate-100 focus:outline-none focus:border-blue-500 text-sm"
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-slate-300 font-semibold">
                    Workspace Slug (Unique ID) <span className="text-red-400">*</span>
                  </label>
                  {isSlugDuplicate && (
                    <span className="text-[11px] text-red-400 flex items-center gap-1">
                      <AlertTriangle className="w-3.5 h-3.5" /> Slug already in use
                    </span>
                  )}
                </div>
                <input
                  type="text"
                  required
                  value={slug}
                  onChange={(e) => {
                    setSlug(e.target.value);
                    setSlugCustomized(true);
                  }}
                  placeholder="wms-logistics-slice"
                  className={`w-full px-3 py-2 rounded-lg bg-slate-950 border font-mono text-xs ${
                    isSlugDuplicate
                      ? 'border-red-500 text-red-300'
                      : 'border-slate-700 text-slate-100 focus:border-blue-500'
                  }`}
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Engineering Description</label>
                <textarea
                  rows={2}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder="Purpose, engineering scope, and runtime boundary of this workspace..."
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-slate-100 focus:outline-none focus:border-blue-500"
                />
              </div>

              <div>
                <label className="block text-slate-300 font-semibold mb-1">Category / Tag</label>
                <select
                  value={categoryTag}
                  onChange={(e) => setCategoryTag(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-slate-200"
                >
                  <option value="Development">Active Development</option>
                  <option value="Core Services">Core Infrastructure & Services</option>
                  <option value="Sandbox / QA">Sandbox & QA Testing</option>
                  <option value="Microservices">Microservices Cluster</option>
                </select>
              </div>
            </div>
          )}

          {/* STEP 2: Root Paths & Dry-Run Preview Scan */}
          {currentStep === 2 && (
            <div className="space-y-4 text-xs">
              <div className="p-3 rounded-lg bg-emerald-950/20 border border-emerald-500/20 text-emerald-200">
                <p className="font-semibold flex items-center gap-1.5">
                  <Folder className="w-4 h-4 text-emerald-400" /> Multi-Root Directory Scanning (ADR-003 & ADR-006)
                </p>
                <p className="text-[11px] text-slate-300 mt-1 leading-relaxed">
                  Tentukan satu atau beberapa folder direktori untuk di-scan. Anda bisa memasukkan folder induk (seperti <code className="text-emerald-400">C:\laragon\www</code> untuk mendeteksi semua repo/service di dalamnya) atau path repo spesifik (seperti <code className="text-emerald-400">C:\laragon\www\web-daily</code>).
                </p>
                <p className="text-[11px] text-slate-400 mt-1">
                  💡 <em>Pada <strong>Langkah 3 (Discovery Matrix)</strong>, Anda akan dapat memilih, mencentang, atau mengecualikan masing-masing repo/service secara individual.</em>
                </p>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-slate-300 font-semibold">
                    Folder Root Paths (satu path per baris atau dipisah koma)
                  </label>
                  <button
                    type="button"
                    onClick={handleRunPreviewScan}
                    disabled={isScanning}
                    className="text-xs text-blue-400 hover:text-blue-300 font-medium inline-flex items-center gap-1"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isScanning ? 'animate-spin' : ''}`} />
                    {isScanning ? 'Scanning…' : 'Test & Preview Scan'}
                  </button>
                </div>
                <textarea
                  rows={3}
                  value={rootPathsText}
                  onChange={(e) => {
                    setRootPathsText(e.target.value);
                    setScanPerformed(false);
                  }}
                  placeholder="C:\laragon\www&#10;C:\laragon\www\web-daily"
                  className="w-full px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 font-mono text-slate-100 focus:outline-none focus:border-emerald-500"
                />
              </div>

              <p className="text-[11px] text-slate-500">
                Optional: <strong>Next</strong> runs the same dry-run scan automatically. Use this to check the paths and
                what will be found before moving on. Nothing is registered yet.
              </p>

              {isScanning && (
                <div className="p-2.5 rounded-lg bg-slate-900 border border-slate-700 text-slate-300 text-[11px]" role="status">
                  Scanning the folders for repositories and services (this can take a few seconds)…
                </div>
              )}
              {scanError && !isScanning && (
                <div className="p-2.5 rounded-lg bg-red-950/30 border border-red-500/30 text-red-300 text-[11px]" role="alert">
                  {scanError}
                </div>
              )}

              {/* Scan Results Feedback */}
              {scanPerformed && (
                <div className="space-y-2">
                  {validPaths.length > 0 && (
                    <div className="p-2.5 rounded-lg bg-emerald-950/30 border border-emerald-500/30 text-emerald-300 text-[11px] space-y-1.5">
                      <div>
                        <strong>Valid Root Directories:</strong>
                        <ul className="list-disc list-inside mt-0.5 font-mono">
                          {validPaths.map((p) => (
                            <li key={p}>{p}</li>
                          ))}
                        </ul>
                      </div>
                      <p className="text-slate-300">
                        Ditemukan <strong>{discoveredItems.length}</strong> candidate resource(s) siap dikonfigurasi
                        {discoveredItems.some((it) => it.is_subproject) && (
                          <span className="text-emerald-400 font-semibold ml-1">
                            (termasuk {discoveredItems.filter((it) => it.is_subproject).length} monorepo sub-components)
                          </span>
                        )}
                        .
                      </p>
                      <div className="p-2 bg-blue-950/50 border border-blue-500/30 rounded text-blue-200 text-[11px] flex items-start gap-1.5 mt-1">
                        <span className="text-sm">👉</span>
                        <div>
                          <strong>Langkah berikutnya:</strong> Klik tombol <strong>Next &gt;</strong> di bawah untuk masuk ke <strong>Langkah 3 (Membership Matrix)</strong>. Di sana Anda dapat memilih centang repo/service mana saja yang ingin dimasukkan (misal: hanya <code className="text-white">web-daily</code> & <code className="text-white">backend-wms-daily</code>) dan mengabaikan yang lain.
                        </div>
                      </div>
                    </div>
                  )}

                  {invalidPaths.length > 0 && (
                    <div className="p-2.5 rounded-lg bg-red-950/30 border border-red-500/30 text-red-300 text-[11px]">
                      <strong>Invalid or Unreachable Paths:</strong>
                      <ul className="list-disc list-inside mt-1 font-mono">
                        {invalidPaths.map((inv) => (
                          <li key={inv.path}>
                            {inv.path} <span className="text-red-400">({inv.reason})</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* STEP 3: Smart Discovery Matrix & Initial Membership */}
          {currentStep === 3 && (
            <div className="space-y-4 text-xs">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <h3 className="font-semibold text-white">Smart Resource Membership Matrix</h3>
                  <p className="text-[11px] text-slate-400">
                    Pilih repository/service yang ingin dimasukkan sebagai <strong>PRIMARY</strong> (milik workspace ini) atau <strong>SHARED</strong> (digunakan bersama).
                  </p>
                </div>
                <div className="flex items-center gap-1.5 bg-slate-950 p-1 rounded-lg border border-slate-800">
                  <button
                    type="button"
                    onClick={() => setMatrixFilter('ALL')}
                    className={`px-2 py-1 rounded text-[11px] ${
                      matrixFilter === 'ALL' ? 'bg-blue-600 text-white font-semibold' : 'text-slate-400'
                    }`}
                  >
                    All ({discoveredItems.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setMatrixFilter('NEW')}
                    className={`px-2 py-1 rounded text-[11px] ${
                      matrixFilter === 'NEW' ? 'bg-blue-600 text-white font-semibold' : 'text-slate-400'
                    }`}
                  >
                    New Discovered
                  </button>
                  <button
                    type="button"
                    onClick={() => setMatrixFilter('EXISTING')}
                    className={`px-2 py-1 rounded text-[11px] ${
                      matrixFilter === 'EXISTING' ? 'bg-blue-600 text-white font-semibold' : 'text-slate-400'
                    }`}
                  >
                    Already in Cockpit
                  </button>
                  <button
                    type="button"
                    onClick={() => setMatrixFilter('LINKED')}
                    className={`px-2 py-1 rounded text-[11px] ${
                      matrixFilter === 'LINKED' ? 'bg-blue-600 text-white font-semibold' : 'text-slate-400'
                    }`}
                  >
                    External Linked
                  </button>
                  <button
                    type="button"
                    onClick={() => setMatrixFilter('SUBPROJECTS')}
                    className={`px-2 py-1 rounded text-[11px] ${
                      matrixFilter === 'SUBPROJECTS' ? 'bg-blue-600 text-white font-semibold' : 'text-slate-400'
                    }`}
                  >
                    Sub-components ({discoveredItems.filter((i) => i.is_subproject).length})
                  </button>
                </div>
              </div>

              {/* Quick Select Actions Bar */}
              <div className="flex items-center justify-between px-1">
                <span className="text-[11px] text-slate-400">
                  Terpilih: <strong className="text-emerald-400">{discoveredItems.filter((i) => i.selected).length}</strong> dari {discoveredItems.length} resource
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleSelectAll(true)}
                    className="text-[11px] text-blue-400 hover:text-blue-300 font-medium hover:underline"
                  >
                    Centang Semua (Select All)
                  </button>
                  <span className="text-slate-600">|</span>
                  <button
                    type="button"
                    onClick={() => handleSelectAll(false)}
                    className="text-[11px] text-slate-400 hover:text-slate-200 font-medium hover:underline"
                  >
                    Hilangkan Centang Semua (Deselect All)
                  </button>
                </div>
              </div>

              {/* Discovered Items List */}
              <div className="border border-slate-800 rounded-xl overflow-hidden divide-y divide-slate-800 max-h-64 overflow-y-auto bg-slate-950/40">
                {filteredDiscoveredItems.length === 0 ? (
                  <div className="p-4 text-center text-slate-500">No resources matching filter.</div>
                ) : (
                  filteredDiscoveredItems.map((item) => (
                    <div
                      key={item.fingerprint}
                      className={`p-3 flex items-center justify-between gap-3 transition ${
                        item.is_subproject ? 'pl-7 bg-slate-950/60 border-l-2 border-emerald-500/60' : ''
                      } ${
                        item.selected ? 'bg-slate-900/80' : 'bg-slate-950/20 opacity-60'
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0">
                        <input
                          type="checkbox"
                          checked={item.selected}
                          onChange={() => handleToggleItem(item.fingerprint)}
                          className="rounded border-slate-700 text-blue-600 shrink-0"
                        />
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-semibold text-slate-100 truncate">{item.canonical_name}</span>
                            <span className="px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 font-mono text-[10px]">
                              {item.resource_type}
                            </span>
                            {item.is_monorepo && (
                              <span className="px-1.5 py-0.5 rounded bg-blue-950/60 text-blue-300 border border-blue-500/30 text-[10px] font-semibold">
                                Monorepo ({item.subproject_count} sub-services)
                              </span>
                            )}
                            {item.is_subproject && (
                              <span className="px-1.5 py-0.5 rounded bg-emerald-950/60 text-emerald-300 border border-emerald-500/30 text-[10px] font-mono">
                                Sub-component ↳ /{item.subfolder_name} (from {item.parent_repo_name})
                              </span>
                            )}
                            {item.is_existing && (
                              <span className="px-1.5 py-0.5 rounded bg-amber-950/50 text-amber-300 border border-amber-600/30 text-[10px]">
                                Already in Cockpit: {item.current_primary_workspace || 'Global'}
                              </span>
                            )}
                            {item.is_ntfs_junction && (
                              <span className="px-1.5 py-0.5 rounded bg-purple-950/50 text-purple-300 border border-purple-600/30 text-[10px]">
                                NTFS Junction
                              </span>
                            )}
                            {item.git_initialized === false && (
                              <span className="px-1.5 py-0.5 rounded bg-amber-950/60 text-amber-300 border border-amber-500/30 text-[10px] font-mono">
                                No Git (Uninit)
                              </span>
                            )}
                            {item.detected_port && (
                              <span className="px-1.5 py-0.5 rounded bg-cyan-950/50 text-cyan-300 text-[10px]">
                                :{item.detected_port}
                              </span>
                            )}
                          </div>
                          <p className="text-[11px] text-slate-500 font-mono truncate mt-0.5">{item.physical_path}</p>
                        </div>
                      </div>

                      {/* Association Type Selector */}
                      {item.selected && (
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            type="button"
                            onClick={() => handleToggleAssociation(item.fingerprint)}
                            className={`px-2.5 py-1 rounded text-[11px] font-semibold border transition ${
                              item.association === 'PRIMARY'
                                ? 'bg-emerald-600/20 text-emerald-300 border-emerald-500/40 hover:bg-emerald-600/30'
                                : 'bg-purple-600/20 text-purple-300 border-purple-500/40 hover:bg-purple-600/30'
                            }`}
                            title="Click to toggle PRIMARY (owner) or SHARED (cross-workspace)"
                          >
                            {item.association}
                          </button>
                        </div>
                      )}
                    </div>
                  ))
                )}
              </div>

              {/* Global Inventory External Linker (+ Link Existing Resource) */}
              <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 space-y-2">
                <p className="font-semibold text-slate-300 flex items-center gap-1.5">
                  <Globe className="w-3.5 h-3.5 text-blue-400" />
                  + Link Existing Global Resource (Outside Root Paths · ADR-003)
                </p>
                <div className="flex items-center gap-2">
                  <select
                    value={selectedGlobalResId}
                    onChange={(e) => setSelectedGlobalResId(e.target.value)}
                    disabled={isLoadingGlobals || availableGlobalResources.length === 0}
                    className="flex-1 px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-slate-200 text-xs"
                  >
                    <option value="">-- Choose registered repository/service from global inventory --</option>
                    {availableGlobalResources.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.canonical_name} ({r.resource_type})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleAddExternalGlobalResource}
                    disabled={!selectedGlobalResId}
                    className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-200 font-semibold text-xs inline-flex items-center gap-1 shrink-0"
                  >
                    <Plus className="w-3.5 h-3.5" /> Link as SHARED
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* STEP 4: Safety & Policy Configuration */}
          {currentStep === 4 && (
            <div className="space-y-4 text-xs">
              <div className="p-3 rounded-lg bg-amber-950/20 border border-amber-500/20 text-amber-200">
                <p className="font-semibold flex items-center gap-1.5">
                  <Shield className="w-4 h-4 text-amber-400" /> Environment & Safety Policy (ADR-021 & ADR-023)
                </p>
                <p className="text-[11px] text-slate-400 mt-1">
                  Enforces operational isolation to ensure actions, tests, and AI agents respect workspace boundaries.
                </p>
              </div>

              <div className="space-y-3 p-4 rounded-xl bg-slate-950 border border-slate-800">
                <label className="flex items-start gap-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={enforceBoundary}
                    onChange={(e) => setEnforceBoundary(e.target.checked)}
                    className="mt-0.5 rounded border-slate-700 text-blue-600"
                  />
                  <div>
                    <span className="font-semibold text-slate-200">Enforce Workspace Boundary (ADR-023)</span>
                    <p className="text-[11px] text-slate-400">
                      Restricts test runs, service execution, and AI briefs strictly to member resources of this workspace.
                    </p>
                  </div>
                </label>

                <label className="flex items-start gap-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={readOnlyDefault}
                    onChange={(e) => setReadOnlyDefault(e.target.checked)}
                    className="mt-0.5 rounded border-slate-700 text-blue-600"
                  />
                  <div>
                    <span className="font-semibold text-slate-200">Passive Read-Only Default (ADR-021)</span>
                    <p className="text-[11px] text-slate-400">
                      Monitoring, inspections, and diff checks operate strictly read-only without modifying Git or disk.
                    </p>
                  </div>
                </label>
              </div>

              <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-2">
                <label className="block font-semibold text-slate-300">Toolchain & Runtime Profile</label>
                <input
                  type="text"
                  value={preferredToolchain}
                  onChange={(e) => setPreferredToolchain(e.target.value)}
                  className="w-full px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-slate-200 font-mono text-xs"
                />
                <p className="text-[11px] text-slate-500">
                  Toolchain binary resolution (e.g. Laragon PHP 8.3 with pdo_sqlite, Node 22, Go 1.25) is auto-resolved per ADR-049.
                </p>
              </div>
            </div>
          )}

          {/* STEP 5: Review & Confirmation Summary */}
          {currentStep === 5 && (
            <div className="space-y-4 text-xs">
              <div className="p-3 rounded-lg bg-blue-950/20 border border-blue-500/20 text-blue-200">
                <p className="font-semibold flex items-center gap-1.5">
                  <Check className="w-4 h-4 text-emerald-400" /> Ready to Initialize Workspace
                </p>
                <p className="text-[11px] text-slate-400 mt-1">
                  Please review the configuration below. Clicking 'Create & Initialize Workspace' will atomically persist
                  the workspace, register the selected memberships, and log an audit trail.
                </p>
              </div>

              <div className="p-4 rounded-xl bg-slate-950 border border-slate-800 space-y-3">
                <div className="grid grid-cols-2 gap-3 pb-3 border-b border-slate-800/80">
                  <div>
                    <span className="text-slate-500 text-[11px]">Workspace Name</span>
                    <p className="font-bold text-white text-sm">{name}</p>
                  </div>
                  <div>
                    <span className="text-slate-500 text-[11px]">Slug</span>
                    <p className="font-mono text-slate-200">{slug}</p>
                  </div>
                  <div className="col-span-2">
                    <span className="text-slate-500 text-[11px]">Root Paths</span>
                    <p className="font-mono text-slate-300 text-[11px]">
                      {validPaths.join(', ') || rootPathsText}
                    </p>
                  </div>
                </div>

                <div className="grid grid-cols-3 gap-2 text-center py-2 bg-slate-900/60 rounded-lg">
                  <div>
                    <span className="text-[10px] text-slate-500 uppercase font-semibold">Total Resources</span>
                    <p className="text-base font-bold text-white">{selectedCount}</p>
                  </div>
                  <div>
                    <span className="text-[10px] text-emerald-400 uppercase font-semibold">PRIMARY (Owner)</span>
                    <p className="text-base font-bold text-emerald-400">{primaryCount}</p>
                  </div>
                  <div>
                    <span className="text-[10px] text-purple-400 uppercase font-semibold">SHARED</span>
                    <p className="text-base font-bold text-purple-400">{sharedCount}</p>
                  </div>
                </div>

                <div className="pt-2 text-[11px] text-slate-400 flex items-center justify-between">
                  <span>Boundary Enforcement: <strong className="text-slate-200">{enforceBoundary ? 'ACTIVE' : 'OFF'}</strong></span>
                  <span>Read-Only Default: <strong className="text-slate-200">{readOnlyDefault ? 'ACTIVE' : 'OFF'}</strong></span>
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Modal Footer / Navigation Buttons */}
        <div className="px-6 py-4 border-t border-slate-800 bg-slate-950/60 flex items-center justify-between">
          <div>
            {currentStep > 1 && (
              <button
                type="button"
                onClick={handleBack}
                disabled={isSubmitting}
                className="px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-semibold inline-flex items-center gap-1"
              >
                <ChevronLeft className="w-3.5 h-3.5" /> Back
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-semibold"
            >
              Cancel
            </button>

            {currentStep < 5 ? (
              <button
                type="button"
                onClick={handleNext}
                disabled={isScanning}
                className="px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                Next <ChevronRight className="w-3.5 h-3.5" />
              </button>
            ) : (
              <button
                type="button"
                onClick={handleFinishCreate}
                disabled={isSubmitting}
                className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold inline-flex items-center gap-1.5 shadow-lg shadow-emerald-950/40"
              >
                {isSubmitting ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    Creating Workspace...
                  </>
                ) : (
                  <>
                    <Check className="w-3.5 h-3.5" />
                    Create & Initialize Workspace
                  </>
                )}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

