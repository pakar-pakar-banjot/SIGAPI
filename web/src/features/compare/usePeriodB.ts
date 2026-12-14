import { useMemo } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useFilters } from '../../filters/filter-context';
import { useMeta } from '../../meta/meta-context';
import { isValidPeriod, previousPeriod, type Period } from './periods';

/** Periode B dari URL (`b_from`/`b_to`) atau bawaan (O-UI-7a); dipakai bar filter dan isi halaman. */
export function usePeriodB() {
  const meta = useMeta();
  const { filters } = useFilters();
  const [search, setSearch] = useSearchParams();
  const rawFrom = search.get('b_from');
  const rawTo = search.get('b_to');
  const { date_from, date_to } = filters;

  const periodB = useMemo(() => {
    const fromUrl = { date_from: rawFrom ?? '', date_to: rawTo ?? '' };
    if (isValidPeriod(fromUrl, meta)) return fromUrl;
    return previousPeriod({ date_from, date_to }, meta);
  }, [rawFrom, rawTo, date_from, date_to, meta]);

  const applyB = (next: Period) => {
    const params = new URLSearchParams(search);
    params.set('b_from', next.date_from);
    params.set('b_to', next.date_to);
    setSearch(params);
  };

  const badLink =
    (rawFrom !== null || rawTo !== null) &&
    !isValidPeriod({ date_from: rawFrom ?? '', date_to: rawTo ?? '' }, meta);

  return { periodB, applyB, badLink };
}
