import { useCallback } from 'react';
import { getPipelineStatus } from '../../api/client';
import { useApiQuery } from '../../api/useApiQuery';
import type { PipelineStatus, SourceStatus } from '../../api/types';
import { ErrorState, LoadingState } from '../../components/StateMessage';
import { useMetaStatus } from '../../meta/meta-context';
import { formatWibUtc, shortLabelFor, SOURCE_NAMES, sourceForSatellite } from './freshness';
import { LATENCY_NOTE } from './texts';

/** Tab yang dibiarkan terbuka tetap menampilkan kesegaran terkini. */
export const REFRESH_MS = 5 * 60 * 1000;

interface Item {
  key: string;
  name: string;
  source: SourceStatus | undefined;
}

/**
 * Satu baris per satelit (dari `Meta`). Bila `/meta` belum siap atau gagal, satu baris per sumber
 * yang dilaporkan API, supaya kesegaran tetap terlihat.
 */
function itemsFor(
  data: PipelineStatus,
  satellites: { satellite: SourceStatus['satellite']; name: string }[] | null,
): Item[] {
  if (satellites === null) {
    return data.sources.map((source) => ({
      key: source.source_id,
      name: SOURCE_NAMES[source.source_id],
      source,
    }));
  }
  return satellites.map((satellite) => ({
    key: satellite.satellite,
    name: satellite.name,
    source: sourceForSatellite(data.sources, satellite.satellite),
  }));
}

/**
 * SH-3: kesegaran data per satelit di setiap halaman. Memakai `getPipelineStatus?limit=1` (G-2),
 * dimuat ulang tiap 5 menit; ambang dan status dihitung API, UI hanya menampilkannya.
 */
export default function FreshnessIndicator() {
  const { state } = useMetaStatus();
  const satellites = state.status === 'ready' ? state.meta.satellites : null;
  const fetcher = useCallback(
    (signal: AbortSignal) => getPipelineStatus({ limit: 1 }, { signal }),
    [],
  );
  const { result, retry } = useApiQuery(fetcher, { refreshMs: REFRESH_MS });

  return (
    <section
      className="gc fresh"
      aria-label="Kesegaran data"
      aria-busy={result.status === 'loading'}
    >
      <b>Data terbaru</b>
      {result.status === 'loading' && <LoadingState>Memuat kesegaran data…</LoadingState>}
      {result.status === 'error' && (
        <ErrorState
          error={result.error}
          retry={retry}
          heading="Kesegaran data tidak dapat dimuat."
        />
      )}
      {result.status === 'success' &&
        itemsFor(result.data, satellites).map(({ key, name, source }) => {
          const label = shortLabelFor(source);
          return (
            <span key={key} className={`pill ${label.variant}`}>
              <span aria-hidden="true">{label.icon}</span> {name}
              {source?.latest_acq_datetime_utc
                ? ` · ${formatWibUtc(source.latest_acq_datetime_utc)}`
                : ''}
              <span className="fresh__sub"> · {label.text}</span>
            </span>
          );
        })}
      <span className="mu fresh__note">{LATENCY_NOTE}</span>
    </section>
  );
}
