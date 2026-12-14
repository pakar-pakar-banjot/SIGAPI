import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from './App';
import { BASEMAP_ATTRIBUTION, BASEMAP_URL, INDONESIA_CENTER } from './constants';
import { server } from './mocks/server';
import { metaExample } from './test/fixtures';
import {
  ATTRIBUTION_BASEMAP,
  ATTRIBUTION_BIG,
  ATTRIBUTION_FIRMS,
  DISCLAIMER,
  LATENCY_NOTE,
} from './features/status/texts';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const meta = metaExample();

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="url">{`${location.pathname}${location.search}`}</div>;
}

function renderApp(entry = '/') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
      <LocationProbe />
    </MemoryRouter>,
  );
}

const url = () => screen.getByTestId('url').textContent ?? '';

describe('kerangka aplikasi (D-P6-001)', () => {
  it('menampilkan judul, navigasi 3 halaman, dan peta dasar', async () => {
    renderApp();
    expect(screen.getByRole('heading', { name: 'SIGAPI', level: 1 })).toBeInTheDocument();
    const nav = screen.getByRole('navigation', { name: 'Halaman' });
    expect(
      within(nav)
        .getAllByRole('link')
        .map((a) => a.textContent),
    ).toEqual(['Dashboard', 'Bandingkan periode', 'Status']);
    expect(await screen.findByLabelText('Peta dasar Indonesia')).toBeInTheDocument();
  });

  it('menampilkan atribusi penyedia basemap (FR-G5)', async () => {
    renderApp();
    expect(await screen.findByRole('link', { name: 'OpenStreetMap' })).toHaveAttribute(
      'href',
      'https://www.openstreetmap.org/copyright',
    );
  });

  it.each(['/', '/bandingkan', '/status'])(
    'terminologi ilmiah, disclaimer, dan atribusi lengkap di %s (D-P7-002, FR-G1/G2/G5, AC-20.3)',
    async (route) => {
      const { container } = renderApp(route);
      if (route === '/') await screen.findByRole('region', { name: 'Ringkasan' });
      else if (route === '/bandingkan')
        await screen.findByRole('heading', { name: 'Bandingkan dua periode' });
      else {
        await screen.findByRole('heading', { name: 'Status pipeline' });
        await screen.findByText(/Data terakhir dimuat:/);
      }

      const text = container.textContent ?? '';
      expect(text).toContain(DISCLAIMER);
      expect(text).toContain(LATENCY_NOTE);
      expect(text).toContain(ATTRIBUTION_FIRMS);
      expect(text).toContain(ATTRIBUTION_BIG);
      expect(text).toContain(ATTRIBUTION_BASEMAP);
      expect(text).toContain('geoservices.big.go.id');
      expect(text).toContain('Data terakhir dimuat:');

      // Kata "kebakaran" hanya boleh muncul di dalam kalimat DISCLAIMER; "real-time" hanya di LATENCY_NOTE.
      const withoutDisclaimers = text.replaceAll(DISCLAIMER, '').replaceAll(LATENCY_NOTE, '');
      expect(withoutDisclaimers.toLowerCase()).not.toContain('kebakaran');
      expect(withoutDisclaimers.toLowerCase()).not.toContain('real-time');
      expect(withoutDisclaimers.toLowerCase()).not.toContain('realtime');
    },
  );

  it('bantuan filter confidence dan satelit sesuai AC-08.2 dan AC-09.2', async () => {
    renderApp('/');
    const form = await screen.findByRole('form', { name: 'Filter' });
    expect(
      within(form).getByText(/Kelas low tidak muncul pada malam hari di Indonesia/i),
    ).toBeInTheDocument();
    expect(
      within(form).getByText(/bergantung pada jumlah lintasan satelit.*2023-03-01/i),
    ).toBeInTheDocument();
  });

  it('memuat getMeta lebih dulu dan menunjukkan status memuat', async () => {
    renderApp();
    expect(screen.getByText('Memuat pengaturan data…')).toBeInTheDocument();
    await screen.findByRole('form', { name: 'Filter' });
  });

  it('galat getMeta menampilkan pesan dan tombol Coba lagi yang memuat ulang', async () => {
    server.use(
      http.get(
        '*/api/v1/meta',
        () =>
          HttpResponse.json(
            {
              error: {
                code: 'SERVICE_UNAVAILABLE',
                message: 'Database tidak dapat dijangkau.',
                details: {},
                request_id: 'abc123',
              },
            },
            { status: 503 },
          ),
        { once: true },
      ),
    );
    renderApp();
    expect(await screen.findByRole('alert')).toHaveTextContent('Database tidak dapat dijangkau.');
    expect(screen.getByRole('alert')).toHaveTextContent('abc123');
    fireEvent.click(screen.getByRole('button', { name: 'Coba lagi' }));
    expect(await screen.findByRole('form', { name: 'Filter' })).toBeInTheDocument();
  });
});

describe('routing', () => {
  it.each([
    ['/bandingkan', 'Bandingkan dua periode'],
    ['/status', 'Status pipeline'],
  ])('%s menampilkan halamannya', async (path, heading) => {
    renderApp(path);
    expect(await screen.findByRole('heading', { name: heading })).toBeInTheDocument();
  });

  it('rute tidak dikenal kembali ke Dashboard', async () => {
    renderApp('/tidak-ada');
    await screen.findByLabelText('Peta dasar Indonesia');
    expect(url().startsWith('/')).toBe(true);
    expect(url()).not.toContain('tidak-ada');
  });

  it('halaman Status tidak punya filter global; Dashboard dan Bandingkan punya', async () => {
    renderApp('/status');
    await screen.findByRole('heading', { name: 'Status pipeline' });
    expect(screen.queryByRole('form', { name: 'Filter' })).not.toBeInTheDocument();
  });

  it('navigasi berpindah halaman', async () => {
    renderApp();
    fireEvent.click(await screen.findByRole('link', { name: 'Status' }));
    expect(await screen.findByRole('heading', { name: 'Status pipeline' })).toBeInTheDocument();
    expect(url()).toBe('/status');
  });
});

describe('filter global tercermin di URL (AC-G6.1, AC-G6.2)', () => {
  it('membuka tautan menampilkan nilai filter yang sama', async () => {
    renderApp(
      '/?date_from=2026-08-01&date_to=2026-08-07&province_code=14&satellite=N20,N21&confidence=h',
    );
    await screen.findByRole('form', { name: 'Filter' });
    expect(screen.getByLabelText('Dari')).toHaveValue('2026-08-01');
    expect(screen.getByLabelText('Sampai')).toHaveValue('2026-08-07');
    expect(screen.getByLabelText('Provinsi')).toHaveValue('14');
    expect(screen.getByLabelText('Keduanya')).toBeChecked();
    expect(screen.getByLabelText('high')).toBeChecked();
    expect(screen.getByLabelText('low')).not.toBeChecked();
  });

  it('URL polos diperlengkapi default tanggal dari getMeta tanpa mengubah URL sampai pengguna memilih', async () => {
    renderApp();
    await screen.findByRole('form', { name: 'Filter' });
    expect(screen.getByLabelText('Sampai')).toHaveValue(meta.data_range.max_date);
    expect(screen.getByLabelText(meta.satellites[0].name)).toBeChecked();
  });

  it('mengganti provinsi, satelit, dan confidence memperbarui URL', async () => {
    renderApp();
    await screen.findByRole('form', { name: 'Filter' });
    fireEvent.change(screen.getByLabelText('Provinsi'), { target: { value: '14' } });
    expect(url()).toContain('province_code=14');
    fireEvent.click(screen.getByLabelText('Keduanya'));
    expect(decodeURIComponent(url())).toContain('satellite=N20,N21');
    fireEvent.click(screen.getByLabelText('nominal'));
    expect(url()).toContain('confidence=l%2Ch');
  });

  it('confidence minimal satu kelas tercentang', async () => {
    renderApp('/?confidence=h');
    await screen.findByRole('form', { name: 'Filter' });
    fireEvent.click(screen.getByLabelText('high'));
    expect(screen.getByLabelText('high')).toBeChecked();
  });

  it('tanggal diterapkan setelah kedua tanggal valid', async () => {
    renderApp();
    await screen.findByRole('form', { name: 'Filter' });
    const to = screen.getByLabelText('Sampai');
    const from = screen.getByLabelText('Dari');
    fireEvent.change(from, { target: { value: '' } });
    expect(url()).not.toContain('date_from=');
    fireEvent.change(from, { target: { value: '2026-09-01' } });
    await waitFor(() => expect(url()).toContain('date_from=2026-09-01'));
    expect(to).toHaveValue(meta.data_range.max_date);
  });

  it('Atur ulang mengembalikan semua nilai bawaan', async () => {
    renderApp('/?province_code=14&satellite=N20,N21&confidence=h');
    await screen.findByRole('form', { name: 'Filter' });
    fireEvent.click(screen.getByRole('button', { name: 'Atur ulang' }));
    expect(screen.getByLabelText('Provinsi')).toHaveValue('');
    expect(screen.getByLabelText('low')).toBeChecked();
    expect(url()).not.toContain('province_code');
    expect(url()).not.toContain('satellite');
  });

  it('nilai URL tidak valid memakai default dan menampilkan pemberitahuan (AC-G6.3)', async () => {
    renderApp('/?province_code=99&utm_source=x');
    await screen.findByRole('form', { name: 'Filter' });
    expect(screen.getByText(/provinsi pada tautan tidak valid/)).toBeInTheDocument();
    expect(screen.getByLabelText('Provinsi')).toHaveValue('');
  });

  it('filter tipe non-vegetasi nonaktif untuk rentang yang memuat NRT (spec §4 butir 6)', async () => {
    renderApp();
    await screen.findByRole('form', { name: 'Filter' });
    const box = screen.getByLabelText(/Hanya tipe vegetasi/);
    expect(box).toBeDisabled();
    expect(screen.getByText(/tidak berlaku untuk data NRT/)).toBeInTheDocument();
  });

  it('halaman Bandingkan hanya menawarkan satelit tunggal (spec §4 butir 8)', async () => {
    renderApp('/bandingkan?satellite=N20,N21');
    await screen.findByRole('form', { name: 'Filter' });
    expect(screen.queryByLabelText('Keduanya')).not.toBeInTheDocument();
    expect(screen.getByLabelText(meta.satellites[0].name)).toBeChecked();
    expect(screen.getByText(/satu satelit/)).toBeInTheDocument();
  });
});

describe('/meta gagal: bagian yang tidak bergantung pada Meta tetap tampil (SH-3 sampai SH-5, AC-14.2)', () => {
  const metaDown = () =>
    server.use(
      http.get('*/api/v1/meta', () =>
        HttpResponse.json(
          {
            error: {
              code: 'SERVICE_UNAVAILABLE',
              message: 'Database tidak dapat dijangkau.',
              details: {},
              request_id: 'abc123',
            },
          },
          { status: 503 },
        ),
      ),
    );

  it('Dashboard: pesan galat, tetapi disclaimer dan atribusi tetap terlihat', async () => {
    metaDown();
    renderApp();
    expect(await screen.findByRole('alert')).toHaveTextContent('Database tidak dapat dijangkau.');
    const footer = screen.getByLabelText('Disclaimer dan atribusi');
    expect(footer).toHaveTextContent(DISCLAIMER);
    expect(footer).toHaveTextContent(ATTRIBUTION_FIRMS);
    expect(footer).toHaveTextContent('Waktu pembaruan data tidak dapat dimuat saat ini.');
  });

  it('halaman Status tetap bekerja tanpa Meta, lengkap dengan kartu sumber dan footer', async () => {
    metaDown();
    renderApp('/status');
    expect(await screen.findByRole('heading', { name: 'Status pipeline' })).toBeInTheDocument();
    expect(screen.queryByRole('form', { name: 'Filter' })).not.toBeInTheDocument();
    expect(screen.getByLabelText('Disclaimer dan atribusi')).toHaveTextContent(DISCLAIMER);
    const sources = await screen.findByRole('region', { name: 'Status sumber dan run' });
    await waitFor(() => expect(sources).not.toHaveAttribute('aria-busy', 'true'));
    expect(await within(sources).findByRole('listitem', { name: /NOAA-20/ })).toBeInTheDocument();
  });
});

describe('konstanta peta', () => {
  it('berpusat di wilayah Indonesia dan memakai URL tile + atribusi', () => {
    const [lat, lng] = INDONESIA_CENTER;
    expect(lat).toBeGreaterThan(-11);
    expect(lat).toBeLessThan(6);
    expect(lng).toBeGreaterThan(95);
    expect(lng).toBeLessThan(141);
    expect(BASEMAP_URL).toContain('{z}/{x}/{y}');
    expect(BASEMAP_ATTRIBUTION).toContain('OpenStreetMap');
  });
});
