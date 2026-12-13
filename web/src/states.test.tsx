import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { delay, http } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from './App';
import { DISCLAIMER } from './features/status/texts';
import { scenarioHandlers, type Scenario } from './mocks/scenarios';
import { server } from './mocks/server';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderApp(entry = '/') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  );
}

/** Panel data Dashboard dan operasi API yang mengisinya. */
const DASHBOARD_PANELS = [
  'Ringkasan',
  'Linimasa deteksi hotspot',
  'Peringkat provinsi',
  'Peta deteksi hotspot',
  'Distribusi FRP',
];
const DASHBOARD_OPERATIONS = [
  'getSummary',
  'getTimeline',
  'getProvinceRanking',
  'getDetections',
  'getFrpDistribution',
];

describe('state galat: setiap panel berperilaku sama (AC-G8.3)', () => {
  const cases: [Scenario, string, boolean][] = [
    ['unavailable', 'Database belum siap.', true],
    ['rate-limited', 'Terlalu banyak permintaan. Coba lagi sebentar lagi.', true],
    ['internal', 'Terjadi galat di server.', false],
  ];

  it.each(cases)(
    'Dashboard, skenario %s: pesan API, ID permintaan, dan tombol Coba lagi di semua panel',
    async (scenario, message, retryHint) => {
      server.use(...scenarioHandlers(scenario, DASHBOARD_OPERATIONS));
      renderApp('/?province_code=93');

      for (const name of DASHBOARD_PANELS) {
        const panel = await screen.findByRole('region', { name });
        const alert = await within(panel).findByRole('alert');
        expect(alert, name).toHaveTextContent(message);
        expect(alert, name).toHaveTextContent('ID permintaan:');
        expect(within(alert).getByRole('button', { name: 'Coba lagi' }), name).toBeInTheDocument();
        if (retryHint) {
          expect(alert, name).toHaveTextContent('Coba lagi beberapa saat lagi.');
        } else {
          expect(alert, name).not.toHaveTextContent('beberapa saat');
        }
      }
    },
  );

  it('Coba lagi memulihkan satu panel tanpa mengganggu panel lain', async () => {
    server.use(...scenarioHandlers('unavailable', ['getTimeline']));
    renderApp('/');
    const timeline = () => screen.getByRole('region', { name: 'Linimasa deteksi hotspot' });

    await within(
      await screen.findByRole('region', { name: 'Linimasa deteksi hotspot' }),
    ).findByRole('alert');
    const summary = await screen.findByRole('region', { name: 'Ringkasan' });
    await waitFor(() => expect(summary).not.toHaveAttribute('aria-busy', 'true'));
    expect(within(summary).queryByRole('alert')).not.toBeInTheDocument();

    server.resetHandlers();
    fireEvent.click(within(timeline()).getByRole('button', { name: 'Coba lagi' }));
    await waitFor(() => expect(within(timeline()).queryByRole('alert')).not.toBeInTheDocument());
    await waitFor(() => expect(timeline()).not.toHaveAttribute('aria-busy', 'true'));
  });

  it('halaman Status: galat di panel run dan di indikator kesegaran, footer tetap tampil', async () => {
    server.use(...scenarioHandlers('unavailable', ['getPipelineStatus']));
    renderApp('/status');

    const runs = await screen.findByRole('region', { name: 'Status sumber dan run' });
    expect(await within(runs).findByRole('alert')).toHaveTextContent('Database belum siap.');
    const freshness = await screen.findByRole('region', { name: 'Kesegaran data' });
    expect(await within(freshness).findByRole('alert')).toHaveTextContent(
      'Kesegaran data tidak dapat dimuat.',
    );
    expect(screen.getByLabelText('Disclaimer dan atribusi')).toHaveTextContent(DISCLAIMER);
  });

  it('galat /meta: pesan dan Coba lagi di area isi; disclaimer, atribusi, dan kesegaran tetap tampil', async () => {
    server.use(...scenarioHandlers('rate-limited', ['getMeta']));
    renderApp('/');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Pengaturan data tidak dapat dimuat.');
    expect(alert).toHaveTextContent('Coba lagi beberapa saat lagi.');
    expect(screen.getByLabelText('Disclaimer dan atribusi')).toHaveTextContent(DISCLAIMER);
    expect(screen.getByRole('region', { name: 'Kesegaran data' })).toBeInTheDocument();

    server.resetHandlers();
    fireEvent.click(within(alert).getByRole('button', { name: 'Coba lagi' }));
    expect(await screen.findByRole('form', { name: 'Filter' })).toBeInTheDocument();
  });
});

describe('state memuat (AC-G8.1)', () => {
  it('panel menandai aria-busy dan menampilkan pesan memuat selama permintaan berjalan', async () => {
    server.use(http.get('*/api/v1/summary', async () => await delay('infinite')));
    renderApp('/');

    const panel = await screen.findByRole('region', { name: 'Ringkasan' });
    expect(panel).toHaveAttribute('aria-busy', 'true');
    expect(within(panel).getByRole('status')).toHaveTextContent('Memuat data…');
    // Panel lain tidak ikut menunggu.
    const timeline = await screen.findByRole('region', { name: 'Linimasa deteksi hotspot' });
    await waitFor(() => expect(timeline).not.toHaveAttribute('aria-busy', 'true'));
  });
});
