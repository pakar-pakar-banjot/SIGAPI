import type { PipelineStatus, SatelliteCode, SourceStatus } from '../../api/types';
import { formatLocal, formatUtc } from '../map/format';

export interface FreshnessLabel {
  icon: string;
  text: string;
}

/**
 * Label kesegaran (ikon + teks, bukan warna saja). Sumber SP adalah data arsip yang umurnya
 * selalu besar (data NRT baru diganti SP dengan jeda berbulan-bulan), jadi bukan tanda masalah: hanya sumber NRT yang bisa
 * "perlu perhatian" atau "basi" (UI tidak menghitung ambang; status tetap dari API).
 */
export function labelFor(
  source: Pick<SourceStatus, 'processing_level' | 'freshness'> | undefined,
  thresholds: PipelineStatus['thresholds'],
): FreshnessLabel {
  if (!source) return { icon: '○', text: 'belum ada data' };
  if (source.processing_level === 'SP') return { icon: '▣', text: 'arsip (SP)' };
  switch (source.freshness) {
    case 'ok':
      return { icon: '✔', text: `dalam batas (≤ ${thresholds.warning_hours} jam)` };
    case 'warning':
      return { icon: '▲', text: `perlu perhatian (> ${thresholds.warning_hours} jam)` };
    case 'stale':
      return { icon: '✖', text: `basi (> ${thresholds.stale_hours} jam)` };
    default:
      return { icon: '○', text: 'belum ada data' };
  }
}

/**
 * G-3: per satelit, ambil sumber dengan `latest_acq_datetime_utc` terbaru (SP atau NRT);
 * bila keduanya null, kembalikan sumber pertama (status "belum ada data") atau undefined.
 */
export function sourceForSatellite(
  sources: SourceStatus[],
  satellite: SatelliteCode,
): SourceStatus | undefined {
  const own = sources.filter((s) => s.satellite === satellite);
  const withData = own
    .filter((s) => s.latest_acq_datetime_utc !== null)
    .sort((a, b) =>
      (b.latest_acq_datetime_utc as string).localeCompare(a.latest_acq_datetime_utc as string),
    );
  return withData[0] ?? own[0];
}

/** Waktu akuisisi dalam UTC dan WIB (offset tetap +7; zona tampilan ringkasan = `ASSUMPTION`). */
export function formatAcquired(timestamp: string | null): string {
  if (timestamp === null) return 'belum ada';
  return `${formatUtc(timestamp)} / ${formatLocal(timestamp, 'WIB')}`;
}

export const SOURCE_NAMES: Record<SourceStatus['source_id'], string> = {
  VIIRS_NOAA20_SP: 'NOAA-20, arsip (SP)',
  VIIRS_NOAA21_SP: 'NOAA-21, arsip (SP)',
  VIIRS_NOAA20_NRT: 'NOAA-20, NRT (sementara)',
  VIIRS_NOAA21_NRT: 'NOAA-21, NRT (sementara)',
};

export const SOURCE_SHORT: Record<SourceStatus['source_id'], string> = {
  VIIRS_NOAA20_SP: 'NOAA-20 SP',
  VIIRS_NOAA21_SP: 'NOAA-21 SP',
  VIIRS_NOAA20_NRT: 'NOAA-20 NRT',
  VIIRS_NOAA21_NRT: 'NOAA-21 NRT',
};

export const SATELLITE_SHORT: Record<SourceStatus['source_id'], string> = {
  VIIRS_NOAA20_SP: 'NOAA-20',
  VIIRS_NOAA21_SP: 'NOAA-21',
  VIIRS_NOAA20_NRT: 'NOAA-20',
  VIIRS_NOAA21_NRT: 'NOAA-21',
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
const pad = (n: number): string => String(n).padStart(2, '0');

/** Offset WIB tetap +7 jam (sama dengan `formatLocal`). */
function wib(timestamp: string): Date {
  return new Date(Date.parse(timestamp) + 7 * 3_600_000);
}

/** `2026-09-19T05:46:00Z` → "19 Sep 12.46" (WIB), untuk kolom tabel run. */
export function formatShortWib(timestamp: string | null): string {
  if (timestamp === null) return 'belum ada';
  const d = wib(timestamp);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${pad(d.getUTCHours())}.${pad(d.getUTCMinutes())}`;
}

/** `2026-09-19T05:46:00Z` → "19 Sep 2026 12.46 WIB (UTC 05.46)". */
export function formatLongWib(timestamp: string | null): string {
  if (timestamp === null) return 'belum ada';
  const d = wib(timestamp);
  const u = new Date(timestamp);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()} ${pad(d.getUTCHours())}.${pad(d.getUTCMinutes())} WIB (UTC ${pad(u.getUTCHours())}.${pad(u.getUTCMinutes())})`;
}

/** `2026-09-19T05:46:00Z` → "19 Sep 12.46 WIB (UTC 05.46)". */
export function formatWibUtc(timestamp: string | null): string {
  if (timestamp === null) return 'belum ada';
  const u = new Date(timestamp);
  return `${formatShortWib(timestamp)} WIB (UTC ${pad(u.getUTCHours())}.${pad(u.getUTCMinutes())})`;
}

/** Label pendek untuk banner kesegaran (ikon + kata), mis. "● … · OK". */
export function shortLabelFor(
  source: Pick<SourceStatus, 'processing_level' | 'freshness'> | undefined,
): { icon: string; text: string; variant: 'ok' | 'wn' | 'bd' | 'ar' } {
  if (!source) return { icon: '○', text: 'Belum ada data', variant: 'ar' };
  if (source.processing_level === 'SP') return { icon: '▣', text: 'Arsip (SP)', variant: 'ar' };
  switch (source.freshness) {
    case 'ok':
      return { icon: '●', text: 'OK', variant: 'ok' };
    case 'warning':
      return { icon: '▲', text: 'Peringatan', variant: 'wn' };
    case 'stale':
      return { icon: '✖', text: 'Basi', variant: 'bd' };
    default:
      return { icon: '○', text: 'Belum ada data', variant: 'ar' };
  }
}
