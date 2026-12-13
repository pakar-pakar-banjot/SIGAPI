/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** `true` menyalakan mock API (MSW) dari contoh openapi.yaml. Hanya untuk dev/test. */
  readonly VITE_USE_MOCK?: string;
  /** Alamat dasar API (mis. `http://127.0.0.1:8000`). Kosong = origin yang sama dengan halaman. */
  readonly VITE_API_BASE_URL?: string;
  /** Skenario galat untuk mock: `unavailable` (503), `rate-limited` (429), `internal` (500). Hanya dev/test. */
  readonly VITE_MOCK_SCENARIO?: string;
  /** Opsional: `operationId` yang digagalkan skenario, dipisah koma (mis. `getTimeline,getDetections`). */
  readonly VITE_MOCK_FAIL?: string;
}
