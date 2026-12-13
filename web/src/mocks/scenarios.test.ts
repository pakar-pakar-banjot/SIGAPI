import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { operations } from './contract';
import { isScenario, SCENARIOS, scenarioHandlers, type Scenario } from './scenarios';

const server = setupServer();
beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

const BASE = 'http://localhost';
const ERROR_CODES: Record<Scenario, string> = {
  unavailable: 'SERVICE_UNAVAILABLE',
  'rate-limited': 'RATE_LIMITED',
  internal: 'INTERNAL_ERROR',
};

describe('skenario galat mock (D-P6-006)', () => {
  it.each(Object.keys(SCENARIOS) as Scenario[])(
    '%s: setiap operasi /api/v1 menjawab galat contoh dari kontrak',
    async (scenario) => {
      server.use(...scenarioHandlers(scenario));
      const paths = operations
        .filter((op) => op.path.startsWith('/api/v1/'))
        .map((op) => op.path.replace('{code}', '11'));
      expect(paths.length).toBeGreaterThan(5);

      for (const path of paths) {
        const response = await fetch(`${BASE}${path}`);
        expect(response.status, path).toBe(SCENARIOS[scenario]);
        const body = (await response.json()) as { error: { code: string; request_id: string } };
        expect(body.error.code, path).toBe(ERROR_CODES[scenario]);
        expect(body.error.request_id, path).toBeTruthy();
      }
    },
  );

  it('`only` membatasi operasi yang digagalkan', async () => {
    server.use(...scenarioHandlers('unavailable', ['getTimeline']));
    expect(scenarioHandlers('unavailable', ['getTimeline'])).toHaveLength(1);
    const response = await fetch(`${BASE}/api/v1/timeline`);
    expect(response.status).toBe(503);
  });

  it('isScenario hanya menerima nama skenario yang ada', () => {
    expect(isScenario('unavailable')).toBe(true);
    expect(isScenario('rate-limited')).toBe(true);
    expect(isScenario('internal')).toBe(true);
    expect(isScenario('toString')).toBe(false);
    expect(isScenario(undefined)).toBe(false);
  });
});
