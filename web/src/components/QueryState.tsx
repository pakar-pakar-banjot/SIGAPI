import type { ReactNode } from 'react';
import type { QueryResult } from '../api/useApiQuery';
import { ErrorState, LoadingState } from './StateMessage';

interface Props<T> {
  /** Judul panel; dipakai juga sebagai nama kawasan (aria-label). */
  title: string;
  result: QueryResult<T>;
  retry: () => void;
  children: (data: T) => ReactNode;
}

/** Tiga state dasar panel (FR-G8): memuat, galat (pesan API + ID permintaan + Coba lagi), dan berisi. */
export default function QueryState<T>({ title, result, retry, children }: Props<T>) {
  if (result.status === 'loading') {
    return (
      <section className="panel" aria-label={title} aria-busy="true">
        <h3>{title}</h3>
        <LoadingState />
      </section>
    );
  }
  if (result.status === 'error') {
    return (
      <section className="panel" aria-label={title}>
        <h3>{title}</h3>
        <ErrorState error={result.error} retry={retry} />
      </section>
    );
  }
  return (
    <section className="panel" aria-label={title}>
      <h3>{title}</h3>
      {children(result.data)}
    </section>
  );
}
