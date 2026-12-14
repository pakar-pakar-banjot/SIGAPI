import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from './App';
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

const FOCUSABLE = 'a[href], button, input, select, textarea, [tabindex]:not([tabindex="-1"])';

describe('aksesibilitas dasar (D-P6-006)', () => {
  it('tautan "Lewati ke konten" adalah yang pertama di urutan Tab dan memindahkan fokus ke isi', async () => {
    renderApp('/');
    await screen.findByRole('form', { name: 'Filter' });

    const first = document.querySelector<HTMLElement>(FOCUSABLE);
    expect(first).toHaveTextContent('Lewati ke konten');

    fireEvent.click(screen.getByRole('link', { name: 'Lewati ke konten' }));
    expect(screen.getByRole('main')).toHaveFocus();
  });

  it('judul dokumen mengikuti halaman', async () => {
    renderApp('/status');
    await screen.findByRole('heading', { name: 'Status pipeline' });
    expect(document.title).toBe('Status pipeline — SIGAPI');

    fireEvent.click(screen.getByRole('link', { name: 'Dashboard' }));
    await screen.findByRole('form', { name: 'Filter' });
    expect(document.title).toBe('Dashboard — SIGAPI');

    fireEvent.click(screen.getByRole('link', { name: 'Bandingkan periode' }));
    await screen.findByRole('heading', { name: 'Bandingkan dua periode' });
    expect(document.title).toBe('Perbandingan periode — SIGAPI');
  });

  it('fokus pindah ke area isi setelah berpindah halaman, bukan saat pemuatan pertama', async () => {
    renderApp('/');
    await screen.findByRole('form', { name: 'Filter' });
    expect(document.body).toHaveFocus();

    fireEvent.click(screen.getByRole('link', { name: 'Status' }));
    await screen.findByRole('heading', { name: 'Status pipeline' });
    await waitFor(() => expect(screen.getByRole('main')).toHaveFocus());
  });

  it('urutan panel di DOM (urutan Tab) sama dengan urutan visual Dashboard', async () => {
    renderApp('/?province_code=93');
    await screen.findByRole('form', { name: 'Filter' });
    const names = [
      'Ringkasan',
      'Linimasa deteksi hotspot',
      'Peringkat provinsi',
      'Peta deteksi hotspot',
    ];
    await Promise.all(names.map((name) => screen.findByRole('region', { name })));

    const inDomOrder = screen
      .getAllByRole('region')
      .map((region) => region.getAttribute('aria-label') ?? '')
      .filter((label) => names.includes(label));
    expect(inDomOrder).toEqual(names);
  });

  it('landmark lengkap: header, navigasi, satu main, dan footer; tepat satu judul level 1', async () => {
    renderApp('/');
    await screen.findByRole('form', { name: 'Filter' });

    expect(screen.getByRole('banner')).toBeInTheDocument();
    expect(screen.getByRole('navigation', { name: 'Halaman' })).toBeInTheDocument();
    expect(screen.getAllByRole('main')).toHaveLength(1);
    expect(screen.getByRole('contentinfo')).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
  });

  it('setiap kontrol interaktif punya nama yang dapat diakses', async () => {
    renderApp('/?province_code=93');
    const form = await screen.findByRole('form', { name: 'Filter' });
    await screen.findByRole('region', { name: 'Peringkat provinsi' });

    const controls = ['button', 'link', 'combobox', 'checkbox', 'radio'] as const;
    for (const role of controls) {
      for (const element of screen.getAllByRole(role)) {
        expect(element, `${role}: ${element.outerHTML.slice(0, 80)}`).toHaveAccessibleName();
      }
    }
    // Kolom tanggal tidak punya role di ARIA: diperiksa lewat label.
    expect(within(form).getByLabelText('Dari')).toBeInTheDocument();
    expect(within(form).getByLabelText('Sampai')).toBeInTheDocument();
  });

  it('grafik linimasa dapat diakses: gambar bernama dengan judul tiap periode', async () => {
    renderApp('/');
    const panel = await screen.findByRole('region', { name: 'Linimasa deteksi hotspot' });
    const chart = await within(panel).findByRole('img');
    expect(chart).toHaveAccessibleName(/Linimasa deteksi hotspot, \d+ periode/);
    expect(chart.querySelectorAll('title').length).toBeGreaterThan(0);
  });

  it.each(['/', '/bandingkan', '/status'])(
    'halaman %s: semua kontrol punya nama aksesibel dan hierarki heading tidak melompat (D-P7-002)',
    async (route) => {
      renderApp(route);
      if (route === '/') await screen.findByRole('region', { name: 'Peringkat provinsi' });
      else if (route === '/bandingkan') await screen.findByRole('region', { name: 'Periode A' });
      else await screen.findByRole('heading', { name: 'Status pipeline' });

      expect(screen.getByRole('banner')).toBeInTheDocument();
      expect(screen.getAllByRole('main')).toHaveLength(1);
      expect(screen.getByRole('contentinfo')).toBeInTheDocument();

      const controls = ['button', 'link', 'combobox', 'checkbox', 'radio'] as const;
      for (const role of controls) {
        for (const element of screen.queryAllByRole(role)) {
          expect(
            element,
            `${route} ${role}: ${element.outerHTML.slice(0, 80)}`,
          ).toHaveAccessibleName();
        }
      }

      // Hierarki heading: h1 ada tepat 1, dan level heading tidak pernah melompat > 1 (mis. h2 → h4).
      const levels = Array.from(document.querySelectorAll('h1, h2, h3, h4, h5, h6')).map((el) =>
        Number(el.tagName[1]),
      );
      expect(levels.filter((l) => l === 1)).toHaveLength(1);
      for (let i = 1; i < levels.length; i++) {
        expect(
          levels[i] - levels[i - 1],
          `heading jump di ${route}: ${levels.join('→')}`,
        ).toBeLessThanOrEqual(1);
      }

      // Tautan eksternal target="_blank" memberi tahu pembaca layar bahwa tautan membuka tab baru.
      const external = screen.getByRole('link', { name: /Info NASA FIRMS/ });
      expect(external).toHaveAttribute('target', '_blank');
      expect(external).toHaveAttribute('rel', 'noopener noreferrer');
      expect(external).toHaveAccessibleName(/buka di tab baru/i);
    },
  );
});
