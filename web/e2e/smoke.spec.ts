import { expect, test, type Locator, type Page } from '@playwright/test';

/**
 * Alur utama dashboard di browser sungguhan (D-P7-001): ringkasan → peringkat → peta → filter.
 * Tanggal dipatok di URL supaya hasilnya tidak bergantung pada hari menjalankan. Angka tertentu
 * (10 deteksi, Papua Selatan 5) berasal dari contoh `openapi.yaml` yang dipakai mock; pada mode
 * stack nyata (`E2E_BASE_URL`) hanya struktur dan perilaku yang dicek.
 */
const MOCK = !process.env.E2E_BASE_URL;
// Rentang bawaan (7 hari) cocok dengan mock maupun keyspace `nusafire_demo`. Pada stack nyata lain,
// isi `E2E_DATE_FROM`/`E2E_DATE_TO` (disarankan ≤ 7 hari, agar sejalan dengan sub-rentang peta) di
// dalam `data_range` API (tanggal di luar rentang itu diganti nilai bawaan oleh UI).
const FROM = process.env.E2E_DATE_FROM ?? '2026-08-01';
const TO = process.env.E2E_DATE_TO ?? '2026-08-07';
const RANGE = `date_from=${FROM}&date_to=${TO}`;
/** Tanggal di dalam rentang, dua hari setelah awal (atau akhir bila rentang lebih pendek). */
const INSIDE = new Date(
  Math.min(Date.parse(`${FROM}T00:00:00Z`) + 2 * 86_400_000, Date.parse(`${TO}T00:00:00Z`)),
)
  .toISOString()
  .slice(0, 10);

/** Membuka dropdown bar filter lewat ringkasannya (membuka satu menu menutup yang lain). */
async function openMenu(filter: Locator, label: string) {
  const summary = filter.locator('.fb-menu > summary', { hasText: new RegExp(`^\\s*${label}`) });
  const menu = summary.locator('xpath=..');
  if ((await menu.getAttribute('open')) === null) await summary.click();
  await expect(menu).toHaveAttribute('open', '');
}

/** Galat konsol atau permintaan API gagal selama satu tes dianggap kegagalan. */
function watchProblems(page: Page): string[] {
  const problems: string[] = [];
  page.on('pageerror', (error) => problems.push(`pageerror: ${error.message}`));
  page.on('console', (message) => {
    if (message.type() === 'error') problems.push(`console: ${message.text()}`);
  });
  page.on('response', (response) => {
    if (response.url().includes('/api/v1/') && response.status() >= 400) {
      problems.push(`${response.status()} ${response.url()}`);
    }
  });
  return problems;
}

test.describe('dashboard', () => {
  test('ringkasan, peringkat, peta, linimasa, dan histogram FRP tampil', async ({ page }) => {
    const problems = watchProblems(page);
    await page.goto(`/?${RANGE}`);

    await expect(page).toHaveTitle('Dashboard — SIGAPI');
    const summary = page.getByRole('region', { name: 'Ringkasan' });
    await expect(summary.getByText('Total deteksi hotspot')).toBeVisible();
    if (MOCK) await expect(summary.getByText('10', { exact: true })).toBeVisible();

    const ranking = page.getByRole('region', { name: 'Peringkat provinsi' });
    await expect(ranking.getByRole('button').first()).toBeVisible();
    if (MOCK) await expect(ranking.getByRole('button', { name: 'Papua Selatan' })).toBeVisible();

    // Tampilan nasional: peta tanpa titik, hanya ajakan memilih provinsi (O-UI-3).
    await expect(
      page.getByRole('region', { name: 'Peta deteksi hotspot' }).getByText(/Pilih provinsi/),
    ).toBeVisible();

    await expect(page.getByRole('img', { name: /Linimasa deteksi hotspot/ })).toBeVisible();
    await expect(
      page.getByRole('region', { name: 'Distribusi FRP' }).getByRole('table'),
    ).toBeVisible();
    await expect(page.getByRole('contentinfo', { name: 'Disclaimer dan atribusi' })).toBeVisible();

    expect(problems).toEqual([]);
  });

  test('memilih provinsi dari peringkat mengisi filter dan memuat titik di peta', async ({
    page,
  }) => {
    const problems = watchProblems(page);
    await page.goto(`/?${RANGE}`);

    const ranking = page.getByRole('region', { name: 'Peringkat provinsi' });
    const first = ranking.getByRole('button').first();
    const detectionsResponse = page.waitForResponse(
      (res) => res.url().includes('/api/v1/detections') && res.request().method() === 'GET',
    );
    await first.click();

    await expect(page).toHaveURL(/province_code=\d+/);
    const res = await detectionsResponse;
    expect(res.status()).toBe(200);
    const payload = (await res.json()) as { features?: unknown[] };
    expect(Array.isArray(payload.features) && payload.features.length > 0).toBe(true);

    const map = page.getByRole('region', { name: 'Peta deteksi hotspot' });
    await expect(map).toHaveAttribute('aria-busy', 'false');
    await expect(map.getByText(/Pilih provinsi/)).toBeHidden();
    await expect(map.getByText(/Tidak ada deteksi hotspot/)).toBeHidden();
    await expect(map.getByRole('alert')).toHaveCount(0);
    await expect(map.locator('.leaflet-container')).toBeVisible();
    await expect(
      map.locator('.leaflet-overlay-pane canvas, .leaflet-overlay-pane svg').first(),
    ).toBeVisible();
    // Contoh openapi.yaml (mock) memakai truncated=true; stack nyata bisa tidak terpotong.
    if (MOCK) await expect(map.getByText(/deteksi hotspot\./).first()).toBeVisible();
    await expect(ranking.locator('[aria-current="true"]')).toHaveCount(1);

    await ranking.getByRole('button', { name: 'Kembali ke nasional' }).click();
    await expect(page).not.toHaveURL(/province_code/);
    await expect(map.getByText(/Pilih provinsi/)).toBeVisible();

    expect(problems).toEqual([]);
  });
});

test.describe('filter', () => {
  test('mengganti satelit, confidence, dan tanggal memperbarui URL; Atur ulang memulihkan', async ({
    page,
  }) => {
    const problems = watchProblems(page);
    await page.goto(`/?${RANGE}`);
    const filter = page.getByRole('form', { name: 'Filter' });

    // Kontrol dikendalikan React: klik lalu tunggu statusnya (check() memeriksa seketika).
    // Satelit, confidence, dan tanggal ada di dropdown: buka dulu lewat ringkasannya.
    await openMenu(filter, 'Satelit');
    await filter.getByLabel('NOAA-21').click();
    await expect(filter.getByLabel('NOAA-21')).toBeChecked();
    await expect(page).toHaveURL(/satellite=N21/);

    await openMenu(filter, 'Confidence');
    await filter.getByLabel('low').click();
    await expect(filter.getByLabel('low')).not.toBeChecked();
    await expect(page).toHaveURL(/confidence=n%2Ch|confidence=n,h/);

    await openMenu(filter, 'Rentang tanggal');
    await filter.getByLabel('Dari').fill(INSIDE);
    await expect(page).toHaveURL(new RegExp(`date_from=${INSIDE}`));

    await filter.getByRole('button', { name: 'Atur ulang' }).click();
    await expect(page).not.toHaveURL(/satellite=N21/);
    await expect(filter.getByLabel('low')).toBeChecked();

    expect(problems).toEqual([]);
  });

  test('tautan dengan filter yang sama memberi tampilan yang sama (AC-G6.2)', async ({ page }) => {
    const problems = watchProblems(page);
    await page.goto(`/?${RANGE}&satellite=N21&confidence=h`);
    const filter = page.getByRole('form', { name: 'Filter' });
    await openMenu(filter, 'Satelit');
    await expect(filter.getByLabel('NOAA-21')).toBeChecked();
    await openMenu(filter, 'Confidence');
    await expect(filter.getByLabel('high')).toBeChecked();
    await expect(filter.getByLabel('low')).not.toBeChecked();
    await openMenu(filter, 'Rentang tanggal');
    await expect(filter.getByLabel('Dari')).toHaveValue(FROM);
    const summary = page.getByRole('region', { name: 'Ringkasan' });
    await expect(summary.getByText('Total deteksi hotspot')).toBeVisible();
    await expect(summary.getByRole('alert')).toHaveCount(0);

    expect(problems).toEqual([]);
  });
});

test.describe('halaman lain', () => {
  test('navigasi ke Bandingkan memuat dua periode dengan catatan metodologi', async ({ page }) => {
    const problems = watchProblems(page);
    await page.goto(`/?${RANGE}`);
    await page
      .getByRole('navigation', { name: 'Halaman' })
      .getByRole('link', { name: 'Bandingkan periode' })
      .click();

    await expect(page).toHaveURL(/\/bandingkan/);
    await expect(page.getByRole('heading', { name: 'Bandingkan dua periode' })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Periode A' })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Periode B' })).toBeVisible();
    await expect(page.getByRole('region', { name: 'Catatan metodologi' })).toBeVisible();
    // Perbandingan lintas sensor tidak tersedia (AC-07.2).
    await expect(page.getByRole('form', { name: 'Filter' }).getByLabel('Keduanya')).toHaveCount(0);

    expect(problems).toEqual([]);
  });

  test('halaman Status menampilkan kesegaran dan run terbaru tanpa filter global', async ({
    page,
  }) => {
    const problems = watchProblems(page);
    await page.goto('/status');

    await expect(page.getByRole('heading', { name: 'Status pipeline' })).toBeVisible();
    await expect(page.getByRole('table').first()).toBeVisible();
    await expect(page.getByRole('form', { name: 'Filter' })).toHaveCount(0);

    expect(problems).toEqual([]);
  });
});

/**
 * Regresi D-P7-003: pada layar ponsel halaman tidak boleh meluap ke samping. Menu navigasi pernah
 * 366 px di layar 360 px (seluruh halaman), dan teks tersembunyi di tabel Status melebarkan
 * halaman sampai 651 px. Lebar yang diuji: ponsel kecil, ponsel umum, dan tablet.
 */
test.describe('tata letak responsif', () => {
  for (const width of [320, 360, 390, 768]) {
    for (const [name, url] of [
      ['Dashboard', `/?${RANGE}`],
      ['Bandingkan', '/bandingkan'],
      ['Status', '/status'],
    ]) {
      test(`${name} tidak meluap ke samping pada lebar ${width}px`, async ({ page }) => {
        const problems = watchProblems(page);
        await page.setViewportSize({ width, height: 800 });
        await page.goto(url);
        await expect(page.getByRole('heading', { level: 1, name: 'SIGAPI' })).toBeVisible();
        await expect(page.getByRole('contentinfo')).toBeVisible();
        await page.waitForLoadState('networkidle');

        const overflow = await page
          .locator('html')
          .evaluate((root) => root.scrollWidth - root.clientWidth);
        expect(overflow, `${name} @${width}px meluap ${overflow}px`).toBeLessThanOrEqual(0);
        expect(problems).toEqual([]);
      });
    }
  }
});
