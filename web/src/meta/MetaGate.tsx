import type { ReactNode } from 'react';
import { ApiError } from '../api/client';
import { useMetaStatus } from './meta-context';

/**
 * Merender anak hanya bila `getMeta` siap. Selama memuat atau galat, pengguna melihat pesan (bukan
 * layar kosong, AC-G8), sementara bagian di luar gerbang ini tetap tampil.
 */
export default function MetaGate({ children }: { children: ReactNode }) {
  const { state, retry } = useMetaStatus();
  if (state.status === 'loading') {
    return (
      <p role="status" className="state state--loading">
        Memuat pengaturan data…
      </p>
    );
  }
  if (state.status === 'error') {
    const requestId = state.error instanceof ApiError ? state.error.requestId : null;
    return (
      <div role="alert" className="state state--error">
        <p>{state.error.message}</p>
        {requestId && <p>ID permintaan: {requestId}</p>}
        <button type="button" onClick={retry}>
          Coba lagi
        </button>
      </div>
    );
  }
  return <>{children}</>;
}
