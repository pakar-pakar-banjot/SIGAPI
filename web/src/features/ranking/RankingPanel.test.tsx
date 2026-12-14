import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from '../../App';
import type { ProvinceDetail, Ranking } from '../../api/types';
import { examplesFor, getOperation } from '../../mocks/contract';
import { server } from '../../mocks/server';
import { formatNumber } from '../summary/format';
import { DISCLAIMER } from '../status/texts';

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const example = <T,>(operationId: string): T =>
  examplesFor(getOperation(operationId), 200)[0].body as T;
const ranking = example<Ranking>('getProvinceRanking');
const detail = example<ProvinceDetail>('getProvince');

function LocationProbe() {
  const location = useLocation();
  return <div data-testid="url">{`${location.pathname}${location.search}`}</div>;
}

function renderDashboard(entry = '/') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <App />
      <LocationProbe />
    </MemoryRouter>,
  );
}

async function panel(): Promise<HTMLElement> {
  const region = await screen.findByRole('region', { name: 'Peringkat provinsi' });
  await waitFor(() => expect(region).not.toHaveAttribute('aria-busy', 'true'));
  return region;
}

/** Tombol baris peringkat: nama aksesibelnya "Peringkat N <provinsi> <jumlah>". */
const provinceButton = (scope: HTMLElement, name: string) =>
  within(scope).getByRole('button', { name: (label) => label.includes(` ${name} `) });

const url = () => screen.getByTestId('url').textContent ?? '';

describe('RankingPanel (DB-5)', () => {
  it('menampilkan peringkat sesuai urutan API dengan jumlah deteksi hotspot', async () => {
    renderDashboard();
    const region = await panel();
    const rows = within(region).getAllByRole('listitem');
    expect(rows).toHaveLength(ranking.items.length);
    ranking.items.forEach((item, index) => {
      const row = within(rows[index]);
      expect(row.getByRole('button')).toHaveAccessibleName(
        `Peringkat ${item.rank} ${item.province_name} ${formatNumber(item.count)}`,
      );
    });
    expect(
      within(region).getByText(/di luar provinsi tidak ikut dalam peringkat/i),
    ).toBeInTheDocument();
  });

  it('peringkat urut 1, 2, 3 walau jumlah sama (tanpa peringkat bersama)', async () => {
    renderDashboard();
    const region = await panel();
    const ranks = within(region)
      .getAllByRole('listitem')
      .map(
        (row) =>
          /Peringkat (\d+)/.exec(
            within(row).getByRole('button').getAttribute('aria-label') ?? '',
          )?.[1],
      );
    expect(ranks).toEqual(ranking.items.map((_, i) => String(i + 1)));
  });

  it('klik baris memilih provinsi: URL, baris tersorot, dan panel lain terfilter (FR-12)', async () => {
    const summaryUrls: URL[] = [];
    server.use(
      http.get('*/api/v1/summary', ({ request }) => {
        summaryUrls.push(new URL(request.url));
        return HttpResponse.json(example('getSummary'));
      }),
    );
    renderDashboard();
    const region = await panel();
    const target = ranking.items[1];
    fireEvent.click(provinceButton(region, target.province_name));
    expect(url()).toContain(`province_code=${target.province_code}`);
    const after = await panel();
    expect(provinceButton(after, target.province_name)).toHaveAttribute('aria-current', 'true');
    await waitFor(() =>
      expect(summaryUrls.at(-1)?.searchParams.get('province_code')).toBe(target.province_code),
    );
  });

  it('peringkat tidak dimuat ulang dan tidak mengirim province_code saat provinsi berganti', async () => {
    const urls: URL[] = [];
    server.use(
      http.get('*/api/v1/provinces/ranking', ({ request }) => {
        urls.push(new URL(request.url));
        return HttpResponse.json(ranking);
      }),
    );
    renderDashboard();
    const region = await panel();
    fireEvent.click(provinceButton(region, ranking.items[0].province_name));
    await waitFor(() => expect(url()).toContain('province_code='));
    await panel();
    expect(urls).toHaveLength(1);
    expect(urls[0].searchParams.has('province_code')).toBe(false);
  });

  it('provinsi terpilih di luar Top-N menampilkan peringkatnya dari getProvince', async () => {
    server.use(
      http.get('*/api/v1/provinces/11', () =>
        HttpResponse.json({
          ...detail,
          province: { code: '11', name: 'Aceh', local_tz: 'WIB' },
          rank: 12,
        }),
      ),
    );
    renderDashboard('/?province_code=11');
    const region = await panel();
    expect(await within(region).findByText(/Aceh: peringkat 12/)).toBeInTheDocument();
  });

  it('provinsi tanpa deteksi: "tidak masuk peringkat", bukan nomor atau 0', async () => {
    server.use(
      http.get('*/api/v1/provinces/11', () =>
        HttpResponse.json({
          ...detail,
          province: { code: '11', name: 'Aceh', local_tz: 'WIB' },
          total_detections: 0,
          rank: null,
        }),
      ),
    );
    renderDashboard('/?province_code=11');
    const region = await panel();
    expect(await within(region).findByText(/Aceh: tidak masuk peringkat/)).toBeInTheDocument();
  });

  it('"Kembali ke nasional" menghapus pilihan provinsi (AC-12.2)', async () => {
    renderDashboard('/?province_code=93');
    const region = await panel();
    fireEvent.click(within(region).getByRole('button', { name: 'Kembali ke nasional' }));
    expect(url()).not.toContain('province_code');
    const after = await panel();
    expect(
      within(after).queryByRole('button', { name: 'Kembali ke nasional' }),
    ).not.toBeInTheDocument();
  });

  it('tanpa deteksi: state kosong (AC-06.4)', async () => {
    server.use(
      http.get('*/api/v1/provinces/ranking', () =>
        HttpResponse.json({
          ...ranking,
          items: [],
          truncated: false,
          provinces_with_detections: 0,
        }),
      ),
    );
    renderDashboard();
    const region = await panel();
    expect(
      within(region).getByText('Tidak ada deteksi hotspot untuk filter ini.'),
    ).toBeInTheDocument();
    expect(within(region).queryByRole('list')).not.toBeInTheDocument();
  });

  it('terpotong: "Tampilkan semua" meminta limit sebesar batas ranking dari getMeta', async () => {
    const limits: (string | null)[] = [];
    server.use(
      http.get('*/api/v1/provinces/ranking', ({ request }) => {
        limits.push(new URL(request.url).searchParams.get('limit'));
        return HttpResponse.json(ranking);
      }),
    );
    renderDashboard();
    const region = await panel();
    fireEvent.click(within(region).getByRole('button', { name: /Tampilkan semua provinsi/ }));
    await waitFor(() => expect(limits).toHaveLength(2));
    expect(limits).toEqual([null, '38']);
  });

  it('galat: pesan dan Coba lagi; panel lain tetap tampil', async () => {
    server.use(http.get('*/api/v1/provinces/ranking', () => HttpResponse.error(), { once: true }));
    renderDashboard();
    const region = await panel();
    expect(await within(region).findByRole('alert')).toHaveTextContent(
      'Tidak dapat menghubungi server.',
    );
    expect(await screen.findByRole('region', { name: 'Ringkasan' })).toBeInTheDocument();
    fireEvent.click(within(region).getByRole('button', { name: 'Coba lagi' }));
    const retried = await panel();
    expect(await within(retried).findByRole('list')).toBeInTheDocument();
  });

  it('tidak memakai kata "kebakaran" (FR-G1)', async () => {
    const { container } = renderDashboard();
    await panel();
    expect((container.textContent ?? '').replace(DISCLAIMER, '').toLowerCase()).not.toContain(
      'kebakaran',
    );
  });
});
