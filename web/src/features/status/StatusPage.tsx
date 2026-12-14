import { useCallback, useState } from 'react';
import { getPipelineStatus } from '../../api/client';
import { useApiQuery } from '../../api/useApiQuery';
import type { PipelineStatus, Run, RunStatus, SourceStatus } from '../../api/types';
import { EmptyState, ErrorState, LoadingState } from '../../components/StateMessage';
import { formatNumber } from '../summary/format';
import {
  formatLongWib,
  formatShortWib,
  labelFor,
  SATELLITE_SHORT,
  SOURCE_SHORT,
} from './freshness';
import { LATENCY_NOTE } from './texts';

type ModeFilter = 'all' | Run['mode'];
type StatusFilter = 'all' | RunStatus;

const RUN_STATUSES: RunStatus[] = ['SUCCESS', 'NO_CHANGE', 'SKIPPED', 'FAILED'];
const MODE_LABELS: Record<Run['mode'], string> = {
  incremental: 'Inkremental',
  backfill: 'Backfill',
};
const RUN_STATUS_LABELS: Record<RunStatus, string> = {
  SUCCESS: 'berhasil',
  NO_CHANGE: 'tanpa perubahan',
  SKIPPED: 'dilewati',
  FAILED: 'gagal',
};
/** Varian warna lencana (warna hanya tambahan; ikon dan teks tetap ada). */
const RUN_VARIANT: Record<RunStatus, string> = {
  SUCCESS: 'ok',
  NO_CHANGE: 'ar',
  SKIPPED: 'wn',
  FAILED: 'bd',
};
const FRESHNESS_VARIANT: Record<string, string> = {
  '✔': 'ok',
  '▲': 'wn',
  '✖': 'bd',
  '▣': 'ar',
  '○': 'ar',
};

function RunPill({ status }: { status: RunStatus }) {
  return (
    <span className={`pill pill--caps ${RUN_VARIANT[status]}`}>
      {status === 'FAILED' && <span aria-hidden="true">✖</span>}
      {RUN_STATUS_LABELS[status]}
    </span>
  );
}

function ageText(source: SourceStatus): string {
  if (source.processing_level === 'SP') return 'Arsip, tidak dihitung basi';
  if (source.data_age_hours === null) return 'belum ada';
  return `umur ${formatNumber(source.data_age_hours)} jam`;
}

/** Satu kartu per sumber: kesegaran data terbaru (ST-1). */
function SourceCards({ data }: { data: PipelineStatus }) {
  return (
    <ul className="src-cards" aria-label="Kesegaran dan kondisi per sumber">
      {data.sources.map((source) => {
        const label = labelFor(source, data.thresholds);
        const archive = source.processing_level === 'SP';
        return (
          <li
            key={source.source_id}
            className="gc src-card"
            aria-label={`${SATELLITE_SHORT[source.source_id]}, ${archive ? 'arsip (SP)' : 'NRT'}`}
          >
            <div className="src-card__head">
              <b>{SATELLITE_SHORT[source.source_id]}</b>
              <span className={`pill ${FRESHNESS_VARIANT[label.icon] ?? 'ar'}`}>
                <span aria-hidden="true">{label.icon}</span> {label.text}
              </span>
            </div>
            <span className="mu">
              {archive ? 'Sumber SP · data arsip' : 'Sumber NRT (sementara)'}
            </span>
            <dl className="kvl-list">
              <div className="kvl">
                <dt className="mu">Data terbaru</dt>
                <dd>{formatLongWib(source.latest_acq_datetime_utc)}</dd>
              </div>
              <div className="kvl">
                <dt className="mu">Umur data</dt>
                <dd>{ageText(source)}</dd>
              </div>
            </dl>
          </li>
        );
      })}
    </ul>
  );
}

/** Kondisi poll per sumber (ST-2). */
function PollCard({ data }: { data: PipelineStatus }) {
  return (
    <section className="gc" aria-label="Kondisi poll">
      <div className="poll">
        {data.sources.map((source) => (
          <div key={source.source_id} className="poll__row">
            <b className="poll__name">{SOURCE_SHORT[source.source_id]}</b>
            <div className="kvl">
              <span className="mu">Poll terakhir yang berhasil</span>
              <b>{formatLongWib(source.last_success_at_utc).replace(/ \(UTC.*\)$/, '')}</b>
            </div>
            <div className="kvl">
              <span className="mu">Kegagalan berturut-turut</span>
              <b>{formatNumber(source.consecutive_failures)}</b>
            </div>
            <div className="kvl kvl--start">
              <span className="mu">Kondisi</span>
              {source.state === 'degraded' ? (
                <span className="pill wn">
                  <span aria-hidden="true">▲</span> Terganggu
                </span>
              ) : (
                <span className="pill ok">
                  <span aria-hidden="true">●</span> Normal
                </span>
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function RunDetail({ run }: { run: Run }) {
  const rejected = Object.entries(run.rejected_by_reason);
  return (
    <section className="gc" aria-label="Rincian run">
      <div className="hd">
        <h3>
          Rincian run · {SOURCE_SHORT[run.source_id]}, {formatShortWib(run.started_at_utc)}
        </h3>
        <RunPill status={run.status} />
      </div>
      <dl className="detail">
        <div className="kvl">
          <dt className="mu">Selesai (WIB)</dt>
          <dd>{formatShortWib(run.finished_at_utc)}</dd>
        </div>
        <div className="kvl">
          <dt className="mu">Jendela data mulai</dt>
          <dd>{run.window_start}</dd>
        </div>
        {run.error_code !== null && (
          <div className="kvl">
            <dt className="mu">Kode galat</dt>
            <dd className="detail__strong">{run.error_code}</dd>
          </div>
        )}
        {run.error_detail !== null && (
          <div className="kvl detail__wide">
            <dt className="mu">Detail galat (sudah diredaksi)</dt>
            <dd>{run.error_detail}</dd>
          </div>
        )}
        <div className="kvl">
          <dt className="mu">Ditolak per kode alasan</dt>
          <dd>
            {rejected.length === 0
              ? 'Tidak ada baris ditolak'
              : rejected.map(([reason, n]) => `${reason}: ${formatNumber(n)}`).join(', ')}
          </dd>
        </div>
        <div className="kvl">
          <dt className="mu">Peringatan</dt>
          <dd>{run.warnings.length === 0 ? 'tidak ada' : run.warnings.join('; ')}</dd>
        </div>
      </dl>
    </section>
  );
}

interface RunsTableProps {
  data: PipelineStatus;
  filtered: boolean;
  selected: Run | undefined;
  onSelect: (runId: string) => void;
}

function RunsTable({ data, filtered, selected, onSelect }: RunsTableProps) {
  if (data.runs.length === 0) {
    return (
      <EmptyState>
        {filtered
          ? 'Tidak ada run yang cocok dengan filter ini.'
          : 'Belum ada run pipeline yang tercatat (API membaca run bulan ini dan bulan lalu).'}
      </EmptyState>
    );
  }
  const num = 'num';
  return (
    <>
      <div className="table-scroll">
        <table className="t" aria-labelledby="runs-heading">
          <thead>
            <tr>
              <th scope="col">Mulai (WIB)</th>
              <th scope="col">Selesai (WIB)</th>
              <th scope="col">Mode</th>
              <th scope="col">Sumber</th>
              <th scope="col">Rentang</th>
              <th scope="col">Status</th>
              <th scope="col" className={num}>
                Dibaca
              </th>
              <th scope="col" className={num}>
                Dimuat
              </th>
              <th scope="col" className={num}>
                Ditolak
              </th>
              <th scope="col" className={num}>
                Duplikat
              </th>
              <th scope="col" className={num}>
                Di luar provinsi
              </th>
            </tr>
          </thead>
          <tbody>
            {data.runs.map((run) => {
              const active = run.run_id === selected?.run_id;
              return (
                <tr
                  key={run.run_id}
                  className={active ? 'on' : undefined}
                  onClick={() => onSelect(run.run_id)}
                >
                  <td>
                    <button
                      type="button"
                      className="row-link"
                      aria-pressed={active}
                      onClick={(event) => {
                        event.stopPropagation();
                        onSelect(run.run_id);
                      }}
                    >
                      {formatShortWib(run.started_at_utc)}
                    </button>
                  </td>
                  <td>{formatShortWib(run.finished_at_utc)}</td>
                  <td>{MODE_LABELS[run.mode]}</td>
                  <td>{SOURCE_SHORT[run.source_id]}</td>
                  <td>{formatNumber(run.window_days)} hari</td>
                  <td>
                    <RunPill status={run.status} />
                  </td>
                  <td className={num}>{formatNumber(run.rows_read)}</td>
                  <td className={num}>{formatNumber(run.events_loaded)}</td>
                  <td className={num}>{formatNumber(run.rejected_count)}</td>
                  <td className={num}>{formatNumber(run.duplicate_rows)}</td>
                  <td className={num}>{formatNumber(run.outside_count)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mu runs-hint">
        Menampilkan {formatNumber(data.runs.length)} run terbaru. Pilih baris untuk melihat rincian.
      </p>
      {data.truncated && (
        <p role="status" className="mu runs-hint">
          Ada run lebih lama yang tidak ditampilkan.
        </p>
      )}
    </>
  );
}

/** ST-1…ST-5: kesegaran per sumber, kondisi poll, dan run terbaru (FR-13, FR-14, FR-20). */
export default function StatusPage() {
  const [mode, setMode] = useState<ModeFilter>('all');
  const [status, setStatus] = useState<StatusFilter>('all');
  const [selectedId, setSelectedId] = useState<string | null>(null);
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
  const data = result.status === 'success' ? result.data : null;
  const selected =
    data?.runs.find((run) => run.run_id === selectedId) ??
    data?.runs.find((run) => run.status === 'FAILED') ??
    data?.runs[0];

  return (
    <section className="page" aria-labelledby="page-status">
      <h2 id="page-status">Status pipeline</h2>
      <p className="page__lead">
        Kondisi pengambilan data NASA FIRMS dan run ingest terbaru, untuk operator.
      </p>
      <section
        className="status-stack"
        aria-label="Status sumber dan run"
        aria-busy={result.status === 'loading'}
      >
        {data !== null && data.sources.length > 0 && <SourceCards data={data} />}
        <p className="mu status-latency">
          {LATENCY_NOTE} Status dihitung oleh API dari umur data terbaru.
        </p>
        {data !== null && data.sources.length > 0 && <PollCard data={data} />}
        <section className="gc" aria-label="Run terbaru">
          <div className="hd">
            <h3 id="runs-heading">Run terbaru</h3>
            <div className="hd__filters">
              <div className="grp">
                <select
                  aria-label="Mode"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as ModeFilter)}
                >
                  <option value="all">Mode: semua</option>
                  <option value="incremental">{MODE_LABELS.incremental}</option>
                  <option value="backfill">{MODE_LABELS.backfill}</option>
                </select>
              </div>
              <div className="grp">
                <select
                  aria-label="Status"
                  value={status}
                  onChange={(e) => setStatus(e.target.value as StatusFilter)}
                >
                  <option value="all">Status: semua</option>
                  {RUN_STATUSES.map((s) => (
                    <option key={s} value={s}>
                      {RUN_STATUS_LABELS[s]}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
          {result.status === 'loading' && <LoadingState />}
          {result.status === 'error' && <ErrorState error={result.error} retry={retry} />}
          {data !== null && (
            <RunsTable
              data={data}
              filtered={filtered}
              selected={selected}
              onSelect={setSelectedId}
            />
          )}
        </section>
        {selected !== undefined && <RunDetail run={selected} />}
      </section>
    </section>
  );
}
