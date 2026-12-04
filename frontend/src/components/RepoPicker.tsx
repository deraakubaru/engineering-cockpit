import React, { useMemo, useState } from 'react';
import { Search, X } from 'lucide-react';

export interface RepoOption {
  id: string;
  canonical_name: string;
}

/** Search-first repo picker: type to find a repo, pick it as a chip, remove chips with x. */
export const RepoPicker: React.FC<{
  repos: RepoOption[];
  selected: string[];
  onChange: (names: string[]) => void;
}> = ({ repos, selected, onChange }) => {
  const [query, setQuery] = useState('');

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return repos
      .filter((r) => !selected.includes(r.canonical_name))
      .filter((r) => !q || r.canonical_name.toLowerCase().includes(q))
      .slice(0, 8);
  }, [repos, selected, query]);

  const add = (name: string) => {
    onChange([...selected, name]);
    setQuery('');
  };
  const remove = (name: string) => onChange(selected.filter((n) => n !== name));

  return (
    <div className="space-y-2" data-testid="repo-picker">
      <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 min-h-[2.5rem]">
        {selected.map((name) => (
          <span
            key={name}
            className="inline-flex items-center gap-1 rounded-full bg-blue-500/15 border border-blue-500/30 px-2 py-0.5 text-[11px] text-blue-200"
          >
            {name}
            <button onClick={() => remove(name)} aria-label={`Hapus ${name}`} className="hover:text-white">
              <X className="w-3 h-3" />
            </button>
          </span>
        ))}
        <div className="flex items-center gap-1.5 flex-1 min-w-[10rem]">
          <Search className="w-3.5 h-3.5 text-slate-500" />
          <input
            aria-label="Cari repo"
            placeholder={selected.length ? 'Tambah repo lain…' : 'Cari repo (nama)…'}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && matches[0]) add(matches[0].canonical_name);
              if (e.key === 'Backspace' && !query && selected.length) remove(selected[selected.length - 1]);
            }}
            className="flex-1 bg-transparent text-xs text-slate-200 outline-none placeholder:text-slate-600"
          />
        </div>
      </div>

      {(query || selected.length === 0) && (
        <div className="flex flex-wrap gap-1.5">
          {matches.map((r) => (
            <button
              key={r.id}
              onClick={() => add(r.canonical_name)}
              className="rounded-md border border-slate-700 bg-slate-800/60 hover:bg-slate-700 px-2 py-1 text-[11px] text-slate-200"
            >
              + {r.canonical_name}
            </button>
          ))}
          {matches.length === 0 && <span className="text-[11px] text-slate-500">Tidak ada repo yang cocok.</span>}
        </div>
      )}
    </div>
  );
};
