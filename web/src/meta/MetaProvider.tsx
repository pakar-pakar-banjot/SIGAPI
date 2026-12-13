import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react';
import { getMeta } from '../api/client';
import { MetaContext, MetaStatusContext, type MetaState } from './meta-context';

/**
 * Memuat `getMeta` sekali. Isinya (rentang data, provinsi, satelit, default, batas) menentukan
 * nilai bawaan filter dan tidak ditulis ulang di kode UI (spec §2). Provider ini selalu merender
 * anaknya: bagian yang butuh `Meta` dibungkus `MetaGate`, sedangkan disclaimer, atribusi, kesegaran
 * dan halaman Status tetap tampil saat `/meta` gagal (SH-3 sampai SH-5, AC-14.2).
 */
export default function MetaProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<MetaState>({ status: 'loading' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getMeta({ signal: controller.signal })
      .then((meta) => setState({ status: 'ready', meta }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setState({
          status: 'error',
          error: error instanceof Error ? error : new Error('Galat tidak dikenal'),
        });
      });
    return () => controller.abort();
  }, [attempt]);

  const retry = useCallback(() => {
    setState({ status: 'loading' });
    setAttempt((n) => n + 1);
  }, []);

  const status = useMemo(() => ({ state, retry }), [state, retry]);

  return (
    <MetaStatusContext.Provider value={status}>
      <MetaContext.Provider value={state.status === 'ready' ? state.meta : null}>
        {children}
      </MetaContext.Provider>
    </MetaStatusContext.Provider>
  );
}
