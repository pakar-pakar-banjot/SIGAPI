import react from '@vitejs/plugin-react';
import { configDefaults, defineConfig } from 'vitest/config';

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // mock API membaca kontrak di docs/03-specs/api/ (di luar root web/); izinkan hanya folder itu
    fs: { allow: ['.', '../docs/03-specs/api'] },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
    // Tes Playwright (web/e2e, D-P7-001) dijalankan `npm run e2e`, bukan oleh Vitest.
    exclude: [...configDefaults.exclude, 'e2e/**'],
    // Coverage komponen inti (D-P6-009): `npm run test:coverage`. Bukan bagian `npm test` karena lambat.
    coverage: {
      provider: 'v8',
      include: ['src/**/*.{ts,tsx}'],
      // main.tsx hanya merakit aplikasi; mocks/ dan test/ adalah alat bantu test, bukan komponen inti.
      exclude: ['src/**/*.test.{ts,tsx}', 'src/test/**', 'src/mocks/**', 'src/main.tsx'],
      reporter: ['text', 'text-summary'],
      thresholds: { statements: 90, branches: 85, functions: 90, lines: 90 },
    },
  },
});
