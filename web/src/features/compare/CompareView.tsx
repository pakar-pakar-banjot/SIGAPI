import { useCallback, useMemo } from 'react';
import { getSummary, getTimeline, type ApiFilters } from '../../api/client';
import type { Granularity, PeriodProcessingLevel, Summary, Timeline } from '../../api/types';
import { useApiQuery, type QueryResult } from '../../api/useApiQuery';
import QueryState from '../../components/QueryState';
import { useFilters } from '../../filters/filter-context';
import { dayCount, nonVegAvailable } from '../../filters/filters';
import { useMeta } from '../../meta/meta-context';
import { formatDate, formatNumber } from '../summary/format';
import TimelineChart from '../summary/TimelineChart';
import { productOf, type Period } from './periods';
import { usePeriodB } from './usePeriodB';

const PRODUCT_LABELS: Record<PeriodProcessingLevel, string> = {
  SP: 'arsip (SP)',
  NRT: 'sementara (NRT)',
  MIXED: 'campuran SP dan NRT',
};

interface PeriodData {
  summary: Summary;
  timeline: Timeline;
}

function usePeriodData(filters: ApiFilters, granularity: Granularity) {
  const fetcher = useCallback(
    async (signal: AbortSignal): Promise<PeriodData> => {
      const [summary, timeline] = await Promise.all([
        getSummary(filters, { signal }),
        getTimeline(filters, granularity, { signal }),
      ]);
      return { summary, timeline };
    },
    [filters, granularity],
  );
  return useApiQuery(fetcher);
}

const dataOf = (result: QueryResult<PeriodData>) =>
  result.status === 'success' ? result.data : undefined;

interface PeriodPanelProps {
  title: string;
  period: Period;
  result: QueryResult<PeriodData>;
  retry: () => void;
  /** Batas sumbu bersama supaya kedua grafik berskala sama. */
  max: number;
}

const PRODUCT_CHIPS: Record<PeriodProcessingLevel, { text: string; variant: string }> = {
  SP: { text: 'SP · arsip', variant: 'ok' },
  NRT: { text: 'NRT · sementara', variant: 'wn' },
  MIXED: { text: 'Campuran SP dan NRT', variant: 'wn' },
};

/** CP-2a/2b: ringkasan dan linimasa satu periode. */
function PeriodPanel({ title, period, result, retry, max }: PeriodPanelProps) {
  const meta = useMeta();
  const { filters } = useFilters();
  const satellite = meta.satellites.find((s) => s.satellite === filters.satellite[0]);
  return (
    <QueryState
      title={title}
      aside={
        <span className="mu">
          {formatDate(period.date_from)} – {formatDate(period.date_to)} (
          {formatNumber(dayCount(period.date_from, period.date_to))} hari)
        </span>
      }
      result={result}
      retry={retry}
    >
      {({ summary, timeline }) => {
        const product = productOf(timeline.points);
        const chip = product ? PRODUCT_CHIPS[product] : null;
        return (
          <>
            <dl className="compare__figures">
              <div className="kvl">
                <dt className="mu">Total deteksi hotspot</dt>
                <dd>{formatNumber(summary.total_detections)}</dd>
              </div>
              {filters.province_code === null && (
                <div className="kvl">
                  <dt className="mu">Provinsi dengan deteksi hotspot</dt>
                  <dd>
                    {formatNumber(summary.active_provinces)}
                    <span className="kpi__unit">dari {formatNumber(meta.provinces.length)}</span>
                  </dd>
                </div>
              )}
            </dl>
            {summary.notices.length > 0 && (
              <ul className="notices" aria-label={`Pemberitahuan ${title}`}>
                {summary.notices.map((notice) => (
                  <li key={notice.code}>{notice.message}</li>
                ))}
              </ul>
            )}
            <TimelineChart points={timeline.points} granularity={timeline.granularity} max={max} />
            <p className="compare__chips">
              <span className="pill ar">Satelit {satellite?.name ?? filters.satellite[0]}</span>
              <span className={`pill ${chip?.variant ?? 'ar'}`}>
                {chip ? chip.text : 'Produk tidak tersedia'}
              </span>
              <span className="pill ar">Versi batas wilayah sama untuk A dan B</span>
            </p>
          </>
        );
      }}
    </QueryState>
  );
}

interface ComparisonProps {
  a: ApiFilters;
  b: ApiFilters;
}

/** CP-4 dan CP-2: hanya dirender bila kedua periode ada. */
function Comparison({ a, b }: ComparisonProps) {
  // Granularitas harus sama di kedua sisi (aturan otomatis Q-2: harian bila ≤ 90 hari).
  const granularity: Granularity =
    Math.max(dayCount(a.date_from, a.date_to), dayCount(b.date_from, b.date_to)) > 90
      ? 'monthly'
      : 'daily';
  const first = usePeriodData(a, granularity);
  const second = usePeriodData(b, granularity);
  const sides = [
    ['Periode A', dataOf(first.result)],
    ['Periode B', dataOf(second.result)],
  ] as const;

  const max = Math.max(
    0,
    ...sides.flatMap(([, data]) => data?.timeline.points.map((p) => p.count ?? 0) ?? []),
  );
  const [productA, productB] = sides.map(([, data]) =>
    data ? productOf(data.timeline.points) : null,
  );

  return (
    <>
      {sides.map(([name, data]) =>
        data && data.summary.incomplete_dates.length > 0 ? (
          <p key={name} role="status" className="compare__warning">
            {name} memuat {formatNumber(data.summary.incomplete_dates.length)} hari data tidak
            lengkap; angka pada hari itu bukan 0.
          </p>
        ) : null,
      )}
      {productA && productB && productA !== productB && (
        <p role="status" className="compare__warning">
          Kedua periode memakai produk berbeda (A: {PRODUCT_LABELS[productA]}, B:{' '}
          {PRODUCT_LABELS[productB]}); bandingkan dengan hati-hati.
        </p>
      )}
      <div className="compare__periods">
        <PeriodPanel
          title="Periode A"
          period={a}
          result={first.result}
          retry={first.retry}
          max={max}
        />
        <PeriodPanel
          title="Periode B"
          period={b}
          result={second.result}
          retry={second.retry}
          max={max}
        />
      </div>
    </>
  );
}

/** CP-1…CP-4: perbandingan dua periode untuk satelit, provinsi, dan confidence yang sama (FR-07). */
export default function CompareView() {
  const meta = useMeta();
  const { filters } = useFilters();
  const { periodB, badLink } = usePeriodB();

  // Filter tipe vegetasi hanya dipakai bila berlaku untuk KEDUA periode, supaya keduanya setara.
  const { a, b, droppedNonVeg } = useMemo(() => {
    const second = periodB ? { ...filters, ...periodB } : null;
    const allowed =
      nonVegAvailable(filters, meta) && (second === null || nonVegAvailable(second, meta));
    const exclude_non_veg = filters.exclude_non_veg && allowed;
    return {
      a: { ...filters, exclude_non_veg },
      b: second && { ...second, exclude_non_veg },
      droppedNonVeg: filters.exclude_non_veg && !allowed,
    };
  }, [filters, periodB, meta]);

  return (
    <>
      {badLink && (
        <p role="status" className="compare__warning">
          Nilai Periode B pada tautan tidak valid; memakai nilai bawaan.
        </p>
      )}
      {droppedNonVeg && (
        <p role="status" className="compare__warning">
          Filter tipe vegetasi tidak dipakai: salah satu periode memuat data NRT.
        </p>
      )}
      {b ? (
        <Comparison a={a} b={b} />
      ) : (
        <p className="state state--empty">
          Tidak ada data sebelum Periode A. Pilih Periode B secara manual.
        </p>
      )}
      <section className="panel" aria-label="Catatan metodologi">
        <div className="hd">
          <h3>Catatan metodologi</h3>
        </div>
        <p>
          Perbandingan hanya antar periode dengan satelit dan versi batas wilayah yang sama. Jumlah
          deteksi bergantung pada jumlah lintasan satelit dan bukan ukuran kejadian. Periode
          berstatus sementara (NRT) dapat berubah ketika data arsip (SP) terbit.
        </p>
        <p>Versi batas wilayah: {meta.boundary_version}</p>
      </section>
    </>
  );
}
