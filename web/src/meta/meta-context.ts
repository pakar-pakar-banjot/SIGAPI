import { createContext, useContext } from 'react';
import type { Meta } from '../api/types';

export type MetaState =
  { status: 'loading' } | { status: 'error'; error: Error } | { status: 'ready'; meta: Meta };

/** `Meta` bila sudah dimuat, selain itu `null`. */
export const MetaContext = createContext<Meta | null>(null);

/** Keadaan pemuatan `getMeta` (loading/galat/siap) dan cara mengulangnya. */
export const MetaStatusContext = createContext<{ state: MetaState; retry: () => void } | null>(
  null,
);

/** `getMeta` yang sudah dimuat; hanya dipakai di bawah `MetaGate` (yang menjamin sudah siap). */
export function useMeta(): Meta {
  const meta = useContext(MetaContext);
  if (meta === null) throw new Error('useMeta dipakai sebelum getMeta siap');
  return meta;
}

/** Untuk bagian yang tetap tampil saat `/meta` memuat atau gagal (footer, kesegaran, Status). */
export function useMetaStatus(): { state: MetaState; retry: () => void } {
  const status = useContext(MetaStatusContext);
  if (status === null) throw new Error('useMetaStatus dipakai di luar MetaProvider');
  return status;
}
