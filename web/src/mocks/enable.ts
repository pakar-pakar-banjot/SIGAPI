/**
 * Menyalakan mock API hanya bila `VITE_USE_MOCK=true` (dibaca saat build/dev).
 * Tanpa flag itu, kode mock tidak ikut ke bundel produksi. Jangan set flag ini di build cloud.
 */
export const USE_MOCK = import.meta.env.VITE_USE_MOCK === 'true';

export async function enableMocking(): Promise<void> {
  if (!USE_MOCK) return;
  const { worker } = await import('./browser');
  await worker.start({ onUnhandledFrame: 'bypass' });

  const scenario = import.meta.env.VITE_MOCK_SCENARIO;
  if (scenario) {
    const { isScenario, scenarioHandlers } = await import('./scenarios');
    if (!isScenario(scenario)) {
      throw new Error(`VITE_MOCK_SCENARIO tidak dikenal: ${scenario}`);
    }
    const only = import.meta.env.VITE_MOCK_FAIL?.split(',')
      .map((id) => id.trim())
      .filter(Boolean);
    worker.use(...scenarioHandlers(scenario, only?.length ? only : undefined));
  }
}
