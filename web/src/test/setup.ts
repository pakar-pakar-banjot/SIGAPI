import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { afterEach } from 'vitest';

// findBy*/waitFor menunggu 1 detik secara bawaan; di mesin lambat atau CI yang padat itu terlalu pendek.
configure({ asyncUtilTimeout: 5000 });

afterEach(() => {
  cleanup();
});
