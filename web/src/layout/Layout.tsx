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
        <h1>NusaFire</h1>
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
              <FilterBar singleSatellite={compare} />
              <FilterNotices />
              <main className="app__content">
                <Outlet />
              </main>
            </FilterProvider>
          </MetaGate>
        ) : (
          <main className="app__content">
            <Outlet />
          </main>
        )}
        <SiteFooter />
      </MetaProvider>
    </div>
  );
}
