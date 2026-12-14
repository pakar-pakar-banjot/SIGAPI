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

function RankingTable({ data, selected, onSelect }: TableProps) {
  if (data.items.length === 0) {
    return <EmptyState>Tidak ada deteksi hotspot untuk filter ini.</EmptyState>;
  }
  return (
    <table className="ranking">
      <caption className="visually-hidden">
        Peringkat provinsi menurut jumlah deteksi hotspot
      </caption>
      <thead>
        <tr>
          <th scope="col">Peringkat</th>
          <th scope="col">Provinsi</th>
          <th scope="col">Jumlah deteksi hotspot</th>
        </tr>
      </thead>
      <tbody>
        {data.items.map((item) => {
          const isSelected = item.province_code === selected;
          return (
            <tr
              key={item.province_code}
              className={isSelected ? 'ranking__row ranking__row--selected' : 'ranking__row'}
              aria-current={isSelected ? 'true' : undefined}
            >
              <td>{item.rank}</td>
              <th scope="row">
                <button type="button" onClick={() => onSelect(item.province_code)}>
                  {item.province_name}
                </button>
              </th>
              <td>{formatNumber(item.count)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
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
    <QueryState title="Peringkat provinsi" result={ranking.result} retry={ranking.retry}>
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
