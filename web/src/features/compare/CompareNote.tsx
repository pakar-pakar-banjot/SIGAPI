import { useFilters } from '../../filters/filter-context';
import { useMeta } from '../../meta/meta-context';

/** Catatan di bawah bar filter Perbandingan: satelit dipilih tunggal (tidak ada perbandingan antar sensor). */
export default function CompareNote() {
  const meta = useMeta();
  const { filters } = useFilters();
  const chosen = meta.satellites.find((s) => s.satellite === filters.satellite[0]);
  const other = meta.satellites.find((s) => s.satellite !== filters.satellite[0]);
  const pair = chosen && other ? `${chosen.name} dengan ${other.name}` : 'antar satelit';
  return (
    <p className="compare__lead">
      Satelit dipilih tunggal. Perbandingan {pair} tidak tersedia karena jumlah deteksi tidak boleh
      dibandingkan antar sensor.
    </p>
  );
}
