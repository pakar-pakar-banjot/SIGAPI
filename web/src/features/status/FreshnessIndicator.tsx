import { useCallback } from 'react';
import { getPipelineStatus } from '../../api/client';
import { useApiQuery } from '../../api/useApiQuery';
import { useMeta } from '../../meta/meta-context';
import { formatAcquired, labelFor, sourceForSatellite } from './freshness';
import { LATENCY_NOTE } from './texts';

/**
 * SH-3: kesegaran data per satelit di setiap halaman. Memakai `getPipelineStatus?limit=1` (G-2);
 * ambang dan status dihitung API, UI hanya menampilkannya.
 */
export default function FreshnessIndicator() {
  const meta = useMeta();
  const fetcher = useCallback(
    (signal: AbortSignal) => getPipelineStatus({ limit: 1 }, { signal }),
    [],
  );
  const { result, retry } = useApiQuery(fetcher);

  return (
    <section
      className="freshness"
      aria-label="Kesegaran data"
      aria-busy={result.status === 'loading'}
    >
      {result.status === 'loading' && <p role="status">Memuat kesegaran data…</p>}
      {result.status === 'error' && (
        <p role="alert">
          Kesegaran data tidak dapat dimuat.{' '}
          <button type="button" onClick={retry}>
            Coba lagi
          </button>
        </p>
      )}
      {result.status === 'success' && (
        <ul className="freshness__list">
          {meta.satellites.map((satellite) => {
            const source = sourceForSatellite(result.data.sources, satellite.satellite);
            const label = labelFor(source, result.data.thresholds);
            return (
              <li key={satellite.satellite}>
                <strong>{satellite.name}</strong>: data terbaru{' '}
                {formatAcquired(source?.latest_acq_datetime_utc ?? null)}.{' '}
                <span>
                  <span aria-hidden="true">{label.icon}</span> {label.text}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <p className="freshness__note">{LATENCY_NOTE}</p>
    </section>
  );
}
