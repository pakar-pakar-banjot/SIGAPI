import { useState } from 'react';
import FilterMenu from '../../filters/FilterMenu';
import { formatDateRange } from '../../filters/format-range';
import { useMeta } from '../../meta/meta-context';
import { isValidPeriod, type Period } from './periods';
import { usePeriodB } from './usePeriodB';

function PeriodBInputs({ value, onApply }: { value: Period | null; onApply: (p: Period) => void }) {
  const meta = useMeta();
  const { min_date, max_date } = meta.data_range;
  const [draft, setDraft] = useState<Period>(value ?? { date_from: '', date_to: '' });
  const valid = isValidPeriod(draft, meta);

  const change = (next: Period) => {
    setDraft(next);
    if (isValidPeriod(next, meta)) onApply(next);
  };

  return (
    <FilterMenu
      label="Periode B"
      value={formatDateRange(value?.date_from ?? '', value?.date_to ?? '')}
    >
      <fieldset className="fb-menu__group">
        <legend className="visually-hidden">Periode B</legend>
        <span className="fb__dates">
          <label>
            <span className="visually-hidden">B dari</span>
            <input
              type="date"
              value={draft.date_from}
              min={min_date}
              max={max_date}
              onChange={(event) => change({ ...draft, date_from: event.target.value })}
            />
          </label>
          <span aria-hidden="true">–</span>
          <label>
            <span className="visually-hidden">B sampai</span>
            <input
              type="date"
              value={draft.date_to}
              min={min_date}
              max={max_date}
              onChange={(event) => change({ ...draft, date_to: event.target.value })}
            />
          </label>
        </span>
        {!valid && (
          <span role="alert" className="filter-bar__hint">
            Periode B harus ada di {min_date} sampai {max_date}, dan awal tidak melebihi akhir.
          </span>
        )}
      </fieldset>
    </FilterMenu>
  );
}

/** CP-1: pemilih periode B, kolom di dalam bar filter Perbandingan (tampil sama dengan Periode A). */
export default function PeriodBField() {
  const { periodB, applyB } = usePeriodB();
  return <PeriodBInputs key={`|`} value={periodB} onApply={applyB} />;
}
