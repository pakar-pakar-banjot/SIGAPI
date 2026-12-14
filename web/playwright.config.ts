import { defineConfig } from '@playwright/test';

/**
 * E2E smoke test (D-P7-001, HD-14). Dua cara menjalankan:
 *  - bawaan: Vite dev dengan API mock (`VITE_USE_MOCK=true`), deterministik dan tanpa stack;
 *  - stack nyata: `E2E_BASE_URL=http://127.0.0.1:5173 npm run e2e` (aplikasi sudah berjalan dan
 *    `VITE_API_BASE_URL` menunjuk ke API lokal). Angka khusus mock dilewati pada mode ini; isi
 *    `E2E_DATE_FROM` dan `E2E_DATE_TO` (YYYY-MM-DD) dengan rentang yang ada di data nyata.
 * Browser: Chrome yang sudah terpasang (`channel: 'chrome'`), jadi tidak ada unduhan browser.
 */
const external = process.env.E2E_BASE_URL;
const PORT = 4175;

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    baseURL: external ?? `http://127.0.0.1:${PORT}`,
    channel: process.env.E2E_BROWSER_CHANNEL ?? 'chrome',
    trace: 'retain-on-failure',
  },
  webServer: external
    ? undefined
    : {
        command: `npx vite --port ${PORT} --strictPort --host 127.0.0.1`,
        url: `http://127.0.0.1:${PORT}`,
        env: { VITE_USE_MOCK: 'true' },
        reuseExistingServer: false,
        timeout: 120_000,
      },
});
