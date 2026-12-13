import { render, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from '../../App';
import { examplesFor, getOperation } from '../../mocks/contract';
import { server } from '../../mocks/server';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const example = examplesFor(getOperation('getFrpDistribution'), 200)[0].body as {
  bins: { count: number }[];
  total_detections: number;
};

function renderDashboard(entry = '/') {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  );
}

describe('DB-8: histogram FRP (FR-11)', () => {
  it('menampilkan 8 kelas dalam MW dengan angka dari API (AC-11.1)', async () => {
    renderDashboard();
    const panel = await screen.findByRole('region', { name: 'Distribusi FRP' });
    const table = await within(panel).findByRole('table');

    expect(within(table).getByRole('columnheader', { name: 'FRP (MW)' })).toBeInTheDocument();
    const rows = within(table).getAllByRole('row').slice(1);
    expect(rows).toHaveLength(8);
    expect(rows.map((row) => Number(within(row).getByRole('cell').textContent))).toEqual(
      example.bins.map((bin) => bin.count),
    );
    expect(within(rows[0]).getByRole('rowheader')).toHaveTextContent('0 – < 5');
    expect(within(rows[7]).getByRole('rowheader')).toHaveTextContent('≥ 500');
  });

  it('memakai filter global yang sama dengan panel lain', async () => {
    let query = '';
    server.use(
      http.get('*/api/v1/frp/distribution', ({ request }) => {
        query = new URL(request.url).searchParams.toString();
        return HttpResponse.json(example);
      }),
    );
    renderDashboard('/?date_from=2026-08-01&date_to=2026-08-07&province_code=93&confidence=h');
    const panel = await screen.findByRole('region', { name: 'Distribusi FRP' });
    await within(panel).findByRole('table');

    expect(query).toContain('date_from=2026-08-01&date_to=2026-08-07&province_code=93');
    expect(query).toContain('confidence=h');
  });

  it('tanpa deteksi menampilkan state kosong, bukan tabel nol (AC-11.2)', async () => {
    server.use(
      http.get('*/api/v1/frp/distribution', () =>
        HttpResponse.json({
          ...example,
          total_detections: 0,
          bins: example.bins.map((bin) => ({ ...bin, count: 0 })),
        }),
      ),
    );
    renderDashboard();
    const panel = await screen.findByRole('region', { name: 'Distribusi FRP' });
    expect(
      await within(panel).findByText('Tidak ada deteksi hotspot untuk filter ini.'),
    ).toBeInTheDocument();
    expect(within(panel).queryByRole('table')).not.toBeInTheDocument();
  });
});
