import { useCallback, useEffect, useState } from 'react';

export type QueryResult<T> =
  { status: 'loading' } | { status: 'success'; data: T } | { status: 'error'; error: Error };

interface Settled<T> {
  fetcher: unknown;
  attempt: number;
  outcome: { data: T } | { error: Error };
}

function load<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  controller: AbortController,
  settle: (outcome: { data: T } | { error: Error }) => void,
): void {
  fetcher(controller.signal).then(
    (data) => {
      if (!controller.signal.aborted) settle({ data });
    },
    (error: unknown) => {
      if (controller.signal.aborted) return;
      settle({ error: error instanceof Error ? error : new Error('Galat tidak dikenal') });
    },
  );
}

/**
 * Memuat data panel dari satu fungsi `fetcher`. Ganti `fetcher` (bungkus dengan `useCallback` dan
 * parameter sebagai dependensi) = permintaan baru: panel kembali ke `loading` dan permintaan lama
 * dibatalkan. `retry` mengulang permintaan yang sama. `refreshMs` (opsional) memuat ulang berkala
 * tanpa kembali ke `loading`; hasil terbaru (data atau galat) menggantikan yang lama.
 */
export function useApiQuery<T>(
  fetcher: (signal: AbortSignal) => Promise<T>,
  options: { refreshMs?: number } = {},
): {
  result: QueryResult<T>;
  retry: () => void;
} {
  const { refreshMs } = options;
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    load(fetcher, controller, (outcome) => setSettled({ fetcher, attempt, outcome }));
    return () => controller.abort();
  }, [fetcher, attempt]);

  useEffect(() => {
    if (!refreshMs) return;
    const controllers = new Set<AbortController>();
    const timer = setInterval(() => {
      const controller = new AbortController();
      controllers.add(controller);
      load(fetcher, controller, (outcome) => setSettled({ fetcher, attempt, outcome }));
    }, refreshMs);
    return () => {
      clearInterval(timer);
      controllers.forEach((controller) => controller.abort());
    };
  }, [fetcher, attempt, refreshMs]);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  const current =
    settled && settled.fetcher === fetcher && settled.attempt === attempt ? settled : null;
  let result: QueryResult<T> = { status: 'loading' };
  if (current) {
    result =
      'data' in current.outcome
        ? { status: 'success', data: current.outcome.data }
        : { status: 'error', error: current.outcome.error };
  }
  return { result, retry };
}
