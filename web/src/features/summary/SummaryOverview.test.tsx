import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from '../../App';
import type { Summary, Timeline } from '../../api/types';
import { examplesFor, getOperation } from '../../mocks/contract';
import { server } from '../../mocks/server';
import { DISCLAIMER } from '../status/texts';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const example = <T,>(operationId: string, name?: string): T => {
  const all = examplesFor(getOperation(operationId), 200);
  return (name ? all.find((e) => e.name === name) : all[0])!.body as T;
};
const summary = example<Summary>('getSummary');
const timeline = example<Timeline>('getTimeline');

function renderDashboard(entry = '/') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  );
}

/** Kawasan panel yang sudah selesai memuat (bukan state memuat). */
async function panel(name: string): Promise<HTMLElement> {
  const region = await screen.findByRole('region', { name });
  await waitFor(() => expect(region).not.toHaveAttribute('aria-busy', 'true'));
  return region;
}

describe('SummaryOverview (DB-1…DB-4)', () => {
  it('menampilkan KPI dari ringkasan (DB-1, DB-2, DB-3)', async () => {
    renderDashboard();
    const kpi = await panel('Ringkasan');
    expect(within(kpi).getByText('Total deteksi hotspot')).toBeInTheDocument();
    expect(within(kpi).getByText(String(summary.total_detections))).toBeInTheDocument();
    expect(within(kpi).getByText(`${summary.active_provinces} dari 38`)).toBeInTheDocument();
    expect(within(kpi).getByText(String(summary.outside_count))).toBeInTheDocument();
    expect(within(kpi).getByText(/tidak ikut total provinsi maupun peringkat/)).toBeInTheDocument();
  });

  it('menggambar satu titik linimasa per periode dari API', async () => {
    renderDashboard();
    const chart = await panel('Linimasa deteksi hotspot');
    expect(within(chart).getAllByTestId('timeline-point')).toHaveLength(timeline.points.length);
  });

  it('menampilkan notice API sekali walau ada di ringkasan dan linimasa (SH-6)', async () => {
    renderDashboard();
    await panel('Ringkasan');
    await panel('Linimasa deteksi hotspot');
    const list = screen.getByRole('list', { name: 'Pemberitahuan data' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(1);
    expect(within(list).getByText(/masih memakai data NRT/)).toBeInTheDocument();
  });

  it('satu provinsi: tanpa kartu provinsi aktif, DB-3 "tidak berlaku"', async () => {
    server.use(
      http.get('*/api/v1/summary', () =>
        HttpResponse.json(example<Summary>('getSummary', 'province')),
      ),
    );
    renderDashboard('/?province_code=93');
    const kpi = await panel('Ringkasan');
    expect(within(kpi).queryByText('Provinsi dengan deteksi hotspot')).not.toBeInTheDocument();
    expect(within(kpi).getByText('Tidak berlaku untuk satu provinsi.')).toBeInTheDocument();
  });

  it('tanggal tidak lengkap dan sebagian dicatat, tidak dihitung 0', async () => {
    server.use(
      http.get('*/api/v1/summary', () =>
        HttpResponse.json({
          ...summary,
          incomplete_dates: ['2026-08-03', '2026-08-04'],
          partial_dates: ['2026-08-07'],
        }),
      ),
    );
    renderDashboard();
    const kpi = await panel('Ringkasan');
    expect(
      within(kpi).getByText(/Data tidak lengkap pada 3 Agu\.? 2026, 4 Agu\.? 2026/),
    ).toBeInTheDocument();
    expect(within(kpi).getByText(/Masih sebagian: 7 Agu\.? 2026/)).toBeInTheDocument();
  });

  it('linimasa tanpa deteksi menampilkan state kosong, berbeda dari galat', async () => {
    server.use(
      http.get('*/api/v1/timeline', () =>
        HttpResponse.json({
          ...timeline,
          points: timeline.points.map((p) => ({ ...p, count: 0, status: 'COMPLETE' })),
        }),
      ),
    );
    renderDashboard();
    const chart = await panel('Linimasa deteksi hotspot');
    expect(
      within(chart).getByText('Tidak ada deteksi hotspot untuk filter ini.'),
    ).toBeInTheDocument();
    expect(within(chart).queryByRole('alert')).not.toBeInTheDocument();
  });

  it('semua hari tidak lengkap bukan state kosong', async () => {
    server.use(
      http.get('*/api/v1/timeline', () =>
        HttpResponse.json({
          ...timeline,
          points: timeline.points.map((p) => ({ ...p, count: null, status: 'INCOMPLETE' })),
        }),
      ),
    );
    renderDashboard();
    const chart = await panel('Linimasa deteksi hotspot');
    expect(
      within(chart).queryByText('Tidak ada deteksi hotspot untuk filter ini.'),
    ).not.toBeInTheDocument();
    expect(within(chart).getAllByTestId('timeline-point')).toHaveLength(timeline.points.length);
  });

  it('galat API: pesan, ID permintaan, dan Coba lagi yang memuat ulang', async () => {
    server.use(
      http.get(
        '*/api/v1/summary',
        () =>
          HttpResponse.json(
            {
              error: {
                code: 'SERVICE_UNAVAILABLE',
                message: 'Data belum tersedia.',
                details: {},
                request_id: 'req-123',
              },
            },
            { status: 503 },
          ),
        { once: true },
      ),
    );
    renderDashboard();
    const kpi = await panel('Ringkasan');
    const alert = await within(kpi).findByRole('alert');
    expect(alert).toHaveTextContent('Data belum tersedia.');
    expect(alert).toHaveTextContent('Coba lagi beberapa saat lagi.');
    expect(alert).toHaveTextContent('req-123');
    fireEvent.click(within(kpi).getByRole('button', { name: 'Coba lagi' }));
    const retried = await panel('Ringkasan');
    expect(await within(retried).findByText('Total deteksi hotspot')).toBeInTheDocument();
  });

  it('galat satu panel tidak menjatuhkan panel lain', async () => {
    server.use(http.get('*/api/v1/summary', () => HttpResponse.error()));
    renderDashboard();
    const chart = await panel('Linimasa deteksi hotspot');
    expect(await within(chart).findAllByTestId('timeline-point')).not.toHaveLength(0);
    const kpi = await panel('Ringkasan');
    expect(await within(kpi).findByRole('alert')).toHaveTextContent(
      'Tidak dapat menghubungi server.',
    );
  });

  it('menampilkan status memuat sebelum data tiba', async () => {
    renderDashboard();
    expect((await screen.findAllByText('Memuat data…')).length).toBeGreaterThan(0);
    await panel('Ringkasan');
  });

  it('mengirim filter dari URL dan membuang yang tidak berlaku', async () => {
    const urls: URL[] = [];
    server.use(
      http.get('*/api/v1/summary', ({ request }) => {
        urls.push(new URL(request.url));
        return HttpResponse.json(summary);
      }),
    );
    renderDashboard('/?province_code=14&satellite=N20,N21&confidence=h&exclude_non_veg=true');
    await panel('Ringkasan');
    const params = urls[0].searchParams;
    expect(params.get('province_code')).toBe('14');
    expect(params.get('satellite')).toBe('N20,N21');
    expect(params.get('confidence')).toBe('h');
    expect(params.has('date_from') && params.has('date_to')).toBe(true);
    // rentang memuat NRT → exclude_non_veg tidak dikirim (422 FILTER_NOT_APPLICABLE)
    expect(params.has('exclude_non_veg')).toBe(false);
  });

  it('mengganti granularitas meminta ulang linimasa dengan granularity itu', async () => {
    const requested: (string | null)[] = [];
    server.use(
      http.get('*/api/v1/timeline', ({ request }) => {
        const granularity = new URL(request.url).searchParams.get('granularity');
        requested.push(granularity);
        return HttpResponse.json({ ...timeline, granularity: granularity ?? 'daily' });
      }),
    );
    renderDashboard();
    const chart = await panel('Linimasa deteksi hotspot');
    expect(await within(chart).findByLabelText('Harian')).toBeChecked();
    fireEvent.click(within(chart).getByLabelText('Bulanan'));
    expect(
      await within(await panel('Linimasa deteksi hotspot')).findByLabelText('Bulanan'),
    ).toBeChecked();
    expect(requested).toEqual([null, 'monthly']);
  });

  it('tidak memakai kata "kebakaran" pada panel (FR-G1)', async () => {
    const { container } = renderDashboard();
    await panel('Linimasa deteksi hotspot');
    await panel('Ringkasan');
    expect((container.textContent ?? '').replace(DISCLAIMER, '').toLowerCase()).not.toContain(
      'kebakaran',
    );
  });
});
