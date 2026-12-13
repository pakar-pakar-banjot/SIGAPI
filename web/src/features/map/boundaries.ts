import { useEffect, useState } from 'react';

/** Berkas statis hasil A-P5-009. Tidak ada di git (HD-08); diletakkan di `web/public/boundaries/`. */
export const BOUNDARIES_URL = `${import.meta.env.BASE_URL}boundaries/provinces-simplified.geojson`;

export interface BoundaryFeature {
  type: 'Feature';
  properties: { province_code: string; province_name?: string };
  geometry: { type: 'Polygon' | 'MultiPolygon'; coordinates: unknown };
}

export interface Boundaries {
  type: 'FeatureCollection';
  features: BoundaryFeature[];
  boundary_version?: string;
  attribution?: string;
}

export type BoundariesState =
  { status: 'loading' } | { status: 'ready'; data: Boundaries } | { status: 'unavailable' };

function isFeature(value: unknown): value is BoundaryFeature {
  if (typeof value !== 'object' || value === null) return false;
  const f = value as { properties?: { province_code?: unknown }; geometry?: { type?: unknown } };
  return (
    typeof f.properties?.province_code === 'string' &&
    (f.geometry?.type === 'Polygon' || f.geometry?.type === 'MultiPolygon')
  );
}

/** Memeriksa bentuk berkas; selain FeatureCollection berfitur valid dianggap tidak tersedia. */
export function parseBoundaries(value: unknown): Boundaries | null {
  if (typeof value !== 'object' || value === null) return null;
  const c = value as Partial<Boundaries>;
  if (c.type !== 'FeatureCollection' || !Array.isArray(c.features)) return null;
  if (c.features.length === 0 || !c.features.every(isFeature)) return null;
  return c as Boundaries;
}

/**
 * Memuat batas provinsi sekali. Berkas hilang, bukan JSON (mis. server dev mengembalikan index.html),
 * atau bentuknya salah → `unavailable`: peta tetap jalan tanpa garis batas.
 */
export function useBoundaries(): BoundariesState {
  const [state, setState] = useState<BoundariesState>({ status: 'loading' });
  useEffect(() => {
    const controller = new AbortController();
    fetch(BOUNDARIES_URL, { signal: controller.signal })
      .then((response) => (response.ok ? response.json() : null))
      .then((json: unknown) => {
        if (controller.signal.aborted) return;
        const data = parseBoundaries(json);
        setState(data ? { status: 'ready', data } : { status: 'unavailable' });
      })
      .catch(() => {
        if (!controller.signal.aborted) setState({ status: 'unavailable' });
      });
    return () => controller.abort();
  }, []);
  return state;
}
