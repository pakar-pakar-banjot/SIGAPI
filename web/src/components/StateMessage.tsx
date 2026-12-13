import type { ReactNode } from 'react';
import { ApiError } from '../api/client';

/** Kode galat yang pesannya diberi saran "coba lagi beberapa saat" (wireframe 04 §1). */
const RETRY_HINT = new Set(['RATE_LIMITED', 'SERVICE_UNAVAILABLE', 'NETWORK_ERROR']);

/** Memuat (AC-G8.1). Diumumkan pembaca layar lewat `role="status"`. */
export function LoadingState({ children = 'Memuat data…' }: { children?: ReactNode }) {
  return (
    <p role="status" className="state state--loading">
      {children}
    </p>
  );
}

/** Kosong (AC-G8.2): sukses tetapi tanpa baris; berbeda dari galat dan dari "data tidak lengkap". */
export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="state state--empty">{children}</p>;
}

interface ErrorStateProps {
  error: Error;
  retry: () => void;
  /** Kalimat pembuka; default untuk panel data. */
  heading?: string;
}

/**
 * Galat (AC-G8.3): pesan dari API, saran coba lagi untuk galat sementara, ID permintaan (bila ada),
 * dan tombol "Coba lagi". `error.details` mentah tidak pernah ditampilkan. Satu komponen untuk semua
 * panel supaya perilakunya sama di mana pun.
 */
export function ErrorState({
  error,
  retry,
  heading = 'Data tidak dapat dimuat.',
}: ErrorStateProps) {
  const apiError = error instanceof ApiError ? error : null;
  return (
    <div role="alert" className="state state--error">
      <p>{heading}</p>
      <p>{error.message}</p>
      {apiError && RETRY_HINT.has(apiError.code) && <p>Coba lagi beberapa saat lagi.</p>}
      {apiError?.requestId && <p>ID permintaan: {apiError.requestId}</p>}
      <button type="button" onClick={retry}>
        Coba lagi
      </button>
    </div>
  );
}
