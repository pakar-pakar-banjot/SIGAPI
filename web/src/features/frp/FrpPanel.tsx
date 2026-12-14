import { useCallback } from 'react';
import { getFrpDistribution } from '../../api/client';
import type { FrpBin, FrpDistribution } from '../../api/types';
import { useApiQuery } from '../../api/useApiQuery';
import QueryState from '../../components/QueryState';
import { EmptyState } from '../../components/StateMessage';
import { useFilters } from '../../filters/filter-context';
import { formatNumber } from '../summary/format';

/** Rentang satu bin, batas bawah inklusif dan batas atas eksklusif (skema `FrpBin`). */
function binLabel({ lower_mw, upper_mw }: FrpBin): string {
  return upper_mw === null
    ? `≥ ${formatNumber(lower_mw)}`
    : `${formatNumber(lower_mw)} – < ${formatNumber(upper_mw)}`;
}

/** Tabel berbatang: angka selalu tertulis, batang hanya penegas (tidak bergantung pada gambar). */
function FrpHistogram({ data }: { data: FrpDistribution }) {
  if (data.total_detections === 0) {
    return <EmptyState>Tidak ada deteksi hotspot untuk filter ini.</EmptyState>;
  }
  const max = Math.max(...data.bins.map((bin) => bin.count));
  return (
    <>
      <table className="frp">
        <caption>
          Jumlah deteksi hotspot per kelas FRP (total {formatNumber(data.total_detections)})
        </caption>
        <thead>
          <tr>
            <th scope="col">FRP ({data.unit})</th>
            <th scope="col">Jumlah deteksi hotspot</th>
            <th scope="col" aria-hidden="true" />
          </tr>
        </thead>
        <tbody>
          {data.bins.map((bin) => (
            <tr key={bin.bin}>
              <th scope="row">{binLabel(bin)}</th>
              <td>{formatNumber(bin.count)}</td>
              <td className="frp__bar-cell" aria-hidden="true">
                <span
                  className="frp__bar"
                  style={{ width: `${max > 0 ? (bin.count / max) * 100 : 0}%` }}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="frp__note">
        FRP (Fire Radiative Power) adalah daya radiasi yang terukur satelit per deteksi hotspot,
        bukan ukuran luas area yang terdampak.
      </p>
    </>
  );
}

/** DB-8: histogram FRP untuk filter global (FR-11, AC-11.1, AC-11.2). */
export default function FrpPanel() {
  const { apiFilters } = useFilters();
  const fetchFrp = useCallback(
    (signal: AbortSignal) => getFrpDistribution(apiFilters, { signal }),
    [apiFilters],
  );
  const { result, retry } = useApiQuery(fetchFrp);
  return (
    <QueryState title="Distribusi FRP" result={result} retry={retry}>
      {(data) => <FrpHistogram data={data} />}
    </QueryState>
  );
}
