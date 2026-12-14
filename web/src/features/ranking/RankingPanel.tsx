import { useCallback, useMemo, useState } from 'react';
import { getProvince, getProvinceRanking } from '../../api/client';
import type { ProvinceDetail, Ranking } from '../../api/types';
import { useApiQuery } from '../../api/useApiQuery';
import QueryState from '../../components/QueryState';
import { EmptyState } from '../../components/StateMessage';
import { useFilters } from '../../filters/filter-context';
import { useMeta } from '../../meta/meta-context';
import { formatNumber } from '../summary/format';

interface TableProps {
  data: Ranking;
  selected: string | null;
  onSelect: (code: string) => void;
}

const SEGMENTS = 10;

function RankingTable({ data, selected, onSelect }: TableProps) {
  if (data.items.length === 0) {
    return <EmptyState>Tidak ada deteksi hotspot untuk filter ini.</EmptyState>;
  }
  const top = Math.max(...data.items.map((item) => item.count), 1);
  return (
    <ol className="ranking" aria-label="Peringkat provinsi menurut jumlah deteksi hotspot">
      {data.items.map((item) => {
        const isSelected = item.province_code === selected;
        const filled = Math.max(1, Math.round((item.count / top) * SEGMENTS));
        return (
          <li key={item.province_code}>
            <button
              type="button"
              className={isSelected ? 'rkb rkb--on' : 'rkb'}
              aria-current={isSelected ? 'true' : undefined}
              aria-label={`Peringkat ${item.rank} ${item.province_name} ${formatNumber(item.count)}`}
              onClick={() => onSelect(item.province_code)}
            >
              <em aria-hidden="true">{item.rank}</em>
              <span>{item.province_name}</span>
              <span className="sg" aria-hidden="true">
                {Array.from({ length: SEGMENTS }, (_, i) => (
                  <i key={i} className={i < filled ? 'f' : undefined} />
                ))}
              </span>
              <b>{formatNumber(item.count)}</b>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

/** Peringkat provinsi terpilih bila tidak terlihat di tabel (di luar Top-N) atau tidak masuk peringkat. */
function SelectedNote({ detail, listed }: { detail: ProvinceDetail; listed: boolean }) {
  if (detail.rank === null) {
    return (
      <p className="ranking__note">
        {detail.province.name}: tidak masuk peringkat (tidak ada deteksi hotspot).
      </p>
    );
  }
  if (listed) return null;
  return (
    <p className="ranking__note">
      {detail.province.name}: peringkat {detail.rank} ({formatNumber(detail.total_detections)}{' '}
      deteksi hotspot).
    </p>
  );
}

/**
 * DB-5: peringkat provinsi (Top-N, jumlah absolut) dan drill-down. Memilih baris mengisi `province_code`
 * di filter global (FR-12); semua panel ikut terfilter dan URL diperbarui. Peringkat selalu nasional,
 * jadi tidak dimuat ulang saat provinsi berganti.
 */
export default function RankingPanel() {
  const meta = useMeta();
  const { apiFilters, filters, update } = useFilters();
  const [showAll, setShowAll] = useState(false);
  const selected = filters.province_code;

  // Filter tanpa provinsi: peringkat tidak bergantung pada provinsi terpilih.
  const nationalKey = JSON.stringify({ ...apiFilters, province_code: null });
  const national = useMemo(() => JSON.parse(nationalKey) as typeof apiFilters, [nationalKey]);

  const fetchRanking = useCallback(
    (signal: AbortSignal) =>
      getProvinceRanking(national, showAll ? meta.limits.ranking_max : undefined, { signal }),
    [national, showAll, meta.limits.ranking_max],
  );
  const fetchDetail = useCallback(
    (signal: AbortSignal) =>
      selected === null ? Promise.resolve(null) : getProvince(selected, national, { signal }),
    [selected, national],
  );
  const ranking = useApiQuery(fetchRanking);
  const detail = useApiQuery(fetchDetail);

  return (
    <QueryState
      title="Peringkat provinsi"
      aside={
        ranking.result.status === 'success' && ranking.result.data.items.length > 0 ? (
          <span className="mu">
            Top {formatNumber(ranking.result.data.items.length)} · klik untuk memilih
          </span>
        ) : undefined
      }
      result={ranking.result}
      retry={ranking.retry}
    >
      {(data) => (
        <>
          <RankingTable
            data={data}
            selected={selected}
            onSelect={(code) => update({ province_code: code })}
          />
          {selected !== null && (
            <>
              {detail.result.status === 'success' && detail.result.data && (
                <SelectedNote
                  detail={detail.result.data}
                  listed={data.items.some((item) => item.province_code === selected)}
                />
              )}
              <button type="button" onClick={() => update({ province_code: null })}>
                Kembali ke nasional
              </button>
            </>
          )}
          {data.truncated && !showAll && (
            <button type="button" onClick={() => setShowAll(true)}>
              Tampilkan semua provinsi ({formatNumber(data.provinces_with_detections)} dengan
              deteksi hotspot)
            </button>
          )}
          {showAll && (
            <button type="button" onClick={() => setShowAll(false)}>
              Tampilkan peringkat teratas
            </button>
          )}
          <p className="ranking__note">
            Deteksi hotspot di luar provinsi tidak ikut dalam peringkat.
          </p>
        </>
      )}
    </QueryState>
  );
}
