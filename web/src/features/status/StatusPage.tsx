import { useCallback, useState } from 'react';
import { getPipelineStatus } from '../../api/client';
import { useApiQuery } from '../../api/useApiQuery';
import type { PipelineStatus, Run, RunStatus, SourceStatus } from '../../api/types';
import QueryState from '../../components/QueryState';
import { EmptyState } from '../../components/StateMessage';
import { formatUtc } from '../map/format';
import { formatNumber } from '../summary/format';
import { formatAcquired, labelFor, SOURCE_NAMES } from './freshness';
import { LATENCY_NOTE } from './texts';

type ModeFilter = 'all' | Run['mode'];
type StatusFilter = 'all' | RunStatus;

const RUN_STATUSES: RunStatus[] = ['SUCCESS', 'NO_CHANGE', 'SKIPPED', 'FAILED'];
const MODE_LABELS: Record<Run['mode'], string> = {
  incremental: 'inkremental',
  backfill: 'pengisian ulang (backfill)',
};
const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  SUCCESS: 'berhasil',
  NO_CHANGE: 'tanpa perubahan',
  SKIPPED: 'dilewati',
  FAILED: 'gagal',
};

const time = (value: string | null): string => (value === null ? 'belum ada' : formatUtc(value));

function SourcesTable({ data }: { data: PipelineStatus }) {
  return (
    <div className="table-scroll">
      <table className="status-table">
        <caption>Kesegaran dan kondisi per sumber</caption>
        <thead>
          <tr>
            <th scope="col">Sumber</th>
            <th scope="col">Kesegaran</th>
            <th scope="col">Data terbaru (UTC / WIB)</th>
            <th scope="col">Poll terakhir berhasil (UTC)</th>
            <th scope="col">Kondisi</th>
          </tr>
        </thead>
        <tbody>
          {data.sources.map((source: SourceStatus) => {
            const label = labelFor(source, data.thresholds);
            return (
              <tr key={source.source_id}>
                <th scope="row">{SOURCE_NAMES[source.source_id]}</th>
                <td>
                  <span aria-hidden="true">{label.icon}</span> {label.text}
                </td>
                <td>
                  {formatAcquired(source.latest_acq_datetime_utc)}
                  {source.data_age_hours !== null && source.processing_level === 'NRT' && (
                    <> (umur {formatNumber(source.data_age_hours)} jam)</>
                  )}
                </td>
                <td>{time(source.last_success_at_utc)}</td>
                <td>
                  {source.state === 'degraded'
                    ? `terganggu: ${formatNumber(source.consecutive_failures)} kegagalan berturut-turut`
                    : 'normal'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function RunRow({ run }: { run: Run }) {
  const rejected = Object.entries(run.rejected_by_reason);
  return (
    <tr>
      <td>{formatUtc(run.started_at_utc)}</td>
      <td>{SOURCE_NAMES[run.source_id]}</td>
      <td>{MODE_LABELS[run.mode]}</td>
      <td>
        {run.status === 'FAILED' && <span aria-hidden="true">✖ </span>}
        {RUN_STATUS_LABELS[run.status]}
      </td>
      <td>
        {run.window_start} ({formatNumber(run.window_days)} hari)
      </td>
      <td>{formatNumber(run.rows_read)}</td>
      <td>{formatNumber(run.events_loaded)}</td>
      <td>{formatNumber(run.rejected_count)}</td>
      <td>
        <details>
          <summary>Rincian</summary>
          <dl className="status-detail">
            <div>
              <dt>Selesai (UTC)</dt>
              <dd>{time(run.finished_at_utc)}</dd>
            </div>
            <div>
              <dt>Duplikat</dt>
              <dd>{formatNumber(run.duplicate_rows)}</dd>
            </div>
            <div>
              <dt>Di luar provinsi</dt>
              <dd>{formatNumber(run.outside_count)}</dd>
            </div>
            <div>
              <dt>Ditolak per alasan</dt>
              <dd>
                {rejected.length === 0
                  ? 'tidak ada'
                  : rejected.map(([reason, n]) => `${reason}: ${formatNumber(n)}`).join(', ')}
              </dd>
            </div>
            {run.error_code !== null && (
              <div>
                <dt>Kode galat</dt>
                <dd>{run.error_code}</dd>
              </div>
            )}
            {run.error_detail !== null && (
              <div>
                <dt>Detail galat</dt>
                <dd>{run.error_detail}</dd>
              </div>
            )}
            <div>
              <dt>Peringatan</dt>
              <dd>{run.warnings.length === 0 ? 'tidak ada' : run.warnings.join('; ')}</dd>
            </div>
          </dl>
        </details>
      </td>
    </tr>
  );
}

function RunsTable({ data, filtered }: { data: PipelineStatus; filtered: boolean }) {
  if (data.runs.length === 0) {
    return (
      <EmptyState>
        {filtered
          ? 'Tidak ada run yang cocok dengan filter ini.'
          : 'Belum ada run pipeline yang tercatat (API membaca run bulan ini dan bulan lalu).'}
      </EmptyState>
    );
  }
  return (
    <>
      <div className="table-scroll">
        <table className="status-table">
          <caption>Run terbaru</caption>
          <thead>
            <tr>
              <th scope="col">Mulai (UTC)</th>
              <th scope="col">Sumber</th>
              <th scope="col">Mode</th>
              <th scope="col">Status</th>
              <th scope="col">Jendela</th>
              <th scope="col">Baris dibaca</th>
              <th scope="col">Deteksi hotspot dimuat</th>
              <th scope="col">Ditolak</th>
              <th scope="col">
                <span className="visually-hidden">Rincian</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.runs.map((run) => (
              <RunRow key={run.run_id} run={run} />
            ))}
          </tbody>
        </table>
      </div>
      {data.truncated && (
        <p role="status" className="status-note">
          Menampilkan {formatNumber(data.runs.length)} run terbaru; ada run lebih lama yang tidak
          ditampilkan.
        </p>
      )}
    </>
  );
}

/** ST-1…ST-5: kesegaran per sumber, kondisi poll, dan run terbaru (FR-13, FR-14, FR-20). */
export default function StatusPage() {
  const [mode, setMode] = useState<ModeFilter>('all');
  const [status, setStatus] = useState<StatusFilter>('all');
  const fetcher = useCallback(
    (signal: AbortSignal) =>
      getPipelineStatus(
        {
          ...(mode === 'all' ? {} : { mode }),
          ...(status === 'all' ? {} : { status }),
        },
        { signal },
      ),
    [mode, status],
  );
  const { result, retry } = useApiQuery(fetcher);
  const filtered = mode !== 'all' || status !== 'all';

  return (
    <section className="page page--scroll" aria-labelledby="page-status">
      <h2 id="page-status">Status pipeline</h2>
      <div className="overview">
        <p className="status-note page__lead">{LATENCY_NOTE}</p>
        <fieldset className="status-filter">
          <legend>Filter run</legend>
          <label>
            Mode
            <select value={mode} onChange={(e) => setMode(e.target.value as ModeFilter)}>
              <option value="all">Semua</option>
              <option value="incremental">{MODE_LABELS.incremental}</option>
              <option value="backfill">{MODE_LABELS.backfill}</option>
            </select>
          </label>
          <label>
            Status
            <select value={status} onChange={(e) => setStatus(e.target.value as StatusFilter)}>
              <option value="all">Semua</option>
              {RUN_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {RUN_STATUS_LABELS[s]}
                </option>
              ))}
            </select>
          </label>
        </fieldset>
        <QueryState title="Status sumber dan run" result={result} retry={retry}>
          {(data) =>
            data.sources.length === 0 && data.runs.length === 0 && !filtered ? (
              <EmptyState>
                Belum ada run pipeline yang tercatat (API membaca run bulan ini dan bulan lalu),
                sehingga status sumber belum tersedia.
              </EmptyState>
            ) : (
              <>
                {data.sources.length > 0 && <SourcesTable data={data} />}
                <RunsTable data={data} filtered={filtered} />
              </>
            )
          }
        </QueryState>
      </div>
    </section>
  );
}
