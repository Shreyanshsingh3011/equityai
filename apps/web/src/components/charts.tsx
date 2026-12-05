'use client';
import { useId, useState } from 'react';
import { number } from '@/lib/api';

export function Sparkline({
  values,
  color = 'var(--teal)',
  height = 35,
  stretch = false,
}: {
  values: number[];
  color?: string;
  height?: number;
  stretch?: boolean;
}) {
  if (values.length < 2) return <span>—</span>;
  const min = Math.min(...values),
    max = Math.max(...values),
    range = max - min || 1;
  const path = values
    .map(
      (v, i) =>
        `${i ? 'L' : 'M'}${(i / (values.length - 1)) * 110},${height - 3 - ((v - min) / range) * (height - 6)}`,
    )
    .join(' ');
  return (
    <svg
      width="110"
      height={height}
      viewBox={`0 0 110 ${height}`}
      preserveAspectRatio={stretch ? 'none' : undefined}
      role="img"
      aria-label={`Trend from ${number(values[0])} to ${number(values.at(-1))}`}
    >
      <path
        d={path}
        fill="none"
        stroke={color}
        strokeWidth="1.8"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

export function LineChart({
  values,
  labels,
  comparison,
  height = 250,
  currency = false,
}: {
  values: number[];
  labels: string[];
  comparison?: number[];
  height?: number;
  currency?: boolean;
}) {
  const id = useId().replaceAll(':', '');
  const [hover, setHover] = useState<number | null>(null);
  if (values.length < 2) return <div className="empty">Not enough observations to chart.</div>;
  const all = [...values, ...(comparison || [])],
    min = Math.min(...all) * 0.985,
    max = Math.max(...all) * 1.015,
    span = max - min || 1;
  const w = 900,
    pad = 12,
    plotH = height - 30;
  const x = (i: number) => pad + (i / (values.length - 1)) * (w - pad * 2),
    y = (v: number) => plotH - ((v - min) / span) * (plotH - 15);
  const path = (a: number[]) => a.map((v, i) => `${i ? 'L' : 'M'}${x(i)},${y(v)}`).join(' ');
  const i = hover === null ? values.length - 1 : hover;
  return (
    <div className="chart" onPointerLeave={() => setHover(null)}>
      <div className="chart-tooltip">
        <span>{labels[i]}</span>
        <strong>
          {currency ? '₹' : ''}
          {number(values[i])}
        </strong>
        {comparison && <span>Benchmark {number(comparison[i])}</span>}
      </div>
      <div className="chart-inner">
        <svg
          viewBox={`0 0 ${w} ${height}`}
          role="img"
          aria-label={`Historical chart, ${labels[0]} to ${labels.at(-1)}; first ${number(values[0])}, last ${number(values.at(-1))}`}
          onPointerMove={(e) => {
            const b = e.currentTarget.getBoundingClientRect();
            setHover(
              Math.max(
                0,
                Math.min(
                  values.length - 1,
                  Math.round(((e.clientX - b.left) / b.width) * (values.length - 1)),
                ),
              ),
            );
          }}
        >
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#12826d" stopOpacity=".17" />
              <stop offset="100%" stopColor="#12826d" stopOpacity="0" />
            </linearGradient>
          </defs>
          {[0, 0.25, 0.5, 0.75, 1].map((f) => (
            <g key={f}>
              <line
                x1="0"
                y1={15 + f * (plotH - 15)}
                x2={w}
                y2={15 + f * (plotH - 15)}
                stroke="var(--line)"
                strokeDasharray="3 5"
              />
              <text
                x={w - 1}
                y={12 + f * (plotH - 15)}
                textAnchor="end"
                fontSize="10"
                fill="var(--muted)"
              >
                {number(max - f * span, 0)}
              </text>
            </g>
          ))}
          <path
            d={`${path(values)} L${x(values.length - 1)},${plotH} L${pad},${plotH} Z`}
            fill={`url(#${id})`}
          />
          {comparison && (
            <path
              d={path(comparison)}
              fill="none"
              stroke="#b7bec0"
              strokeWidth="1.7"
              strokeDasharray="5 5"
              vectorEffect="non-scaling-stroke"
            />
          )}
          <path
            d={path(values)}
            fill="none"
            stroke="var(--teal)"
            strokeWidth="2.2"
            vectorEffect="non-scaling-stroke"
          />
          {hover !== null && (
            <g>
              <line
                x1={x(i)}
                x2={x(i)}
                y1="10"
                y2={plotH}
                stroke="var(--muted)"
                strokeDasharray="4 4"
              />
              <circle
                cx={x(i)}
                cy={y(values[i])}
                r="4"
                fill="var(--teal)"
                stroke="var(--panel)"
                strokeWidth="2"
              />
            </g>
          )}
          {[0, 0.25, 0.5, 0.75, 1].map((f) => {
            const ix = Math.round(f * (values.length - 1));
            return (
              <text
                key={f}
                x={x(ix)}
                y={height - 4}
                textAnchor={f === 0 ? 'start' : f === 1 ? 'end' : 'middle'}
                fontSize="10"
                fill="var(--muted)"
              >
                {labels[ix]?.slice(0, 7)}
              </text>
            );
          })}
        </svg>
      </div>
    </div>
  );
}

export function ScoreRing({ score, size = 64 }: { score: number | null; size?: number }) {
  const radius = 26,
    c = 2 * Math.PI * radius;
  return (
    <div className="score-ring" style={{ width: size, height: size }}>
      <svg viewBox="0 0 64 64" aria-hidden="true">
        <circle cx="32" cy="32" r={radius} fill="none" stroke="var(--line)" strokeWidth="4" />
        <circle
          cx="32"
          cy="32"
          r={radius}
          fill="none"
          stroke="var(--teal)"
          strokeWidth="4"
          strokeDasharray={`${(c * (score || 0)) / 100} ${c}`}
          strokeLinecap="round"
          transform="rotate(-90 32 32)"
        />
      </svg>
      <strong>{score === null ? '—' : Math.round(score)}</strong>
    </div>
  );
}
