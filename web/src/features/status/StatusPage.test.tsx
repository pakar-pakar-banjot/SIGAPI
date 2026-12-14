import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from '../../App';
import type { PipelineStatus, Run, SourceStatus } from '../../api/types';
import { examplesFor, getOperation } from '../../mocks/contract';
import { server } from '../../mocks/server';
import { metaExample } from '../../test/fixtures';
import { DISCLAIMER, LATENCY_NOTE } from './texts';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const example = examplesFor(getOperation('getPipelineStatus'), 200)[0].body as PipelineStatus;
const meta = metaExample();

function serve(body: Partial<PipelineStatus>) {
  const urls: URL[] = [];
  server.use(
    http.get('*/api/v1/pipeline/status', ({ request }) => {
      urls.push(new URL(request.url));
      return HttpResponse.json({ ...example, ...body });
    }),
  );
  return urls;
}

function renderApp(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  );
}

async function statusPanel(): Promise<HTMLElement> {
  const region = await screen.findByRole('region', { name: 'Status sumber dan run' });
  await waitFor(() => expect(region).not.toHaveAttribute('aria-busy', 'true'));
  return region;
}

const sourceCard = (region: HTMLElement, name: RegExp) =>
  within(region).getByRole('listitem', { name });

const nrt = example.sources[0];
const sp: SourceStatus = {
  ...nrt,
  source_id: 'VIIRS_NOAA20_SP',
  processing_level: 'SP',
  freshness: 'stale',
  latest_acq_datetime_utc: '2026-06-30T23:00:00Z',
  data_age_hours: 1900,
};
const failedRun: Run = {
  ...example.runs[0],
  run_id: 'run-gagal',
  status: 'FAILED',
  error_code: 'FIRMS_HTTP_ERROR',
  error_detail: 'Server FIRMS tidak merespons',
  warnings: ['jendela dipersempit'],
  rejected_by_reason: { BAD_COORD: 2 },
  rejected_count: 2,
};

describe('halaman Status (ST-1…ST-5)', () => {
  it('menampilkan kesegaran dan kondisi per sumber dari getPipelineStatus', async () => {
    serve({});
    renderApp('/status');
    const region = await statusPanel();
    const card = sourceCard(region, /NOAA-20, NRT/);
    expect(card).toHaveTextContent('dalam batas (≤ 18 jam)');
    expect(card).toHaveTextContent('19 Sep 2026 12.46 WIB (UTC 05.46)');
    expect(card).toHaveTextContent('umur 6,23 jam');
    expect(within(region).getByRole('region', { name: 'Kondisi poll' })).toHaveTextContent(
      'Normal',
    );
  });

  it('sumber SP tampil "arsip", bukan basi, walau API menandai stale', async () => {
    serve({ sources: [nrt, sp] });
    renderApp('/status');
    const region = await statusPanel();
    const card = sourceCard(region, /NOAA-20, arsip \(SP\)/);
    expect(card).toHaveTextContent('arsip (SP)');
    expect(card).toHaveTextContent('Arsip, tidak dihitung basi');
    expect(card).not.toHaveTextContent(/basi \(>/);
  });

  it('sumber NRT stale tampil "basi" dengan ambang dari API', async () => {
    serve({ sources: [{ ...nrt, freshness: 'stale', data_age_hours: 40 }] });
    renderApp('/status');
    const region = await statusPanel();
    expect(sourceCard(region, /NOAA-20, NRT/)).toHaveTextContent('basi (> 30 jam)');
  });

  it('kondisi terganggu bila API menandai degraded', async () => {
    serve({ sources: [{ ...nrt, state: 'degraded', consecutive_failures: 3 }] });
    renderApp('/status');
    const region = await statusPanel();
    const poll = within(region).getByRole('region', { name: 'Kondisi poll' });
    expect(poll).toHaveTextContent('Terganggu');
    expect(poll).toHaveTextContent('Kegagalan berturut-turut3');
  });

  it('belum ada run sama sekali: state kosong (AC-14.2)', async () => {
    serve({ sources: [], runs: [] });
    renderApp('/status');
    const region = await statusPanel();
    expect(within(region).getByText(/Belum ada run pipeline yang tercatat/)).toBeInTheDocument();
    expect(within(region).queryByRole('table')).not.toBeInTheDocument();
    expect(within(region).queryByRole('listitem')).not.toBeInTheDocument();
  });

  it('run gagal: status, kode galat, detail, ditolak per alasan, dan peringatan di rincian (ST-4)', async () => {
    serve({ runs: [failedRun] });
    renderApp('/status');
    const region = await statusPanel();
    expect(within(region).getAllByText('gagal', { selector: '.pill' })).toHaveLength(2);
    for (const text of [
      'FIRMS_HTTP_ERROR',
      'Server FIRMS tidak merespons',
      'BAD_COORD: 2',
      'jendela dipersempit',
    ]) {
      expect(within(region).getByText(text)).toBeInTheDocument();
    }
  });

  it('filter status dan mode hanya mengirim parameter yang diizinkan', async () => {
    const urls = serve({});
    renderApp('/status');
    const region = await statusPanel();
    fireEvent.change(within(region.parentElement as HTMLElement).getByLabelText('Status'), {
      target: { value: 'FAILED' },
    });
    await waitFor(() =>
      expect(urls.some((u) => u.searchParams.get('status') === 'FAILED')).toBe(true),
    );
    fireEvent.change(screen.getByLabelText('Mode'), { target: { value: 'backfill' } });
    await waitFor(() =>
      expect(urls.some((u) => u.searchParams.get('mode') === 'backfill')).toBe(true),
    );
    for (const url of urls) {
      for (const key of url.searchParams.keys()) {
        expect(['limit', 'mode', 'status']).toContain(key);
      }
    }
  });

  it('filter tanpa hasil: pesan khusus, bukan state "belum ada run"', async () => {
    serve({ runs: [] });
    renderApp('/status?x=1');
    await statusPanel();
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'FAILED' } });
    expect(
      await screen.findByText('Tidak ada run yang cocok dengan filter ini.'),
    ).toBeInTheDocument();
  });

  it('terpotong: pemberitahuan ada run lebih lama', async () => {
    serve({ truncated: true });
    renderApp('/status');
    const region = await statusPanel();
    expect(within(region).getByRole('status')).toHaveTextContent(/ada run lebih lama/i);
  });

  it('galat API: pesan dan Coba lagi', async () => {
    server.use(http.get('*/api/v1/pipeline/status', () => HttpResponse.error()));
    renderApp('/status');
    const region = await screen.findByRole('region', { name: 'Status sumber dan run' });
    expect(await within(region).findByRole('alert')).toBeInTheDocument();
    server.use(http.get('*/api/v1/pipeline/status', () => HttpResponse.json(example)));
    fireEvent.click(within(region).getByRole('button', { name: 'Coba lagi' }));
    expect(await screen.findByRole('table', { name: 'Run terbaru' })).toBeInTheDocument();
  });
});

describe.each(['/', '/bandingkan', '/status'])(
  'indikator kesegaran, disclaimer, dan atribusi di %s (SH-3, SH-4, SH-5)',
  (path) => {
    it('terlihat tanpa interaksi', async () => {
      serve({});
      renderApp(path);
      if (path === '/status') {
        // Halaman Status menampilkan kesegaran lewat kartu sumber, bukan banner SH-3.
        await statusPanel();
        expect(screen.queryByRole('region', { name: 'Kesegaran data' })).not.toBeInTheDocument();
      } else {
        await expectFreshnessBanner();
      }
      const footer = await screen.findByRole('contentinfo', { name: 'Disclaimer dan atribusi' });
      expect(footer).toHaveTextContent(DISCLAIMER);
      expect(footer).toHaveTextContent('Data terakhir dimuat:');
      expect(footer).toHaveTextContent('NASA FIRMS');
      expect(footer).toHaveTextContent('Badan Informasi Geospasial (BIG)');
      expect(footer).toHaveTextContent(meta.boundary_version);
      expect(footer).toHaveTextContent('OpenStreetMap');
    });
  },
);

async function expectFreshnessBanner() {
  const freshness = await screen.findByRole('region', { name: 'Kesegaran data' });
  await waitFor(() => expect(freshness).not.toHaveAttribute('aria-busy', 'true'));
  for (const satellite of meta.satellites) {
    expect(within(freshness).getByText(satellite.name)).toBeInTheDocument();
  }
  expect(freshness).toHaveTextContent('2026-09-19 05:46 UTC / 2026-09-19 12:46 WIB');
  expect(freshness).toHaveTextContent('dalam batas (≤ 18 jam)');
  expect(freshness).toHaveTextContent(LATENCY_NOTE);
}

describe('indikator kesegaran (SH-3)', () => {
  it('meminta limit=1 saja (G-2)', async () => {
    const urls = serve({});
    renderApp('/');
    await screen.findByRole('region', { name: 'Kesegaran data' });
    await waitFor(() => expect(urls.length).toBeGreaterThan(0));
    expect(urls[0].searchParams.get('limit')).toBe('1');
    expect([...urls[0].searchParams.keys()]).toEqual(['limit']);
  });

  it('satelit tanpa sumber di API: belum ada data', async () => {
    serve({});
    renderApp('/');
    const freshness = await screen.findByRole('region', { name: 'Kesegaran data' });
    await waitFor(() => expect(freshness).not.toHaveAttribute('aria-busy', 'true'));
    const other = meta.satellites.find((s) => s.satellite === 'N21');
    expect(other).toBeDefined();
    expect(within(freshness).getByText(other!.name).closest('li')).toHaveTextContent(
      'belum ada data',
    );
  });

  it('galat memuat: pesan dan Coba lagi, halaman lain tetap tampil', async () => {
    server.use(http.get('*/api/v1/pipeline/status', () => HttpResponse.error(), { once: true }));
    renderApp('/');
    const freshness = await screen.findByRole('region', { name: 'Kesegaran data' });
    expect(await within(freshness).findByRole('alert')).toHaveTextContent(
      'Kesegaran data tidak dapat dimuat.',
    );
    expect(freshness).toHaveTextContent(LATENCY_NOTE);
    expect(screen.getByRole('contentinfo')).toBeInTheDocument();
  });

  it('kata "kebakaran" hanya muncul di kalimat disclaimer (FR-G1)', async () => {
    serve({});
    renderApp('/status');
    await statusPanel();
    const text = (document.body.textContent ?? '').replace(DISCLAIMER, '');
    expect(text.toLowerCase()).not.toContain('kebakaran');
  });
});
