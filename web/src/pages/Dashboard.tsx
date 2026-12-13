import FrpPanel from '../features/frp/FrpPanel';
import MapSection from '../features/map/MapSection';
import RankingPanel from '../features/ranking/RankingPanel';
import SummaryOverview from '../features/summary/SummaryOverview';

/** `/`: Dashboard. KPI dan linimasa (D-P6-002), peringkat dan drill-down (D-P6-003), peta titik (D-P6-004); status menyusul (D-P6-005). */
export default function Dashboard() {
  return (
    <section className="page page--scroll dashboard" aria-labelledby="page-dashboard">
      <h2 id="page-dashboard" className="visually-hidden">
        Dashboard
      </h2>
      <SummaryOverview>
        <MapSection />
        <RankingPanel />
      </SummaryOverview>
      <FrpPanel />
    </section>
  );
}
