/// <reference types="node" />
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from './App';
import {
  ATTRIBUTION_BASEMAP,
  ATTRIBUTION_FIRMS,
  DISCLAIMER,
  LATENCY_NOTE,
} from './features/status/texts';
import { server } from './mocks/server';

/**
 * Review terminologi ilmiah (D-P7-002, FR-G1, FR-G5, charter §3). Dua lapis:
 *  1. semua sumber UI (selain tes dan mock) tidak memuat istilah terlarang;
 *  2. teks yang benar-benar tampil di tiga halaman (termasuk aria-label dan title) juga bersih.
 * Pengecualian hanya dua kalimat tetap yang disetujui tim: `DISCLAIMER` (HD-25, menyangkal
 * "konfirmasi kebakaran") dan `LATENCY_NOTE` (menyangkal klaim real-time).
 */
const FORBIDDEN: [label: string, pattern: RegExp][] = [
  ['"kebakaran" (selalu "deteksi hotspot")', /kebakaran/i],
  ['"terbakar" / luas terbakar', /terbakar/i],
  ['"karhutla"', /karhutla/i],
  ['prediksi', /prediksi|memprediksi/i],
  ['penyebab kejadian', /penyebab/i],
  ['tanggap darurat', /darurat/i],
  ['"intensitas" (FRP bukan intensitas kebakaran)', /intensitas/i],
  ['klaim real-time', /real-?time/i],
  // Kalimat yang menyangkal ("(NOAA-20 vs NOAA-21) tidak tersedia", wireframe 02) diizinkan.
  [
    'perbandingan lintas sensor yang ditawarkan',
    /(NOAA-20|NOAA-21)\s+(vs|versus)\s+(NOAA-20|NOAA-21)(?!\)\s+tidak\s+tersedia)/i,
  ],
];
const ALLOWED_SENTENCES = [DISCLAIMER, LATENCY_NOTE];

function withoutAllowed(text: string): string {
  return ALLOWED_SENTENCES.reduce((rest, sentence) => rest.split(sentence).join(''), text);
}

function violations(text: string): string[] {
  const rest = withoutAllowed(text);
  return FORBIDDEN.filter(([, pattern]) => pattern.test(rest)).map(([label]) => label);
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) {
      return ['test', 'mocks'].includes(entry.name) ? [] : sourceFiles(path);
    }
    return /\.(ts|tsx)$/.test(entry.name) && !/\.test\.tsx?$/.test(entry.name) ? [path] : [];
  });
}

/** Buang komentar: kode boleh menjelaskan larangan, yang dicek hanya teks yang bisa tampil. */
function withoutComments(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
}

describe('terminologi di sumber UI (FR-G1)', () => {
  const files = sourceFiles('src');

  it('memindai berkas sumber (bukan daftar kosong)', () => {
    expect(files.length).toBeGreaterThan(20);
  });

  it.each(files)('%s tidak memuat istilah terlarang', (file) => {
    const found = violations(withoutComments(readFileSync(file, 'utf8')));
    expect(found, `${file}: ${found.join(', ')}`).toEqual([]);
  });

  it('index.html (judul dan deskripsi) juga bersih', () => {
    expect(violations(readFileSync('index.html', 'utf8'))).toEqual([]);
  });
});

beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

/** Teks tampil + atribut yang dibacakan pembaca layar atau muncul sebagai tooltip. */
function visibleStrings(root: HTMLElement): string {
  const attributes = [
    ...root.querySelectorAll('[aria-label], [title], [alt], [placeholder]'),
  ].flatMap((element) =>
    ['aria-label', 'title', 'alt', 'placeholder'].map((name) => element.getAttribute(name) ?? ''),
  );
  return [root.textContent ?? '', document.title, ...attributes].join('\n');
}

const ROUTES: [route: string, ready: string][] = [
  ['/?province_code=93', 'Total deteksi hotspot'],
  ['/bandingkan', 'Catatan metodologi'],
  ['/status', 'Run terbaru'],
];

describe('teks yang tampil dan atribusi di tiap halaman (FR-G1, FR-G5)', () => {
  it.each(ROUTES)(
    '%s: tanpa istilah terlarang dan dengan atribusi lengkap',
    async (route, ready) => {
      const { container } = render(
        <MemoryRouter initialEntries={[route]}>
          <App />
        </MemoryRouter>,
      );
      await screen.findAllByText(ready, { exact: false });
      await waitFor(() => expect(container.textContent).not.toMatch(/Memuat/));

      const found = violations(visibleStrings(container));
      expect(found, `${route}: ${found.join(', ')}`).toEqual([]);

      // FR-G5: NASA FIRMS, BIG, dan penyedia peta dasar tampil di setiap halaman.
      const footer = screen.getByRole('contentinfo', { name: 'Disclaimer dan atribusi' });
      expect(footer).toHaveTextContent(DISCLAIMER);
      expect(footer).toHaveTextContent(ATTRIBUTION_FIRMS);
      expect(footer).toHaveTextContent('Badan Informasi Geospasial (BIG)');
      expect(footer).toHaveTextContent(ATTRIBUTION_BASEMAP);
      expect(footer).toHaveTextContent(/Data terakhir dimuat: \d{4}-\d{2}-\d{2}/);
    },
    30_000,
  );
});
