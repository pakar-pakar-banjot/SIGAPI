import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from '../../App';
import { examplesFor, getOperation } from '../../mocks/contract';
import { server } from '../../mocks/server';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const bodyOf = (operationId: string) =>
  examplesFor(getOperation(operationId), 200)[0].body as Record<string, unknown>;

/** Rekam query kedua endpoint; `patch` mengubah ringkasan per awal periode. */
function record(patch: (from: string) => Record<string, unknown> = () => ({})) {
  const calls: { path: string; query: URLSearchParams }[] = [];
  server.use(
    http.get('*/api/v1/summary', ({ request }) => {
      const query = new URL(request.url).searchParams;
      calls.push({ path: 'summary', query });
      return HttpResponse.json({ ...bodyOf('getSummary'), ...patch(query.get('date_from')!) });
    }),
    http.get('*/api/v1/timeline', ({ request }) => {
      calls.push({ path: 'timeline', query: new URL(request.url).searchParams });
      return HttpResponse.json(bodyOf('getTimeline'));
    }),
  );
  return calls;
}

function renderCompare(entry = '/bandingkan') {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  );
}

const panels = async () => {
  const a = await screen.findByRole('region', { name: 'Periode A' });
  const b = await screen.findByRole('region', { name: 'Periode B' });
  await within(a).findByRole('img');
  await within(b).findByRole('img');
  return [a, b];
};

const periodsAsked = (calls: ReturnType<typeof record>) =>
  [...new Set(calls.map((c) => `${c.query.get('date_from')}..${c.query.get('date_to')}`))].sort();

describe('CP-1…CP-4: perbandingan periode (FR-07)', () => {
  it('default: periode B = periode sebelumnya sepanjang sama, filter lain identik (AC-07.1)', async () => {
    const calls = record();
    renderCompare();
    const [a, b] = await panels();

    expect(periodsAsked(calls)).toEqual(['2026-07-22..2026-08-20', '2026-08-21..2026-09-19']);
    for (const key of ['satellite', 'confidence']) {
      expect(new Set(calls.map((c) => c.query.get(key))).size).toBe(1);
    }
    const granularities = calls.filter((c) => c.path === 'timeline');
    expect(new Set(granularities.map((c) => c.query.get('granularity')))).toEqual(
      new Set(['daily']),
    );
    for (const panel of [a, b]) {
      expect(panel).toHaveTextContent('Satelit NOAA-20');
      expect(panel).toHaveTextContent('Versi batas wilayah sama untuk A dan B');
    }
    const note = screen.getByRole('region', { name: 'Catatan metodologi' });
    expect(note).toHaveTextContent('satelit dan versi batas wilayah yang sama');
    expect(note).toHaveTextContent('Versi batas wilayah: BIG-2026-06');
  });

  it('tidak ada opsi lintas sensor dan tidak ada "Keduanya" (AC-07.2)', async () => {
    renderCompare('/bandingkan?satellite=N20,N21');
    const form = await screen.findByRole('form', { name: 'Filter' });
    expect(within(form).queryByLabelText('Keduanya')).not.toBeInTheDocument();
    expect(screen.getByText(/NOAA-20 dengan NOAA-21 tidak tersedia/)).toBeInTheDocument();
  });

  it('periode B bisa dipilih, tersimpan, dan bertahan saat filter global diubah', async () => {
    const calls = record();
    renderCompare('/bandingkan?b_from=2025-08-01&b_to=2025-08-31');
    await panels();
    expect(periodsAsked(calls)).toContain('2025-08-01..2025-08-31');

    calls.length = 0;
    const form = screen.getByRole('form', { name: 'Filter' });
    fireEvent.click(within(form).getByLabelText('NOAA-21'));
    await waitFor(() => expect(periodsAsked(calls)).toContain('2025-08-01..2025-08-31'));
    await waitFor(() => expect(calls.at(-1)?.query.get('satellite')).toBe('N21'));
  });

  it('mengetik periode B memuat ulang dengan rentang itu; rentang terbalik ditolak', async () => {
    const calls = record();
    renderCompare();
    await panels();
    const picker = () => screen.getByRole('group', { name: 'Periode B' });

    fireEvent.change(within(picker()).getByLabelText('B dari'), {
      target: { value: '2025-08-01' },
    });
    await waitFor(() => expect(periodsAsked(calls)).toContain('2025-08-01..2026-08-20'));

    calls.length = 0;
    fireEvent.change(within(picker()).getByLabelText('B sampai'), {
      target: { value: '2025-07-01' },
    });
    expect(within(picker()).getByRole('alert')).toHaveTextContent('Periode B harus ada di');
    expect(calls).toHaveLength(0);
  });

  it('beda produk SP dan NRT antar periode diberi peringatan; tanpa titik tidak memicu', async () => {
    const timeline = bodyOf('getTimeline') as { points: Record<string, unknown>[] };
    const withLevel = (level: string) => ({
      ...timeline,
      points: timeline.points.map((point) => ({ ...point, processing_level: level })),
    });
    let previous: unknown = withLevel('SP');
    server.use(
      http.get('*/api/v1/timeline', ({ request }) =>
        HttpResponse.json(
          new URL(request.url).searchParams.get('date_from') === '2026-07-22'
            ? (previous as object)
            : withLevel('NRT'),
        ),
      ),
    );
    renderCompare();
    await panels();
    expect(await screen.findByText(/Kedua periode memakai produk berbeda/)).toHaveTextContent(
      'A: sementara (NRT), B: arsip (SP)',
    );

    cleanup();
    previous = { ...timeline, points: [] };
    renderCompare();
    const [, b] = await panels();
    expect(b).toHaveTextContent('Produk tidak tersedia');
    expect(screen.queryByText(/Kedua periode memakai produk berbeda/)).not.toBeInTheDocument();
  });

  it('filter tipe vegetasi tidak dikirim bila salah satu periode memuat NRT', async () => {
    const calls = record();
    // Periode A arsip penuh (SP); periode B memuat NRT.
    renderCompare(
      '/bandingkan?date_from=2025-08-01&date_to=2025-08-07&b_from=2026-08-01&b_to=2026-08-07&exclude_non_veg=true',
    );
    await panels();
    expect(screen.getByText(/Filter tipe vegetasi tidak dipakai/)).toBeInTheDocument();
    expect(calls.map((c) => c.query.get('exclude_non_veg')).filter((v) => v === 'true')).toEqual(
      [],
    );
  });

  it('periode B tidak valid di tautan diberi tahu; "Atur ulang" menghapus periode B', async () => {
    const calls = record();
    renderCompare('/bandingkan?b_from=2025-13-01&b_to=2025-08-31');
    await panels();
    expect(screen.getByText(/Nilai Periode B pada tautan tidak valid/)).toBeInTheDocument();

    cleanup();
    renderCompare('/bandingkan?b_from=2025-08-01&b_to=2025-08-31');
    await panels();
    calls.length = 0;
    fireEvent.click(screen.getByRole('button', { name: 'Atur ulang' }));
    await waitFor(() => expect(periodsAsked(calls)).toContain('2026-07-22..2026-08-20'));
  });

  it('periode lebih dari 90 hari memakai granularitas bulanan di kedua sisi', async () => {
    const calls = record();
    renderCompare('/bandingkan?date_from=2026-01-01&date_to=2026-06-30');
    await panels();
    const timelines = calls.filter((c) => c.path === 'timeline');
    expect(new Set(timelines.map((c) => c.query.get('granularity')))).toEqual(new Set(['monthly']));
  });

  it('periode dengan data tidak lengkap diberi peringatan (AC-07.3)', async () => {
    record((from) =>
      from === '2026-07-22'
        ? { incomplete_dates: ['2026-08-01', '2026-08-02'] }
        : { incomplete_dates: [] },
    );
    renderCompare();
    await panels();
    expect(
      await screen.findByText(/Periode B memuat 2 hari data tidak\s+lengkap/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Periode A memuat/)).not.toBeInTheDocument();
  });

  it('tanpa data sebelum periode A, pengguna diminta memilih periode B', async () => {
    renderCompare('/bandingkan?date_from=2023-01-01&date_to=2023-01-31');
    expect(await screen.findByText(/Tidak ada data sebelum Periode A/)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Periode A' })).not.toBeInTheDocument();
  });
});
