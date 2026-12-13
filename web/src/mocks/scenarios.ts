import { http, HttpResponse, type HttpHandler } from 'msw';
import { examplesFor, operations } from './contract';

/**
 * Skenario galat untuk mock (D-P6-006). Isinya selalu contoh respons galat dari `openapi.yaml`
 * (429 RateLimited, 500 InternalError, 503 ServiceUnavailable), tidak ada data karangan.
 */
export const SCENARIOS = {
  unavailable: 503,
  'rate-limited': 429,
  internal: 500,
} as const;

export type Scenario = keyof typeof SCENARIOS;

export function isScenario(value: unknown): value is Scenario {
  return typeof value === 'string' && Object.hasOwn(SCENARIOS, value);
}

/**
 * Handler yang menjawab operasi API dengan galat skenario. `only` (daftar `operationId`) membatasi
 * operasi yang gagal, mis. `['getTimeline']`; tanpa itu semua operasi `/api/v1/*` gagal.
 * Pasang dengan `server.use(...)` (test) atau `worker.use(...)` (browser, lihat `enable.ts`).
 */
export function scenarioHandlers(scenario: Scenario, only?: readonly string[]): HttpHandler[] {
  const status = SCENARIOS[scenario];
  return operations
    .filter((op) => op.path.startsWith('/api/v1/'))
    .filter((op) => !only || only.includes(op.operationId))
    .filter((op) => examplesFor(op, status).length > 0)
    .map((op) =>
      http.get(`*${op.mswPath}`, () => {
        const example = examplesFor(op, status)[0];
        return HttpResponse.json(example.body as Record<string, unknown>, {
          status,
          headers: { 'Content-Type': example.contentType },
        });
      }),
    );
}
