import { NavLink, Outlet, useLocation } from 'react-router-dom';
import FilterBar from '../filters/FilterBar';
import FilterProvider from '../filters/FilterProvider';
import { useFilters } from '../filters/filter-context';
import FreshnessIndicator from '../features/status/FreshnessIndicator';
import MetaGate from '../meta/MetaGate';
import MetaProvider from '../meta/MetaProvider';
import SiteFooter from './SiteFooter';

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

/** Kerangka halaman: SH-1 header + navigasi, SH-2 filter (Dashboard dan Perbandingan), SH-6 notice. */
export default function Layout() {
  const { pathname } = useLocation();
  const compare = pathname === '/bandingkan';
  const hasFilters = pathname !== '/status';

  return (
    <div className="app">
      <header className="app__header">
        <div className="brand">
          <h1>SIGAPI</h1>
          <p className="brand__tagline">Sistem Informasi Geospasial Titip API</p>
        </div>
        <nav aria-label="Halaman">
          <NavLink to="/" end>
            Dashboard
          </NavLink>
          <NavLink to="/bandingkan">Bandingkan</NavLink>
          <NavLink to="/status">Status</NavLink>
        </nav>
      </header>
      <MetaProvider>
        <FreshnessIndicator />
        {hasFilters ? (
          <MetaGate>
            <FilterProvider singleSatellite={compare}>
              <div className="app__body app__body--with-filters">
                <div className="app__sidebar">
                  <FilterBar singleSatellite={compare} />
                </div>
                <div className="app__main">
                  <FilterNotices />
                  <main className="app__content">
                    <Outlet />
                  </main>
                </div>
              </div>
            </FilterProvider>
          </MetaGate>
        ) : (
          <div className="app__body">
            <div className="app__main">
              <main className="app__content">
                <Outlet />
              </main>
            </div>
          </div>
        )}
        <SiteFooter />
      </MetaProvider>
    </div>
  );
}
