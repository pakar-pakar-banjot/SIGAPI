/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// `css: false` di konfigurasi Vitest mengosongkan impor CSS, jadi berkasnya dibaca langsung (Vitest berjalan dari folder `web/`).
const css = readFileSync('src/index.css', 'utf8').replace(/\r\n/g, '\n');

/**
 * Cek kontras warna (WCAG 2.x, D-P6-006). Warna dibaca dari `index.css` supaya angka di sini selalu
 * sama dengan yang tampil: teks ≥ 4,5:1, komponen antarmuka dan indikator fokus ≥ 3:1.
 */

const tokens: Record<string, string> = {};
for (const match of css.matchAll(/--([a-z-]+):\s*(#[0-9a-fA-F]{3,6})\s*;/g)) {
  tokens[match[1]] = match[2];
}

function resolve(value: string): string {
  const variable = /^var\(--([a-z-]+)\)$/.exec(value.trim());
  const hex = variable ? tokens[variable[1]] : value.trim();
  if (!hex || !hex.startsWith('#')) throw new Error(`Bukan warna heksa: ${value}`);
  return hex;
}

/** Nilai satu properti dari blok aturan dengan selektor persis `selector`. */
function declaration(selector: string, property: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const block = new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`).exec(css);
  if (!block) throw new Error(`Aturan tidak ditemukan: ${selector}`);
  const found = new RegExp(`(?:^|;|\\s)${property}:\\s*([^;]+);`).exec(block[1]);
  if (!found) throw new Error(`Properti ${property} tidak ada di ${selector}`);
  return found[1];
}

function luminance(hex: string): number {
  const full = hex.length === 4 ? `#${[...hex.slice(1)].map((c) => c + c).join('')}` : hex;
  const [r, g, b] = [1, 3, 5].map((i) => {
    const channel = parseInt(full.slice(i, i + 2), 16) / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function ratio(foreground: string, background: string): number {
  const [light, dark] = [luminance(resolve(foreground)), luminance(resolve(background))].sort(
    (a, b) => b - a,
  );
  return (light + 0.05) / (dark + 0.05);
}

const WHITE = '#ffffff';
/** Putih 90% di atas bagian pita paling gelap (#2e0d06): 0,9×255 + 0,1×kanal. Kasus terburuk teks gelap. */
const GLASS_ON_BAND = '#eae7e6';

type Pair = [label: string, foreground: string, background: string, minimum: number];

const TEXT = 4.5;
const UI = 3;

const pairs: Pair[] = [
  // teks isi
  ['teks di latar halaman', 'var(--text)', 'var(--bg)', TEXT],
  ['teks di kartu', 'var(--text)', 'var(--surface)', TEXT],
  ['teks redup di latar halaman', 'var(--text-muted)', 'var(--bg)', TEXT],
  ['teks redup di kartu', 'var(--text-muted)', 'var(--surface)', TEXT],
  ['teks redup di latar lembut', 'var(--text-muted)', 'var(--bg-soft)', TEXT],
  ['teks redup di latar aksen lembut', 'var(--text-muted)', 'var(--accent-soft)', TEXT],
  ['teks redup di latar pemberitahuan', 'var(--text-muted)', 'var(--accent-wash)', TEXT],
  ['tautan di kartu', 'var(--accent)', 'var(--surface)', TEXT],
  ['tautan di latar halaman', 'var(--accent)', 'var(--bg)', TEXT],
  ['judul panel', 'var(--accent-deep)', 'var(--surface)', TEXT],
  ['tombol (teks) di putih', 'var(--accent-strong)', WHITE, TEXT],
  ['tombol (teks) saat disorot', 'var(--accent-strong)', 'var(--accent-soft)', TEXT],
  ['pesan galat (teks)', declaration('.state--error', 'color'), 'var(--danger-soft)', TEXT],
  ['pesan batas peta', 'var(--danger)', 'var(--surface)', TEXT],
  ['teks sumbu linimasa', declaration('.timeline__text', 'fill'), 'var(--surface)', TEXT],
  // header: logo dan menu berupa pil putih di atas gradien
  ['judul header (pil putih)', declaration('.brand h1', 'color'), WHITE, TEXT],
  ['subjudul header (pil putih)', declaration('.brand__tagline', 'color'), WHITE, TEXT],
  ['menu (pil putih)', declaration('.app__header nav a', 'color'), WHITE, TEXT],
  [
    'menu aktif',
    declaration(".app__header nav a[aria-current='page']", 'color'),
    declaration(".app__header nav a[aria-current='page']", 'background'),
    TEXT,
  ],
  // kartu kaca di atas pita gradien (paling gelap yang mungkin: putih 90% di atas #c8441a)
  ['teks redup di kartu kaca', 'var(--text-muted)', GLASS_ON_BAND, TEXT],
  ['teks di kartu kaca', 'var(--text)', GLASS_ON_BAND, TEXT],
  // kartu pertama KPI: dasar paling terang #a8360a ditambah cahaya 18% (#ff9c60) = #b84819
  ['kartu pertama KPI (putih di gradien)', WHITE, '#b84819', TEXT],
  ['judul halaman di pita', WHITE, '#c8441a', TEXT],
  ['kalimat pengantar di pita', WHITE, '#c8441a', TEXT],
  // layar sempit: judul dan pengantar jatuh di latar netral (di luar pita)
  ['judul halaman di layar sempit', declaration('.page > h2', 'color'), 'var(--bg)', TEXT],
  [
    'pengantar di layar sempit',
    declaration('.page > .page__lead,\n.overview > .page__lead', 'color'),
    'var(--bg)',
    TEXT,
  ],
  // footer (kartu kaca)
  ['teks footer', declaration('.site-footer', 'color'), 'var(--surface)', TEXT],
  ['tautan footer', declaration('.site-footer a', 'color'), 'var(--surface)', TEXT],
  // kesegaran
  ['nama satelit', WHITE, declaration('.freshness__name', 'background'), TEXT],
  ...['ok', 'warn', 'stale', 'archive', 'none'].map<Pair>((variant) => [
    `lencana ${variant}`,
    declaration(`.freshness__badge--${variant}`, 'color'),
    declaration(`.freshness__badge--${variant}`, 'background'),
    TEXT,
  ]),
  ['waktu data terbaru', declaration('.freshness__time', 'color'), 'var(--bg-soft)', TEXT],
  // komponen antarmuka dan fokus (non-teks, 3:1)
  ['batas kolom isian di putih', declaration("input[type='date'],\nselect", 'border'), WHITE, UI],
  ['cincin fokus di kartu', 'var(--focus)', 'var(--surface)', UI],
  ['cincin fokus di latar halaman', 'var(--focus)', 'var(--bg)', UI],
  ['batang linimasa di kartu', declaration('.timeline__bar', 'fill'), 'var(--surface)', UI],
];

describe('kontras warna (WCAG 2.x)', () => {
  it.each(pairs)('%s ≥ batas', (label, foreground, background, minimum) => {
    const border = /#[0-9a-fA-F]{3,6}|var\(--[a-z-]+\)/.exec(foreground)?.[0] ?? foreground;
    const value = ratio(border, background);
    expect(value, `${label}: ${value.toFixed(2)}:1 (butuh ${minimum}:1)`).toBeGreaterThanOrEqual(
      minimum,
    );
  });
});
