import { useMetaStatus } from '../meta/meta-context';
import { formatLocal, formatUtc } from '../features/map/format';
import {
  ATTRIBUTION_BASEMAP,
  ATTRIBUTION_BIG,
  ATTRIBUTION_FIRMS,
  DISCLAIMER,
  FIRMS_URL,
} from '../features/status/texts';

/**
 * SH-4 disclaimer + waktu pembaruan data (FR-G2) dan SH-5 atribusi (FR-G5): terlihat tanpa interaksi,
 * juga saat `/meta` memuat atau gagal (hanya waktu pembaruan dan versi batas yang menunggu `Meta`).
 */
export default function SiteFooter() {
  const { state } = useMetaStatus();
  const meta = state.status === 'ready' ? state.meta : null;
  return (
    <footer className="site-footer" aria-label="Disclaimer dan atribusi">
      <div className="site-footer__col site-footer__col--wide">
        <strong>Disclaimer ilmiah</strong>
        <p>{DISCLAIMER}</p>
      </div>
      <div className="site-footer__col">
        <strong>Atribusi</strong>
        <p>
          {ATTRIBUTION_FIRMS}{' '}
          <a href={FIRMS_URL} target="_blank" rel="noopener noreferrer">
            Info NASA FIRMS
            <span className="visually-hidden"> (buka di tab baru)</span>
          </a>
          . {ATTRIBUTION_BIG}
          {meta ? ` (versi batas ${meta.boundary_version})` : ''}. {ATTRIBUTION_BASEMAP}
        </p>
        <p>
          {meta
            ? `Data terakhir dimuat: ${formatUtc(meta.data_updated_at)} / ${formatLocal(meta.data_updated_at, 'WIB')}.`
            : state.status === 'loading'
              ? 'Memuat waktu pembaruan data…'
              : 'Waktu pembaruan data tidak dapat dimuat saat ini.'}
        </p>
      </div>
    </footer>
  );
}
