import React, { useEffect, useState } from 'react';
import { describeApiError } from '../lib/api';
import { repoApi, type RepoLayer as Layer } from '../lib/repos';

/** Frontend, backend, shared, infra or other. Suggested from the project, confirmed by the operator. Agents read it. */
export const RepoLayerPicker: React.FC<{ resourceId: string; hasOperatorToken?: boolean }> = ({ resourceId, hasOperatorToken = false }) => {
  const [data, setData] = useState<Layer | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    repoApi.layer(resourceId).then(setData).catch((err) => setError(describeApiError(err)));
  }, [resourceId]);

  const choose = async (layer: string) => {
    setError(null);
    try {
      await repoApi.setLayer(resourceId, layer);
      setData(await repoApi.layer(resourceId));
    } catch (err) {
      setError(describeApiError(err));
    }
  };

  if (error && !data) return <div className="text-[11px] text-rose-300">{error}</div>;
  if (!data) return <div className="text-[11px] text-slate-500">Checking layer…</div>;

  return (
    <div className="space-y-2" data-testid="repo-layer">
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Repo layer"
          value={data.layer ?? ''}
          onChange={(e) => void choose(e.target.value)}
          disabled={!hasOperatorToken}
          className="bg-slate-900 border border-slate-700 rounded-md px-2.5 py-1.5 text-xs text-slate-200 disabled:opacity-50"
        >
          {data.layer === null && <option value="">Not set</option>}
          {data.options.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
        {data.suggested && data.suggested !== data.layer && (
          <button
            onClick={() => void choose(data.suggested as string)}
            disabled={!hasOperatorToken || data.suggested === 'mixed'}
            className="text-[11px] px-2 py-1 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-40"
          >
            Use suggestion: {data.suggested}
          </button>
        )}
      </div>
      <div className="text-[11px] text-slate-500">{data.reason}</div>
      {error && <div className="text-[11px] text-rose-300">{error}</div>}
    </div>
  );
};
