import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { afterEach } from 'vitest';

// findBy*/waitFor menunggu 1 detik secara bawaan; di mesin lambat atau CI yang padat itu terlalu pendek.
// 4 detik, di bawah batas waktu test Vitest (5 detik) supaya pesan galat DOM tidak tertutup timeout umum.
configure({ asyncUtilTimeout: 4000 });

afterEach(() => {
  cleanup();
});
