import type { Meta, PeriodProcessingLevel, TimelinePoint } from '../../api/types';
import { addDays, dayCount, isRealDate } from '../../filters/filters';

/** Parameter URL periode B (periode A memakai `date_from`/`date_to` filter global). */
export const PERIOD_B_PARAMS = ['b_from', 'b_to'] as const;

export interface Period {
  date_from: string;
  date_to: string;
}

/**
 * Periode B bawaan (O-UI-7a): periode tepat sebelum A dengan panjang sama, dipotong ke awal data.
 * `null` bila tidak ada data sebelum A.
 */
export function previousPeriod(a: Period, meta: Meta): Period | null {
  const { min_date } = meta.data_range;
  const date_to = addDays(a.date_from, -1);
  if (date_to < min_date) return null;
  const from = addDays(date_to, -(dayCount(a.date_from, a.date_to) - 1));
  return { date_from: from < min_date ? min_date : from, date_to };
}

export function isValidPeriod(period: Period, meta: Meta): boolean {
  const { min_date, max_date } = meta.data_range;
  const inRange = (value: string) => isRealDate(value) && value >= min_date && value <= max_date;
  return inRange(period.date_from) && inRange(period.date_to) && period.date_from <= period.date_to;
}

/** Label produk satu periode dari `points[].processing_level` (SEM-06); `null` bila tanpa titik. */
export function productOf(points: TimelinePoint[]): PeriodProcessingLevel | null {
  if (points.length === 0) return null;
  const levels = new Set(points.map((point) => point.processing_level));
  return levels.size === 1 ? [...levels][0] : 'MIXED';
}
