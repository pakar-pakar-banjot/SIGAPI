import type { ReactNode } from 'react';
import type { QueryResult } from '../api/useApiQuery';
import { ErrorState, LoadingState } from './StateMessage';

interface Props<T> {
  /** Judul panel; dipakai juga sebagai nama kawasan (aria-label). */
  title: string;
  /** Teks kecil di kanan judul (mis. "Top 7 · klik untuk memilih"). */
  aside?: ReactNode;
  result: QueryResult<T>;
  retry: () => void;
  children: (data: T) => ReactNode;
}

/** Tiga state dasar panel (FR-G8): memuat, galat (pesan API + ID permintaan + Coba lagi), dan berisi. */
export default function QueryState<T>({ title, aside, result, retry, children }: Props<T>) {
  if (result.status === 'loading') {
    return (
      <section className="panel" aria-label={title} aria-busy="true">
        <div className="hd">
          <h3>{title}</h3>
          {aside}
        </div>
        <LoadingState />
      </section>
    );
  }
  if (result.status === 'error') {
    return (
      <section className="panel" aria-label={title}>
        <div className="hd">
          <h3>{title}</h3>
          {aside}
        </div>
        <ErrorState error={result.error} retry={retry} />
      </section>
    );
  }
  return (
    <section className="panel" aria-label={title}>
      <div className="hd">
        <h3>{title}</h3>
        {aside}
      </div>
      {children(result.data)}
    </section>
  );
}
