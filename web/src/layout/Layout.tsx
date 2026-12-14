import { useEffect, useRef } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import CompareNote from '../features/compare/CompareNote';
import FilterBar from '../filters/FilterBar';
import FilterProvider from '../filters/FilterProvider';
import { useFilters } from '../filters/filter-context';
import FreshnessIndicator from '../features/status/FreshnessIndicator';
import MetaGate from '../meta/MetaGate';
import MetaProvider from '../meta/MetaProvider';
import SiteFooter from './SiteFooter';

const MAIN_ID = 'konten';

/** Judul dokumen per rute (dibacakan pembaca layar saat berpindah halaman). */
const PAGE_TITLES: Record<string, string> = {
  '/': 'Dashboard',
  '/bandingkan': 'Perbandingan periode',
  '/status': 'Status pipeline',
};

/**
 * Aksesibilitas navigasi: judul dokumen mengikuti halaman, dan setelah berpindah halaman fokus
 * dipindah ke area isi (bukan saat pemuatan pertama) supaya pengguna keyboard dan pembaca layar
 * tidak tertinggal di tautan navigasi.
 */
function useRouteAnnouncement(pathname: string) {
  const previous = useRef<string | null>(null);
  useEffect(() => {
    document.title = `${PAGE_TITLES[pathname] ?? PAGE_TITLES['/']} — SIGAPI`;
    if (previous.current !== null && previous.current !== pathname) {
      document.getElementById(MAIN_ID)?.focus({ preventScroll: true });
    }
    previous.current = pathname;
  }, [pathname]);
}

/** Tautan "lewati navigasi": terlihat hanya saat difokus, pertama di urutan Tab. */
function SkipLink() {
  return (
    <a
      className="skip-link"
      href={`#${MAIN_ID}`}
      onClick={(event) => {
        event.preventDefault();
        document.getElementById(MAIN_ID)?.focus();
      }}
    >
      Lewati ke konten
    </a>
  );
}

function Content() {
  return (
    <main id={MAIN_ID} className="app__content" tabIndex={-1}>
      <Outlet />
    </main>
  );
}

/** SH-6: pemberitahuan UI (nilai URL tidak valid). `notices[]` dari API ditambahkan oleh panel. */
function FilterNotices() {
  const { notices } = useFilters();
  if (notices.length === 0) return null;
  return (
    <ul role="status" className="notices">
      {notices.map((message) => (
        <li key={message}>{message}</li>
      ))}
    </ul>
  );
}

/** Judul dan kalimat pengantar halaman yang memakai filter (Status membuatnya sendiri). */
const HEROES: Record<string, { title: string; lead: string }> = {
  '/': {
    title: 'Dashboard deteksi hotspot',
    lead: 'Pantau jumlah deteksi hotspot dari satelit VIIRS di seluruh provinsi. Semua angka mengikuti filter di bawah.',
  },
  '/bandingkan': {
    title: 'Bandingkan dua periode',
    lead: 'Bandingkan jumlah deteksi hotspot antara dua rentang waktu dengan satelit dan batas wilayah yang sama.',
  },
};

function Hero({ pathname }: { pathname: string }) {
  const hero = HEROES[pathname] ?? HEROES['/'];
  return (
    <div className="hero">
      <h2 id="page-title">{hero.title}</h2>
      <p className="page__lead">{hero.lead}</p>
    </div>
  );
}

/** Kerangka halaman: SH-1 header + navigasi, SH-2 filter (Dashboard dan Perbandingan), SH-3 kesegaran, SH-6 notice. */
export default function Layout() {
  const { pathname } = useLocation();
  const compare = pathname === '/bandingkan';
  const hasFilters = pathname !== '/status';
  useRouteAnnouncement(pathname);

  return (
    <div className="app">
      <SkipLink />
      <header className="app__header">
        <div className="brand">
          <span className="brand__mark" aria-hidden="true">
            <svg width="18" height="18" viewBox="0 0 24 24" fill="#fff">
              <path d="M12 2c1 4 5 6 5 11a5 5 0 0 1-10 0c0-2 1-3 2-4 0 2 1 3 2 3 0-4-1-6 1-10z" />
            </svg>
          </span>
          <div>
            <h1>SIGAPI</h1>
            <p className="brand__tagline">Sistem Informasi Geospasial Titik Api</p>
          </div>
        </div>
        <nav aria-label="Halaman">
          <NavLink to="/" end>
            Dashboard
          </NavLink>
          <NavLink to="/bandingkan">Bandingkan periode</NavLink>
          <NavLink to="/status">Status</NavLink>
        </nav>
      </header>
      <MetaProvider>
        {hasFilters ? (
          <div className="app__body">
            <Hero pathname={pathname} />
            <FreshnessIndicator />
            <MetaGate>
              <FilterProvider singleSatellite={compare}>
                <FilterBar singleSatellite={compare} />
                {compare && <CompareNote />}
                <div className="app__main">
                  <FilterNotices />
                  <Content />
                </div>
              </FilterProvider>
            </MetaGate>
          </div>
        ) : (
          <div className="app__body">
            <div className="app__main">
              <Content />
            </div>
          </div>
        )}
        <SiteFooter />
      </MetaProvider>
    </div>
  );
}
