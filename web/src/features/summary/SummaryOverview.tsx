import { useCallback, useState, type ReactNode } from 'react';
import { getSummary, getTimeline } from '../../api/client';
import type { Granularity, Notice, Summary, Timeline } from '../../api/types';
import { useApiQuery, type QueryResult } from '../../api/useApiQuery';
import QueryState from '../../components/QueryState';
import { EmptyState } from '../../components/StateMessage';
import { useFilters } from '../../filters/filter-context';
import { useMeta } from '../../meta/meta-context';
import { formatDate, formatNumber } from './format';
import TimelineChart from './TimelineChart';

const MAX_LISTED_DATES = 5;

function dateList(dates: string[]): string {
  const shown = dates.slice(0, MAX_LISTED_DATES).map(formatDate).join(', ');
  const rest = dates.length - MAX_LISTED_DATES;
  return rest > 0 ? `${shown}, dan ${rest} tanggal lainnya` : shown;
}

/** SH-6: `notices[]` dari API, tanpa duplikat kode antara ringkasan dan linimasa. */
function mergeNotices(...lists: (Notice[] | undefined)[]): Notice[] {
  const seen = new Set<string>();
  return lists
    .flatMap((list) => list ?? [])
    .filter((notice) => !seen.has(notice.code) && seen.add(notice.code));
}

const ICON_PROPS = {
  width: 20,
  height: 20,
  viewBox: '0 0 24 24',
  fill: 'none',
  strokeWidth: 2,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
  'aria-hidden': true,
} as const;

function KpiCards({ data }: { data: Summary }) {
  const meta = useMeta();
  const { filters } = useFilters();
  const national = filters.province_code === null;
  const range = `${formatDate(filters.date_from)} – ${formatDate(filters.date_to)}`;
  return (
    <div className="kpi">
      <article className="gc kpi__card kpi__card--hero">
        <div className="kpi__top">
          <h4>Total deteksi hotspot</h4>
          <span className="ti">
            <svg {...ICON_PROPS} stroke="#fff">
              <path d="M12 2c1 4 5 6 5 11a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-4-1-6 1-10z" />
            </svg>
          </span>
        </div>
        <p className="kpi__value kpi__value--lg">{formatNumber(data.total_detections)}</p>
        <div className="kpi__sub">
          <p className="kpi__note">
            {range}
            {national ? ` · ${formatNumber(meta.provinces.length)} provinsi` : ''}
          </p>
          {data.incomplete_dates.length > 0 && (
            <p className="kpi__note">
              Data tidak lengkap pada {dateList(data.incomplete_dates)}; tidak dihitung sebagai 0.
            </p>
          )}
          {data.partial_dates.length > 0 && (
            <p className="kpi__note">Masih sebagian: {dateList(data.partial_dates)}.</p>
          )}
        </div>
      </article>
      {national && (
        <article className="gc kpi__card">
          <div className="kpi__top">
            <h4>Provinsi dengan deteksi hotspot</h4>
            <span className="ti">
              <svg {...ICON_PROPS} stroke="#C93A12">
                <path d="M12 21s7-6 7-12a7 7 0 0 0-14 0c0 6 7 12 7 12z" />
                <circle cx="12" cy="9" r="2.5" />
              </svg>
            </span>
          </div>
          <p className="kpi__value">
            {formatNumber(data.active_provinces)}{' '}
            <span className="kpi__unit">dari {formatNumber(meta.provinces.length)}</span>
          </p>
          <div className="kpi__sub">
            <p className="kpi__note">Tampilan nasional</p>
          </div>
        </article>
      )}
      <article className="gc kpi__card">
        <div className="kpi__top">
          <h4>Deteksi hotspot di luar provinsi</h4>
          <span className="ti">
            <svg {...ICON_PROPS} stroke="#C93A12">
              <circle cx="12" cy="12" r="9" strokeDasharray="3 3" />
              <circle cx="12" cy="12" r="2" />
            </svg>
          </span>
        </div>
        {data.outside_count === null ? (
          <>
            <p className="kpi__value kpi__value--empty" aria-hidden="true" />
            <div className="kpi__sub">
              <p className="kpi__note">Tidak berlaku untuk satu provinsi.</p>
            </div>
          </>
        ) : (
          <>
            <p className="kpi__value">{formatNumber(data.outside_count)}</p>
            <div className="kpi__sub">
              <p className="kpi__note">
                Per tanggal UTC · tidak ikut total provinsi maupun peringkat (di luar poligon{' '}
                {formatNumber(meta.provinces.length)} provinsi).
              </p>
            </div>
          </>
        )}
      </article>
    </div>
  );
}

/** Pilihan granularitas linimasa, berbentuk segmented pil di kanan judul. */
function GranularityToggle({
  result,
  onGranularity,
}: {
  result: QueryResult<Timeline>;
  onGranularity: (value: Granularity) => void;
}) {
  if (result.status !== 'success') return null;
  return (
    <fieldset className="seg">
      <legend className="visually-hidden">Granularitas</legend>
      {(['daily', 'monthly'] as const).map((value) => (
        <label key={value} className="seg__item">
          <input
            type="radio"
            name="granularity"
            checked={result.data.granularity === value}
            onChange={() => onGranularity(value)}
          />
          <span>{value === 'daily' ? 'Harian' : 'Bulanan'}</span>
        </label>
      ))}
    </fieldset>
  );
}

function TimelinePanel({ data }: { data: Timeline }) {
  const empty = data.points.every((p) => p.status !== 'INCOMPLETE' && !p.count);
  return empty ? (
    <EmptyState>Tidak ada deteksi hotspot untuk filter ini.</EmptyState>
  ) : (
    <>
      <TimelineChart points={data.points} granularity={data.granularity} />
      <ul className="timeline__legend">
        <li>Batang: jumlah deteksi hotspot</li>
        <li>Arsir: data tidak lengkap (bukan 0)</li>
        <li>Garis putus-putus: sebagian (belum final)</li>
        <li>Garis di bawah sumbu: sementara (data NRT)</li>
      </ul>
    </>
  );
}

/**
 * DB-1…DB-4: kartu KPI dan linimasa untuk filter global; `notices[]` API tampil di SH-6.
 * `children` dirender di antara KPI dan linimasa supaya urutan DOM (dan urutan Tab) sama dengan
 * urutan visual Dashboard: KPI, linimasa, peringkat, peta.
 */
export default function SummaryOverview({ children }: { children?: ReactNode }) {
  const { apiFilters } = useFilters();
  const [requested, setRequested] = useState<Granularity | undefined>(undefined);

  const fetchSummary = useCallback(
    (signal: AbortSignal) => getSummary(apiFilters, { signal }),
    [apiFilters],
  );
  const fetchTimeline = useCallback(
    (signal: AbortSignal) => getTimeline(apiFilters, requested, { signal }),
    [apiFilters, requested],
  );
  const summary = useApiQuery(fetchSummary);
  const timeline = useApiQuery(fetchTimeline);

  const notices = mergeNotices(
    summary.result.status === 'success' ? summary.result.data.notices : undefined,
    timeline.result.status === 'success' ? timeline.result.data.notices : undefined,
  );

  return (
    <div className="overview">
      {notices.length > 0 && (
        <ul className="notices notices--api" aria-label="Pemberitahuan data">
          {notices.map((notice) => (
            <li key={notice.code} data-code={notice.code}>
              {notice.message}
            </li>
          ))}
        </ul>
      )}
      <QueryState title="Ringkasan" result={summary.result} retry={summary.retry}>
        {(data) => <KpiCards data={data} />}
      </QueryState>
      <QueryState
        title="Linimasa deteksi hotspot"
        result={timeline.result}
        retry={timeline.retry}
        aside={<GranularityToggle result={timeline.result} onGranularity={setRequested} />}
      >
        {(data) => <TimelinePanel data={data} />}
      </QueryState>
      {children}
    </div>
  );
}
