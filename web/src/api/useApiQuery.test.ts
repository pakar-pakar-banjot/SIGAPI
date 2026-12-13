import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useApiQuery } from './useApiQuery';

afterEach(() => {
  vi.useRealTimers();
});

const settle = async (ms: number) => {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
};

describe('useApiQuery: penyegaran berkala (refreshMs)', () => {
  it('memuat ulang tanpa kembali ke loading, dan memakai data terbaru', async () => {
    vi.useFakeTimers();
    let n = 0;
    const fetcher = vi.fn(() => Promise.resolve(++n));
    const seen: string[] = [];
    const { result } = renderHook(() => {
      const query = useApiQuery(fetcher, { refreshMs: 1000 });
      seen.push(query.result.status);
      return query;
    });

    await settle(0);
    expect(result.current.result).toEqual({ status: 'success', data: 1 });

    await settle(1000);
    expect(result.current.result).toEqual({ status: 'success', data: 2 });
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(seen.slice(seen.indexOf('success'))).not.toContain('loading');
  });

  it('galat saat penyegaran menggantikan data lama (tidak menampilkan data basi)', async () => {
    vi.useFakeTimers();
    const fetcher = vi
      .fn<(signal: AbortSignal) => Promise<number>>()
      .mockResolvedValueOnce(1)
      .mockRejectedValueOnce(new Error('putus'));
    const { result } = renderHook(() => useApiQuery(fetcher, { refreshMs: 1000 }));

    await settle(0);
    expect(result.current.result.status).toBe('success');
    await settle(1000);
    expect(result.current.result).toMatchObject({ status: 'error' });
  });

  it('tanpa refreshMs tidak ada pemuatan ulang', async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn(() => Promise.resolve(1));
    renderHook(() => useApiQuery(fetcher));

    await settle(60_000);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('berhenti memuat ulang setelah komponen dilepas', async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn(() => Promise.resolve(1));
    const { unmount } = renderHook(() => useApiQuery(fetcher, { refreshMs: 1000 }));

    await settle(0);
    unmount();
    await settle(5000);
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
