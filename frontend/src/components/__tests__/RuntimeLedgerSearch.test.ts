import { describe, it, expect } from 'vitest';
import { matchesLedgerQuery } from '../RuntimeControlCenter';

const row = {
  canonical_name: 'sandbox_daily_pos',
  resource_type: 'DATABASE',
  health_status: 'HEALTHY',
  ownership_mode: 'MANAGED',
  active_port: 3306,
  active_pid: 30340,
};

describe('service ledger search', () => {
  it('matches by name, type, port, PID, status and ownership, case-insensitively', () => {
    expect(matchesLedgerQuery(row, 'POS')).toBe(true);
    expect(matchesLedgerQuery(row, 'database')).toBe(true);
    expect(matchesLedgerQuery(row, '3306')).toBe(true);
    expect(matchesLedgerQuery(row, '30340')).toBe(true);
    expect(matchesLedgerQuery(row, 'managed healthy')).toBe(true);
  });

  it('requires every word to match, and an empty query matches everything', () => {
    expect(matchesLedgerQuery(row, 'pos 9999')).toBe(false);
    expect(matchesLedgerQuery(row, '   ')).toBe(true);
  });
});
