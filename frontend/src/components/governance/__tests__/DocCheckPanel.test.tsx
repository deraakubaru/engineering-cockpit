import { describe, it, expect } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { DocCheckPanel } from '../DocCheckPanel';
import type { DocCheckResult } from '../../../lib/governance';

const result = (over: Partial<DocCheckResult>): DocCheckResult => ({
  workspace_id: 'ws',
  checks: [],
  finding_count: 0,
  ...over,
});

describe('DocCheckPanel', () => {
  it('shows each mismatch with what the doc says and what the folder has', () => {
    render(
      <DocCheckPanel
        result={result({
          finding_count: 1,
          checks: [{
            label: 'workspace root C:\laragon\www',
            folder: 'C:\laragon\www',
            docs_checked: ['AGENTS.md'],
            findings: [{
              doc: 'AGENTS.md', line: 11, kind: 'REPO_COUNT_MISMATCH', claim: '13 independent Git repositories',
              expected: '13', actual: '16 Git repositories directly under www',
            }],
          }],
        })}
      />,
    );
    const block = screen.getByTestId('doc-check-workspace root C:\laragon\www');
    expect(within(block).getByText('13 independent Git repositories')).toBeInTheDocument();
    expect(within(block).getByText('Doc says: 13. Folder has: 16 Git repositories directly under www.')).toBeInTheDocument();
    expect(within(block).getByText(/AGENTS.md, line 11/)).toBeInTheDocument();
  });

  it('says so when every checked doc matches', () => {
    render(
      <DocCheckPanel result={result({ checks: [{ label: 'repo', folder: 'C:\\x',docs_checked: ['README.md'], findings: [] }] })} />,
    );
    expect(screen.getByText('No mismatches in 1 doc file.')).toBeInTheDocument();
  });

  it('explains when there are no agent docs at all', () => {
    render(<DocCheckPanel result={result({})} />);
    expect(screen.getByText('No agent docs found in this workspace or its repos.')).toBeInTheDocument();
  });
});
