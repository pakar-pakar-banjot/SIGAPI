import CompareView from '../features/compare/CompareView';

/** `/bandingkan`: perbandingan dua periode (Should, FR-07). */
export default function Bandingkan() {
  return (
    <section className="page page--scroll compare" aria-labelledby="page-title">
      <CompareView />
    </section>
  );
}
