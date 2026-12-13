import { useCallback, useMemo, type ReactNode } from 'react';
import { useSearchParams } from 'react-router-dom';
import { PERIOD_B_PARAMS } from '../features/compare/periods';
import { useMeta } from '../meta/meta-context';
import { FilterContext, type FilterState } from './filter-context';
import {
  defaultFilters,
  fromApplied,
  parseFilters,
  sameFilters,
  serializeFilters,
  toApiFilters,
  type Filters,
} from './filters';

interface Props {
  /** Halaman Perbandingan: satelit tunggal, tanpa "keduanya" (spec §4 butir 8). */
  singleSatellite?: boolean;
  children: ReactNode;
}

/** URL adalah sumber kebenaran filter: membuka tautan yang sama memberi tampilan yang sama (AC-G6.2). */
export default function FilterProvider({ singleSatellite = false, children }: Props) {
  const meta = useMeta();
  const [search, setSearch] = useSearchParams();

  const parsed = useMemo(() => {
    const result = parseFilters(search, meta);
    if (singleSatellite && result.filters.satellite.length > 1) {
      return {
        filters: { ...result.filters, satellite: result.filters.satellite.slice(0, 1) },
        notices: [
          ...result.notices,
          'Perbandingan memakai satu satelit; dipilih yang pertama pada tautan.',
        ],
      };
    }
    return result;
  }, [search, meta, singleSatellite]);

  const { filters } = parsed;

  const write = useCallback(
    (next: Filters, replace: boolean, keepPeriodB = true) => {
      const params = serializeFilters(next, meta);
      // Periode B halaman Perbandingan ikut bertahan saat filter global diubah, tidak saat diatur ulang.
      for (const key of PERIOD_B_PARAMS) {
        const value = keepPeriodB ? search.get(key) : null;
        if (value !== null) params.set(key, value);
      }
      setSearch(params, { replace });
    },
    [meta, search, setSearch],
  );

  const value = useMemo<FilterState>(
    () => ({
      filters,
      apiFilters: toApiFilters(filters, meta),
      notices: parsed.notices,
      update: (patch) => write({ ...filters, ...patch }, false),
      reset: () => write(defaultFilters(meta), false, false),
      adoptApplied: (applied) => {
        const next = fromApplied(applied);
        if (!sameFilters(next, filters)) write(next, true);
      },
    }),
    [filters, parsed.notices, meta, write],
  );

  return <FilterContext.Provider value={value}>{children}</FilterContext.Provider>;
}
