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

    fireEvent.click(screen.getByRole('link', { name: 'Bandingkan' }));
    await screen.findByRole('heading', { name: 'Perbandingan periode' });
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
      'Peta deteksi hotspot',
      'Peringkat provinsi',
      'Linimasa deteksi hotspot',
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
});
