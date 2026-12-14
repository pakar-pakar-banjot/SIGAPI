import { useState } from 'react';
import type { ConfidenceRaw, SatelliteCode } from '../api/types';
import { useMeta } from '../meta/meta-context';
import { useFilters } from './filter-context';
import { isRealDate, nonVegAvailable } from './filters';

const CONFIDENCE_LABELS: Record<ConfidenceRaw, string> = { l: 'low', n: 'nominal', h: 'high' };
const CONFIDENCES: ConfidenceRaw[] = ['l', 'n', 'h'];

/** SH-2: bar filter global. Rentang tanggal diterapkan setelah kedua tanggal valid (spec §4 butir 1). */
export default function FilterBar({ singleSatellite = false }: { singleSatellite?: boolean }) {
  const meta = useMeta();
  const { filters, update, reset } = useFilters();
  const { min_date, max_date } = meta.data_range;

  const bothSatellites = filters.satellite.length > 1;
  const satelliteValue = bothSatellites ? 'both' : (filters.satellite[0] ?? '');
  const nonVegOk = nonVegAvailable(filters, meta);

  const toggleConfidence = (code: ConfidenceRaw) => {
    const next = filters.confidence.includes(code)
      ? filters.confidence.filter((c) => c !== code)
      : CONFIDENCES.filter((c) => c === code || filters.confidence.includes(c));
    if (next.length > 0) update({ confidence: next }); // minimal satu kelas tercentang
  };

  const chooseSatellite = (value: string) => {
    const all = meta.satellites.map((s) => s.satellite);
    update({ satellite: value === 'both' ? all : [value as SatelliteCode] });
  };

  return (
    <form className="filter-bar" aria-label="Filter" onSubmit={(event) => event.preventDefault()}>
      {/* key: kolom tanggal dibuat ulang saat filter berubah dari luar (mis. Atur ulang) */}
      <DateRange
        key={`${filters.date_from}|${filters.date_to}`}
        from={filters.date_from}
        to={filters.date_to}
        min={min_date}
        max={max_date}
        onApply={(date_from, date_to) => update({ date_from, date_to })}
      />

      <label>
        Provinsi
        <select
          value={filters.province_code ?? ''}
          onChange={(event) => update({ province_code: event.target.value || null })}
        >
          <option value="">Nasional</option>
          {meta.provinces.map((province) => (
            <option key={province.code} value={province.code}>
              {province.name}
            </option>
          ))}
        </select>
      </label>

      <fieldset>
        <legend>Confidence</legend>
        {CONFIDENCES.map((code) => (
          <label key={code}>
            <input
              type="checkbox"
              checked={filters.confidence.includes(code)}
              onChange={() => toggleConfidence(code)}
            />
            {CONFIDENCE_LABELS[code]}
          </label>
        ))}
        <details className="filter-bar__help">
          <summary>Bantuan confidence</summary>
          <p>
            low / nominal / high adalah kelas keyakinan deteksi hotspot dari NASA FIRMS. Kelas low
            tidak muncul pada malam hari di Indonesia.
          </p>
        </details>
      </fieldset>

      <fieldset>
        <legend>Satelit</legend>
        {meta.satellites.map((sat) => (
          <label key={sat.satellite}>
            <input
              type="radio"
              name="satellite"
              value={sat.satellite}
              checked={satelliteValue === sat.satellite}
              onChange={() => chooseSatellite(sat.satellite)}
            />
            {sat.name}
          </label>
        ))}
        {!singleSatellite && (
          <label>
            <input
              type="radio"
              name="satellite"
              value="both"
              checked={satelliteValue === 'both'}
              onChange={() => chooseSatellite('both')}
            />
            Keduanya
          </label>
        )}
        <details className="filter-bar__help">
          <summary>Bantuan satelit</summary>
          <p>
            Jumlah deteksi hotspot bergantung pada jumlah lintasan satelit. NOAA-21 baru tersedia
            sejak 2023-03-01.
          </p>
        </details>
      </fieldset>

      <label>
        <input
          type="checkbox"
          checked={filters.exclude_non_veg && nonVegOk}
          disabled={!nonVegOk}
          onChange={(event) => update({ exclude_non_veg: event.target.checked })}
        />
        Hanya tipe vegetasi
        {!nonVegOk && <span className="filter-bar__hint"> (tidak berlaku untuk data NRT)</span>}
      </label>

      <button type="button" onClick={reset}>
        Atur ulang
      </button>
    </form>
  );
}

interface DateRangeProps {
  from: string;
  to: string;
  min: string;
  max: string;
  onApply: (from: string, to: string) => void;
}

function DateRange({ from, to, min, max, onApply }: DateRangeProps) {
  const [draft, setDraft] = useState({ from, to });

  const valid = (value: string) => isRealDate(value) && value >= min && value <= max;
  const change = (next: { from: string; to: string }) => {
    setDraft(next);
    if (valid(next.from) && valid(next.to) && next.from <= next.to) {
      onApply(next.from, next.to);
    }
  };
  const bad = !(valid(draft.from) && valid(draft.to) && draft.from <= draft.to);

  return (
    <>
      <label>
        Dari
        <input
          type="date"
          value={draft.from}
          min={min}
          max={max}
          onChange={(event) => change({ ...draft, from: event.target.value })}
        />
      </label>
      <label>
        Sampai
        <input
          type="date"
          value={draft.to}
          min={min}
          max={max}
          onChange={(event) => change({ ...draft, to: event.target.value })}
        />
      </label>
      {bad && (
        <span role="alert" className="filter-bar__hint">
          Rentang tanggal harus ada di {min} sampai {max}, dan awal tidak melebihi akhir.
        </span>
      )}
    </>
  );
}
