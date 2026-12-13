import { useCallback, useMemo, useState } from 'react';
import { ApiError, getDetections } from '../../api/client';
import { useApiQuery } from '../../api/useApiQuery';
import BaseMap from '../../components/BaseMap';
import { addDays, dayCount, isRealDate, toApiFilters } from '../../filters/filters';
import { useFilters } from '../../filters/filter-context';
import { useMeta } from '../../meta/meta-context';
import { formatNumber } from '../summary/format';
import { useBoundaries, type BoundariesState } from './boundaries';
import BoundaryLayer from './BoundaryLayer';
import DetectionLayer from './DetectionLayer';

interface Range {
  from: string;
  to: string;
}

const NATIONAL_PROMPT = 'Pilih provinsi untuk melihat titik deteksi hotspot.';
const BOUNDARY_UNAVAILABLE = 'Lapisan batas provinsi tidak tersedia; titik tetap ditampilkan.';
const BOUNDARY_APPROXIMATE =
  'Garis batas provinsi hanya perkiraan untuk tampilan; titik di dekat batas bisa tampak di sisi yang berbeda.';

/** Catatan di bawah peta: atribusi batas (FR-G5) dan peringatan perkiraan, atau pemberitahuan tidak tersedia. */
function BoundaryNotes({
  boundaries,
  dataBoundaryVersion,
}: {
  boundaries: BoundariesState;
  dataBoundaryVersion?: string;
}) {
  const meta = useMeta();
  if (boundaries.status === 'loading') return null;
  if (boundaries.status === 'unavailable') {
    return <p className="map-note">{BOUNDARY_UNAVAILABLE}</p>;
  }
  const { attribution, boundary_version: version } = boundaries.data;
  // Pembanding: versi dari data titik bila ada; bila tidak (tampilan nasional), versi dari getMeta.
  const compareWith = dataBoundaryVersion ?? meta.boundary_version;
  return (
    <div className="map-note">
      {attribution && <p>{attribution}</p>}
      <p>{BOUNDARY_APPROXIMATE}</p>
      {version && compareWith !== version && (
        <p>
          Versi batas pada garis peta ({version}) berbeda dari versi batas data ({compareWith}).
        </p>
      )}
    </div>
  );
}

/** DB-6: peta titik deteksi. Tampilan nasional tidak memuat titik (HD-21); titik hanya per provinsi. */
export default function MapSection() {
  const { filters } = useFilters();
  const boundaries = useBoundaries();
  if (filters.province_code === null) {
    return (
      <section className="panel" aria-label="Peta deteksi hotspot">
        <h3>Peta</h3>
        <p className="state state--empty">{NATIONAL_PROMPT}</p>
        <BaseMap>
          {boundaries.status === 'ready' && (
            <BoundaryLayer boundaries={boundaries.data} selected={null} />
          )}
        </BaseMap>
        <BoundaryNotes boundaries={boundaries} />
      </section>
    );
  }
  // key: pilihan sub-rentang dan batas titik kembali ke bawaan bila provinsi atau rentang filter berganti
  return (
    <ProvinceMap
      key={`${filters.province_code}|${filters.date_from}|${filters.date_to}`}
      province={filters.province_code}
      boundaries={boundaries}
    />
  );
}

/** DB-6r: sub-rentang peta dibatasi `meta.limits.detections_max_days` dan harus di dalam rentang filter. */
function RangePicker({
  range,
  bounds,
  maxDays,
  onApply,
}: {
  range: Range;
  bounds: Range;
  maxDays: number;
  onApply: (range: Range) => void;
}) {
  const [draft, setDraft] = useState(range);
  const inBounds = (d: string) => isRealDate(d) && d >= bounds.from && d <= bounds.to;
  let problem: string | null = null;
  if (!inBounds(draft.from) || !inBounds(draft.to) || draft.from > draft.to) {
    problem = 'Rentang peta harus di dalam rentang filter, dan awal tidak melebihi akhir.';
  } else if (dayCount(draft.from, draft.to) > maxDays) {
    problem = `Rentang peta maksimum ${maxDays} hari.`;
  }

  const change = (next: Range) => {
    setDraft(next);
    const ok =
      inBounds(next.from) &&
      inBounds(next.to) &&
      next.from <= next.to &&
      dayCount(next.from, next.to) <= maxDays;
    if (ok) onApply(next);
  };

  return (
    <div className="map-range">
      <label>
        Rentang peta: dari
        <input
          type="date"
          value={draft.from}
          min={bounds.from}
          max={bounds.to}
          onChange={(e) => change({ ...draft, from: e.target.value })}
        />
      </label>
      <label>
        sampai
        <input
          type="date"
          value={draft.to}
          min={bounds.from}
          max={bounds.to}
          onChange={(e) => change({ ...draft, to: e.target.value })}
        />
      </label>
      <span className="map-range__hint">(maksimum {maxDays} hari, di dalam rentang filter)</span>
      {problem && <p role="alert">{problem}</p>}
    </div>
  );
}

function ProvinceMap({ province, boundaries }: { province: string; boundaries: BoundariesState }) {
  const meta = useMeta();
  const { filters } = useFilters();
  const maxDays = meta.limits.detections_max_days;

  const bounds = useMemo<Range>(
    () => ({ from: filters.date_from, to: filters.date_to }),
    [filters.date_from, filters.date_to],
  );
  // Bawaan: hari-hari terakhir di dalam rentang filter, selebar batas peta.
  const defaultRange: Range = {
    from:
      addDays(bounds.to, -(maxDays - 1)) > bounds.from
        ? addDays(bounds.to, -(maxDays - 1))
        : bounds.from,
    to: bounds.to,
  };
  const [range, setRange] = useState<Range>(defaultRange);
  const [limit, setLimit] = useState<number | undefined>(undefined);

  // Filter peta: filter global dengan sub-rentang; exclude_non_veg dinilai ulang untuk sub-rentang itu.
  const queryKey = JSON.stringify(
    toApiFilters(
      { ...filters, province_code: province, date_from: range.from, date_to: range.to },
      meta,
    ),
  );
  const apiFilters = useMemo(
    () => JSON.parse(queryKey) as Parameters<typeof getDetections>[0],
    [queryKey],
  );
  const fetcher = useCallback(
    (signal: AbortSignal) => getDetections(apiFilters, limit, { signal }),
    [apiFilters, limit],
  );
  const { result, retry } = useApiQuery(fetcher);

  return (
    <section
      className="panel"
      aria-label="Peta deteksi hotspot"
      aria-busy={result.status === 'loading'}
    >
      <h3>Peta</h3>
      <RangePicker range={range} bounds={bounds} maxDays={maxDays} onApply={setRange} />
      {result.status === 'loading' && (
        <p role="status" className="state state--loading">
          Memuat titik deteksi hotspot…
        </p>
      )}
      {result.status === 'error' && (
        <div role="alert" className="state state--error">
          <p>Titik deteksi hotspot tidak dapat dimuat.</p>
          <p>{result.error.message}</p>
          {result.error instanceof ApiError && result.error.requestId && (
            <p>ID permintaan: {result.error.requestId}</p>
          )}
          <button type="button" onClick={retry}>
            Coba lagi
          </button>
        </div>
      )}
      {result.status === 'success' && (
        <>
          {result.data.features.length === 0 && (
            <p className="state state--empty">
              Tidak ada deteksi hotspot untuk provinsi dan rentang ini.
            </p>
          )}
          {result.data.truncated && (
            <p role="status" className="map-truncated">
              Menampilkan {formatNumber(result.data.returned_count)} dari{' '}
              {formatNumber(result.data.total_count)} deteksi hotspot. Peta dibatasi agar tetap
              cepat; persempit rentang atau filter.
              {limit !== meta.limits.detections_max && (
                <>
                  {' '}
                  <button type="button" onClick={() => setLimit(meta.limits.detections_max)}>
                    Tampilkan hingga {formatNumber(meta.limits.detections_max)} titik
                  </button>
                </>
              )}
            </p>
          )}
        </>
      )}
      <BaseMap>
        {boundaries.status === 'ready' && (
          <BoundaryLayer
            boundaries={boundaries.data}
            selected={province}
            fitToProvince={
              result.status === 'error' ||
              (result.status === 'success' && result.data.features.length === 0)
            }
          />
        )}
        {result.status === 'success' && <DetectionLayer data={result.data} />}
      </BaseMap>
      <BoundaryNotes
        boundaries={boundaries}
        dataBoundaryVersion={result.status === 'success' ? result.data.boundary_version : undefined}
      />
    </section>
  );
}
