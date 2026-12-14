import { isRealDate } from './filters';

/** "1 Nov – 30 Nov 2026" (tahun hanya sekali bila sama); tanggal rusak ditampilkan apa adanya. */
export function formatDateRange(from: string, to: string): string {
  if (!isRealDate(from) || !isRealDate(to)) return `${from} – ${to}`;
  const part = (value: string, withYear: boolean) =>
    new Date(`${value}T00:00:00Z`).toLocaleDateString('id-ID', {
      day: 'numeric',
      month: 'short',
      ...(withYear ? { year: 'numeric' } : {}),
      timeZone: 'UTC',
    });
  const sameYear = from.slice(0, 4) === to.slice(0, 4);
  return `${part(from, !sameYear)} – ${part(to, true)}`;
}
