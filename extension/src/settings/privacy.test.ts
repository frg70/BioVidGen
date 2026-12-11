import { describe, expect, it } from 'vitest';
import es from '../../public/_locales/es/messages.json';
import { STATIC_ALLOWED_HOSTS } from '../core/egress';
import { PRIVACY_ROWS } from './privacy';

describe('VW3 privacy table', () => {
  it('SYS-SEC-05 the "qué sale de tu computadora" rows are exactly the allowlist the egress test enforces, each explained', () => {
    expect(PRIVACY_ROWS.map((r) => r.host).sort()).toEqual([...STATIC_ALLOWED_HOSTS].sort());
    for (const r of PRIVACY_ROWS) expect(Object.keys(es), r.host).toContain(r.sends);
  });
});
