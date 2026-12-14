import { useCallback, useState, type ReactNode } from 'react';
import { getSummary, getTimeline } from '../../api/client';
import type { Granularity, Notice, Summary, Timeline } from '../../api/types';
import { useApiQuery } from '../../api/useApiQuery';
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

function KpiCards({ data }: { data: Summary }) {
  const meta = useMeta();
  const { filters } = useFilters();
  const national = filters.province_code === null;
  return (
    <div className="kpi">
      <article className="kpi__card">
        <h4>Total deteksi hotspot</h4>
        <p className="kpi__value">{formatNumber(data.total_detections)}</p>
        {data.incomplete_dates.length > 0 && (
          <p className="kpi__note">
            Data tidak lengkap pada {dateList(data.incomplete_dates)}; tidak dihitung sebagai 0.
          </p>
        )}
        {data.partial_dates.length > 0 && (
          <p className="kpi__note">Masih sebagian: {dateList(data.partial_dates)}.</p>
        )}
      </article>
      {national && (
        <article className="kpi__card">
          <h4>Provinsi dengan deteksi hotspot</h4>
          <p className="kpi__value">
            {formatNumber(data.active_provinces)} dari {formatNumber(meta.provinces.length)}
          </p>
        </article>
      )}
      <article className="kpi__card">
        <h4>Deteksi hotspot di luar provinsi</h4>
        {data.outside_count === null ? (
          <p className="kpi__note">Tidak berlaku untuk satu provinsi.</p>
        ) : (
          <>
            <p className="kpi__value">{formatNumber(data.outside_count)}</p>
            <p className="kpi__note">
              Di luar poligon {formatNumber(meta.provinces.length)} provinsi (dihitung per tanggal
              UTC); tidak ikut total provinsi maupun peringkat.
            </p>
          </>
        )}
      </article>
    </div>
  );
}

function TimelinePanel({
  data,
  onGranularity,
}: {
  data: Timeline;
  onGranularity: (value: Granularity) => void;
}) {
  const empty = data.points.every((p) => p.status !== 'INCOMPLETE' && !p.count);
  return (
    <>
      <fieldset className="timeline__granularity">
        <legend>Granularitas</legend>
        {(['daily', 'monthly'] as const).map((value) => (
          <label key={value}>
            <input
              type="radio"
              name="granularity"
              checked={data.granularity === value}
              onChange={() => onGranularity(value)}
            />
            {value === 'daily' ? 'Harian' : 'Bulanan'}
          </label>
        ))}
      </fieldset>
      {empty ? (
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
      )}
    </>
  );
}

/**
 * DB-1…DB-4: kartu KPI dan linimasa untuk filter global; `notices[]` API tampil di SH-6.
 * `children` dirender di antara KPI dan linimasa supaya urutan DOM (dan urutan Tab) sama dengan
 * urutan visual Dashboard: KPI, peta, peringkat, linimasa.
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
      {children}
      <QueryState title="Linimasa deteksi hotspot" result={timeline.result} retry={timeline.retry}>
        {(data) => <TimelinePanel data={data} onGranularity={setRequested} />}
      </QueryState>
    </div>
  );
}
