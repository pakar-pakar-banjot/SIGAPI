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
