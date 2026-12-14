import { useCallback, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { getSummary, getTimeline, type ApiFilters } from '../../api/client';
import type { Granularity, PeriodProcessingLevel, Summary, Timeline } from '../../api/types';
import { useApiQuery, type QueryResult } from '../../api/useApiQuery';
import QueryState from '../../components/QueryState';
import { useFilters } from '../../filters/filter-context';
import { dayCount, nonVegAvailable } from '../../filters/filters';
import { useMeta } from '../../meta/meta-context';
import { formatDate, formatNumber } from '../summary/format';
import TimelineChart from '../summary/TimelineChart';
import { isValidPeriod, previousPeriod, productOf, type Period } from './periods';

const PRODUCT_LABELS: Record<PeriodProcessingLevel, string> = {
  SP: 'arsip (SP)',
  NRT: 'sementara (NRT)',
  MIXED: 'campuran SP dan NRT',
};

const productLabel = (product: PeriodProcessingLevel | null) =>
  product ? PRODUCT_LABELS[product] : 'tidak tersedia';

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

/** CP-2a/2b: ringkasan dan linimasa satu periode. */
function PeriodPanel({ title, period, result, retry, max }: PeriodPanelProps) {
  const meta = useMeta();
  const { filters } = useFilters();
  const satellite = meta.satellites.find((s) => s.satellite === filters.satellite[0]);
  return (
    <QueryState title={title} result={result} retry={retry}>
      {({ summary, timeline }) => (
        <>
          <p className="compare__range">
            {formatDate(period.date_from)} – {formatDate(period.date_to)} (
            {formatNumber(dayCount(period.date_from, period.date_to))} hari)
          </p>
          <dl className="compare__figures">
            <div>
              <dt>Total deteksi hotspot</dt>
              <dd>{formatNumber(summary.total_detections)}</dd>
            </div>
            {filters.province_code === null && (
              <div>
                <dt>Provinsi dengan deteksi hotspot</dt>
                <dd>{formatNumber(summary.active_provinces)}</dd>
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
          <p className="compare__meta">
            Satelit: {satellite?.name ?? filters.satellite[0]} · Produk:{' '}
            {productLabel(productOf(timeline.points))} · Versi batas: {meta.boundary_version}
          </p>
        </>
      )}
    </QueryState>
  );
}

interface PeriodPickerProps {
  value: Period | null;
  onApply: (period: Period) => void;
}

/** CP-1: pemilih periode B. */
function PeriodPicker({ value, onApply }: PeriodPickerProps) {
  const meta = useMeta();
  const { min_date, max_date } = meta.data_range;
  const [draft, setDraft] = useState<Period>(value ?? { date_from: '', date_to: '' });

  const change = (next: Period) => {
    setDraft(next);
    if (isValidPeriod(next, meta)) onApply(next);
  };

  return (
    <fieldset className="compare__picker">
      <legend>Periode B</legend>
      <label>
        B dari
        <input
          type="date"
          value={draft.date_from}
          min={min_date}
          max={max_date}
          onChange={(event) => change({ ...draft, date_from: event.target.value })}
        />
      </label>
      <label>
        B sampai
        <input
          type="date"
          value={draft.date_to}
          min={min_date}
          max={max_date}
          onChange={(event) => change({ ...draft, date_to: event.target.value })}
        />
      </label>
      {!isValidPeriod(draft, meta) && (
        <span role="alert" className="filter-bar__hint">
          Periode B harus ada di {min_date} sampai {max_date}, dan awal tidak melebihi akhir.
        </span>
      )}
    </fieldset>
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
  const [search, setSearch] = useSearchParams();
  const rawFrom = search.get('b_from');
  const rawTo = search.get('b_to');

  const { date_from, date_to } = filters;
  const periodB = useMemo(() => {
    const fromUrl = { date_from: rawFrom ?? '', date_to: rawTo ?? '' };
    if (isValidPeriod(fromUrl, meta)) return fromUrl;
    return previousPeriod({ date_from, date_to }, meta);
  }, [rawFrom, rawTo, date_from, date_to, meta]);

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

  const applyB = (next: Period) => {
    const params = new URLSearchParams(search);
    params.set('b_from', next.date_from);
    params.set('b_to', next.date_to);
    setSearch(params);
  };

  const badLink =
    (rawFrom !== null || rawTo !== null) &&
    !isValidPeriod({ date_from: rawFrom ?? '', date_to: rawTo ?? '' }, meta);

  return (
    <>
      {badLink && (
        <p role="status" className="compare__warning">
          Nilai Periode B pada tautan tidak valid; memakai nilai bawaan.
        </p>
      )}
      <p className="page__lead">
        Periode A mengikuti <strong>Dari</strong> dan <strong>Sampai</strong> pada filter; provinsi,
        confidence, dan satelit berlaku untuk kedua periode. Perbandingan antar satelit (NOAA-20 vs
        NOAA-21) tidak tersedia.
      </p>
      <PeriodPicker
        key={`${periodB?.date_from}|${periodB?.date_to}`}
        value={periodB}
        onApply={applyB}
      />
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
        <h3>Catatan metodologi</h3>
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
