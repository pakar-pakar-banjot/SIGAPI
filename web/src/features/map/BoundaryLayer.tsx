import L from 'leaflet';
import type { PathOptions } from 'leaflet';
import { useEffect } from 'react';
import { GeoJSON, useMap } from 'react-leaflet';
import type { Boundaries, BoundaryFeature } from './boundaries';

const BASE_STYLE: PathOptions = {
  color: '#78716c',
  weight: 1,
  fillOpacity: 0,
  interactive: false, // klik tetap sampai ke titik deteksi
};
const SELECTED_STYLE: PathOptions = {
  color: '#9a3412',
  weight: 2.5,
  fillColor: '#fdba74',
  fillOpacity: 0.12,
  interactive: false,
};

/** Arahkan peta ke provinsi terpilih; dilewati bila peta belum punya ukuran (mis. di test). */
function FitToProvince({
  feature,
  enabled,
}: {
  feature: BoundaryFeature | undefined;
  enabled: boolean;
}) {
  const map = useMap();
  useEffect(() => {
    if (!enabled || !feature || map.getSize().x === 0) return;
    const bounds = L.geoJSON(feature as never).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [24, 24] });
  }, [feature, enabled, map]);
  return null;
}

/** Garis batas semua provinsi; provinsi terpilih ditebalkan. Atribusinya ditulis di MapSection (FR-G5). */
export default function BoundaryLayer({
  boundaries,
  selected,
  fitToProvince = true,
}: {
  boundaries: Boundaries;
  selected: string | null;
  /** Mengarahkan ke provinsi hanya bila tidak ada titik untuk diarahi (kosong atau galat); selama memuat atau bila ada titik, DetectionLayer yang mengarahkan. */
  fitToProvince?: boolean;
}) {
  const feature = boundaries.features.find((f) => f.properties.province_code === selected);
  return (
    <>
      <GeoJSON
        key={selected ?? 'nasional'}
        data={boundaries as never}
        style={(f) =>
          (f as BoundaryFeature | undefined)?.properties.province_code === selected
            ? SELECTED_STYLE
            : BASE_STYLE
        }
      />
      <FitToProvince feature={feature} enabled={fitToProvince} />
    </>
  );
}
