import type { ReactNode } from 'react';
import { ErrorState, LoadingState } from '../components/StateMessage';
import { useMetaStatus } from './meta-context';

/**
 * Merender anak hanya bila `getMeta` siap. Selama memuat atau galat, pengguna melihat pesan (bukan
 * layar kosong, AC-G8), sementara bagian di luar gerbang ini tetap tampil.
 */
export default function MetaGate({ children }: { children: ReactNode }) {
  const { state, retry } = useMetaStatus();
  if (state.status === 'loading') return <LoadingState>Memuat pengaturan data…</LoadingState>;
  if (state.status === 'error') {
    return (
      <ErrorState error={state.error} retry={retry} heading="Pengaturan data tidak dapat dimuat." />
    );
  }
  return <>{children}</>;
}
