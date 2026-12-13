import { render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from '../../App';
import type { DetectionCollection } from '../../api/types';
import { examplesFor, getOperation } from '../../mocks/contract';
import { server } from '../../mocks/server';
import { metaExample } from '../../test/fixtures';
import { parseBoundaries } from './boundaries';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const detections = examplesFor(getOperation('getDetections'), 200)[0].body as DetectionCollection;
const ATTRIBUTION = 'Batas wilayah: Badan Informasi Geospasial (BIG), edisi uji';

function square(code: string, west: number, south: number) {
  return {
    type: 'Feature',
    properties: { province_code: code, province_name: `Provinsi ${code}` },
    geometry: {
      type: 'MultiPolygon',
      coordinates: [
        [
          [
            [west, south],
            [west + 1, south],
            [west + 1, south + 1],
            [west, south + 1],
            [west, south],
          ],
        ],
      ],
    },
  };
}

const boundaries = (version: string = detections.boundary_version) => ({
  type: 'FeatureCollection',
  boundary_version: version,
  attribution: ATTRIBUTION,
  features: [square('11', 95, 4), square('93', 137, -8)],
});

function serveBoundaries(body: unknown, init?: { status?: number; html?: boolean }) {
  server.use(
    http.get('*/boundaries/provinces-simplified.geojson', () =>
      init?.html
        ? new HttpResponse('<!doctype html><html></html>', {
            headers: { 'Content-Type': 'text/html' },
          })
        : HttpResponse.json(body as object, { status: init?.status ?? 200 }),
    ),
  );
}

function renderDashboard(entry: string) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
    </MemoryRouter>,
  );
}

async function mapPanel(): Promise<HTMLElement> {
  const region = await screen.findByRole('region', { name: 'Peta deteksi hotspot' });
  await waitFor(() => expect(region).not.toHaveAttribute('aria-busy', 'true'));
  return region;
}

// garis batas tidak interaktif; titik deteksi punya kelas leaflet-interactive
const boundaryPaths = (region: HTMLElement) =>
  region.querySelectorAll('.leaflet-overlay-pane path:not(.leaflet-interactive)');

describe('parseBoundaries', () => {
  it('menerima FeatureCollection berfitur valid', () => {
    expect(parseBoundaries(boundaries())?.features).toHaveLength(2);
  });

  it.each([
    ['null', null],
    ['bukan koleksi', { type: 'Feature' }],
    ['tanpa fitur', { type: 'FeatureCollection', features: [] }],
    [
      'fitur tanpa province_code',
      { type: 'FeatureCollection', features: [{ properties: {}, geometry: { type: 'Polygon' } }] },
    ],
    [
      'geometri bukan poligon',
      {
        type: 'FeatureCollection',
        features: [{ properties: { province_code: '11' }, geometry: { type: 'Point' } }],
      },
    ],
  ])('menolak %s', (_name, value) => {
    expect(parseBoundaries(value)).toBeNull();
  });
});

describe('lapisan batas provinsi (D-P6-004)', () => {
  it('tampilan nasional: garis semua provinsi, atribusi BIG, dan catatan perkiraan', async () => {
    serveBoundaries(boundaries());
    renderDashboard('/');
    const region = await mapPanel();
    await waitFor(() => expect(boundaryPaths(region)).toHaveLength(2));
    expect(within(region).getByText(ATTRIBUTION)).toBeInTheDocument();
    expect(within(region).getByText(/hanya perkiraan untuk tampilan/)).toBeInTheDocument();
  });

  it('provinsi dipilih: garis batas dan titik deteksi tampil bersama, klik titik tidak terhalang', async () => {
    serveBoundaries(boundaries());
    renderDashboard('/?province_code=93');
    const region = await mapPanel();
    await waitFor(() => expect(boundaryPaths(region)).toHaveLength(2));
    await waitFor(() =>
      expect(region.querySelectorAll('.leaflet-interactive')).toHaveLength(
        detections.features.length,
      ),
    );
  });

  it('provinsi terpilih ditebalkan, provinsi lain memakai garis tipis', async () => {
    serveBoundaries(boundaries());
    renderDashboard('/?province_code=93');
    const region = await mapPanel();
    await waitFor(() => expect(boundaryPaths(region)).toHaveLength(2));
    const strokes = [...boundaryPaths(region)].map((p) => [
      p.getAttribute('stroke'),
      p.getAttribute('stroke-width'),
    ]);
    // urutan fitur di berkas: 11 lalu 93
    expect(strokes).toEqual([
      ['#78716c', '1'],
      ['#9a3412', '2.5'],
    ]);
  });

  it('tampilan nasional: semua provinsi memakai garis tipis', async () => {
    serveBoundaries(boundaries());
    renderDashboard('/');
    const region = await mapPanel();
    await waitFor(() => expect(boundaryPaths(region)).toHaveLength(2));
    for (const path of boundaryPaths(region)) {
      expect(path.getAttribute('stroke')).toBe('#78716c');
    }
  });

  it('berkas tidak ada: pemberitahuan, peta dan titik tetap jalan', async () => {
    renderDashboard('/?province_code=93');
    const region = await mapPanel();
    expect(
      await within(region).findByText(
        'Lapisan batas provinsi tidak tersedia; titik tetap ditampilkan.',
      ),
    ).toBeInTheDocument();
    expect(boundaryPaths(region)).toHaveLength(0);
    await waitFor(() =>
      expect(region.querySelectorAll('.leaflet-interactive')).toHaveLength(
        detections.features.length,
      ),
    );
  });

  it('server dev mengembalikan HTML (berkas belum diletakkan): dianggap tidak tersedia', async () => {
    serveBoundaries(null, { html: true });
    renderDashboard('/');
    const region = await mapPanel();
    expect(await within(region).findByText(/Lapisan batas provinsi tidak tersedia/)).toBeVisible();
  });

  it('versi batas pada garis berbeda dari versi batas data: diberi tahu', async () => {
    serveBoundaries(boundaries('BIG-lama'));
    renderDashboard('/?province_code=93');
    const region = await mapPanel();
    expect(
      await within(region).findByText(/Versi batas pada garis peta \(BIG-lama\)/),
    ).toBeVisible();
    expect(region).toHaveTextContent(detections.boundary_version);
  });

  it('tampilan nasional: versi garis dibandingkan dengan versi dari getMeta', async () => {
    serveBoundaries(boundaries('BIG-lama'));
    renderDashboard('/');
    const region = await mapPanel();
    expect(
      await within(region).findByText(/Versi batas pada garis peta \(BIG-lama\)/),
    ).toBeVisible();
    expect(region).toHaveTextContent(metaExample().boundary_version);
  });

  it('tampilan nasional dengan versi sama dengan getMeta: tanpa pemberitahuan versi', async () => {
    serveBoundaries(boundaries(metaExample().boundary_version));
    renderDashboard('/');
    const region = await mapPanel();
    await waitFor(() => expect(within(region).getByText(ATTRIBUTION)).toBeInTheDocument());
    expect(within(region).queryByText(/Versi batas pada garis peta/)).not.toBeInTheDocument();
  });

  it('versi sama: tidak ada pemberitahuan versi', async () => {
    serveBoundaries(boundaries());
    renderDashboard('/?province_code=93');
    const region = await mapPanel();
    await waitFor(() => expect(within(region).getByText(ATTRIBUTION)).toBeInTheDocument());
    expect(within(region).queryByText(/Versi batas pada garis peta/)).not.toBeInTheDocument();
  });
});
