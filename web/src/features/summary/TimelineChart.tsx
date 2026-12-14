import { useId } from 'react';
import type { Granularity, TimelinePoint } from '../../api/types';
import { describePoint, formatDate, formatMonth, formatNumber, niceMax } from './format';

const WIDTH = 800;
const HEIGHT = 240;
const MARGIN = { top: 10, right: 10, bottom: 34, left: 56 };
const PLOT_W = WIDTH - MARGIN.left - MARGIN.right;
const PLOT_H = HEIGHT - MARGIN.top - MARGIN.bottom;

interface Props {
  points: TimelinePoint[];
  granularity: Granularity;
  /** Nilai terbesar untuk sumbu; dipakai Perbandingan agar dua grafik berskala sama. */
  max?: number;
}

/**
 * DB-4: linimasa deteksi hotspot (SVG, tanpa library). `INCOMPLETE` (count null) digambar arsir penuh,
 * tidak pernah batang 0 (AC-G7.1); `PARTIAL` bergaris putus; `NRT`/`MIXED` diberi penanda "sementara".
 */
export default function TimelineChart({ points, granularity, max: sharedMax }: Props) {
  // ID unik: dua grafik di satu halaman tidak boleh memakai ID pola yang sama.
  const hatchId = `timeline-hatch-${useId()}`;
  const max = niceMax(sharedMax ?? Math.max(0, ...points.map((p) => p.count ?? 0)));
  const band = PLOT_W / Math.max(points.length, 1);
  const barWidth = Math.max(band * 0.7, 0.5);
  // Sudut batang kecil (bukan kapsul): batang pendek tetap balok, bukan lingkaran.
  const corner = (height: number) => Math.min(3, barWidth / 2, height / 2);
  const x = (index: number) => MARGIN.left + index * band + (band - barWidth) / 2;
  const y = (value: number) => MARGIN.top + PLOT_H - (value / max) * PLOT_H;
  const ticks = [0, max / 2, max];
  const label = (p: TimelinePoint) =>
    granularity === 'monthly' ? formatMonth(p.period_start) : formatDate(p.period_start);
  const axisLabels = [0, Math.floor((points.length - 1) / 2), points.length - 1]
    .filter((index, i, all) => all.indexOf(index) === i && index >= 0 && index < points.length)
    .map((index) => ({ index, text: label(points[index]) }));

  return (
    <svg
      className="timeline"
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      role="img"
      aria-label={`Linimasa deteksi hotspot, ${points.length} periode`}
    >
      <defs>
        <pattern id={hatchId} width="6" height="6" patternUnits="userSpaceOnUse">
          <path d="M0 6 L6 0" className="timeline__hatch" />
        </pattern>
      </defs>
      {ticks.map((tick) => (
        <g key={tick}>
          <line
            className="timeline__grid"
            x1={MARGIN.left}
            x2={WIDTH - MARGIN.right}
            y1={y(tick)}
            y2={y(tick)}
          />
          <text className="timeline__text" x={MARGIN.left - 6} y={y(tick) + 4} textAnchor="end">
            {formatNumber(tick)}
          </text>
        </g>
      ))}
      {points.map((point, index) => (
        <g
          key={point.period_start}
          data-testid="timeline-point"
          data-status={point.status}
          data-level={point.processing_level}
          data-count={point.count ?? ''}
        >
          <title>{describePoint(point, granularity)}</title>
          {point.count === null ? (
            <rect
              className="timeline__incomplete"
              style={{ fill: `url(#${hatchId})` }}
              x={x(index)}
              y={MARGIN.top}
              width={barWidth}
              height={PLOT_H}
              rx={corner(PLOT_H)}
            />
          ) : (
            point.count > 0 && (
              <rect
                className={
                  point.status === 'PARTIAL'
                    ? 'timeline__bar timeline__bar--partial'
                    : 'timeline__bar'
                }
                x={x(index)}
                y={y(point.count)}
                width={barWidth}
                height={Math.max(MARGIN.top + PLOT_H - y(point.count), 1)}
                rx={corner(Math.max(MARGIN.top + PLOT_H - y(point.count), 1))}
              />
            )
          )}
          {point.processing_level !== 'SP' && (
            <line
              className="timeline__provisional"
              x1={x(index)}
              x2={x(index) + barWidth}
              y1={MARGIN.top + PLOT_H + 5}
              y2={MARGIN.top + PLOT_H + 5}
            />
          )}
        </g>
      ))}
      <line
        className="timeline__axis"
        x1={MARGIN.left}
        x2={WIDTH - MARGIN.right}
        y1={MARGIN.top + PLOT_H}
        y2={MARGIN.top + PLOT_H}
      />
      {axisLabels.map(({ index, text }, i) => (
        <text
          key={index}
          className="timeline__text"
          x={MARGIN.left + index * band + band / 2}
          y={HEIGHT - 8}
          textAnchor={i === 0 ? 'start' : i === axisLabels.length - 1 ? 'end' : 'middle'}
        >
          {text}
        </text>
      ))}
    </svg>
  );
}
