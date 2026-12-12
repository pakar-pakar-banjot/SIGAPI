import { describe, expect, it } from 'vitest';
import type { SourceStatus } from '../../api/types';
import { formatAcquired, labelFor, sourceForSatellite } from './freshness';

const thresholds = { warning_hours: 18, stale_hours: 30 };

function source(partial: Partial<SourceStatus>): SourceStatus {
  return {
    source_id: 'VIIRS_NOAA20_NRT',
    satellite: 'N20',
    processing_level: 'NRT',
    state: 'ok',
    freshness: 'ok',
    last_poll_at_utc: null,
    last_success_at_utc: null,
    consecutive_failures: 0,
    latest_acq_datetime_utc: null,
    data_age_hours: null,
    ...partial,
  };
}

describe('labelFor', () => {
  it.each([
    ['ok', 'dalam batas (≤ 18 jam)'],
    ['warning', 'perlu perhatian (> 18 jam)'],
    ['stale', 'basi (> 30 jam)'],
    ['unknown', 'belum ada data'],
  ] as const)('sumber NRT %s → teks dengan ambang dari API', (freshness, text) => {
    expect(labelFor(source({ freshness }), thresholds).text).toBe(text);
  });

  it('sumber SP selalu "arsip", tidak pernah basi, walau API menghitung stale', () => {
    const label = labelFor(
      source({ source_id: 'VIIRS_NOAA20_SP', processing_level: 'SP', freshness: 'stale' }),
      thresholds,
    );
    expect(label.text).toBe('arsip (tidak diperbarui lagi)');
    expect(label.text).not.toMatch(/basi|perhatian/);
  });

  it('tanpa sumber: belum ada data', () => {
    expect(labelFor(undefined, thresholds).text).toBe('belum ada data');
  });

  it('setiap label punya ikon (status tidak bergantung warna)', () => {
    for (const freshness of ['ok', 'warning', 'stale', 'unknown'] as const) {
      expect(labelFor(source({ freshness }), thresholds).icon).not.toBe('');
    }
  });
});

describe('sourceForSatellite (G-3)', () => {
  const sp = source({
    source_id: 'VIIRS_NOAA20_SP',
    processing_level: 'SP',
    latest_acq_datetime_utc: '2026-08-01T01:00:00Z',
  });
  const nrt = source({ latest_acq_datetime_utc: '2026-09-19T05:46:00Z' });

  it('memilih sumber dengan acq terbaru', () => {
    expect(sourceForSatellite([sp, nrt], 'N20')).toBe(nrt);
    expect(sourceForSatellite([nrt, sp], 'N20')).toBe(nrt);
  });

  it('bila hanya SP yang punya data, memakai SP', () => {
    expect(sourceForSatellite([sp, source({})], 'N20')).toBe(sp);
  });

  it('bila keduanya kosong, mengembalikan sumber pertama satelit itu', () => {
    const empty = source({});
    expect(sourceForSatellite([empty], 'N20')).toBe(empty);
  });

  it('satelit tanpa sumber: undefined', () => {
    expect(sourceForSatellite([nrt], 'N21')).toBeUndefined();
  });
});

describe('formatAcquired', () => {
  it('menampilkan UTC dan WIB', () => {
    expect(formatAcquired('2026-09-19T05:46:00Z')).toBe(
      '2026-09-19 05:46 UTC / 2026-09-19 12:46 WIB',
    );
  });

  it('null → belum ada', () => {
    expect(formatAcquired(null)).toBe('belum ada');
  });
});
