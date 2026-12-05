'use client';
import { useId, useState } from 'react';
import { money, number } from '@/lib/api';
import type { Bar } from '@/lib/types';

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
  candles,
  zones = [],
  levels = [],
}: {
  values: number[];
  labels: string[];
  comparison?: number[];
  height?: number;
  currency?: boolean;
  candles?: Bar[];
  zones?: { confirmed_on: string; direction: 'bullish' | 'bearish'; low: number; high: number }[];
  levels?: { label: string; price: number }[];
}) {
  const id = useId().replaceAll(':', '');
  const [hover, setHover] = useState<number | null>(null);
  if (values.length < 2) return <div className="empty">Not enough observations to chart.</div>;
  const validCandles = candles?.map((bar) => {
    const { open, high, low, close } = bar;
    return [open, high, low, close].every(Number.isFinite) &&
      low > 0 && high >= Math.max(open, close) && low <= Math.min(open, close) ? bar : null;
  });
  const all = [...values, ...(comparison || []), ...(validCandles?.flatMap((bar) => bar ? [bar.low, bar.high] : []) || [])],
    min = Math.min(...all) * 0.985,
    max = Math.max(...all) * 1.015,
    span = max - min || 1;
  const w = 900,
    pad = 12,
    plotH = height - 30;
  const x = (i: number) => pad + (i / (values.length - 1)) * (w - pad * 2),
    y = (v: number) => plotH - ((v - min) / span) * (plotH - 15);
  const path = (a: number[]) => a.map((v, i) => `${i ? 'L' : 'M'}${x(i)},${y(v)}`).join(' ');
  const i = Math.min(hover ?? values.length - 1, values.length - 1);
  const candleWidth = Math.min(10, (w - pad * 2) / values.length * 0.68);
  const hoveredCandle = validCandles?.[i];
  return (
    <div className="chart" onPointerLeave={() => setHover(null)}>
      <div className="chart-tooltip">
        <span>{labels[i]}</span>
        <strong>
          {currency ? '₹' : ''}
          {number(values[i])}
        </strong>
        {hoveredCandle && (
          <span>Open {money(hoveredCandle.open)} · High {money(hoveredCandle.high)} · Low {money(hoveredCandle.low)}</span>
        )}
        {comparison && <span>Benchmark {number(comparison[i])}</span>}
      </div>
      <div className="chart-inner">
        <svg
          viewBox={`0 0 ${w} ${height}`}
          role="img"
          aria-label={`${candles ? 'Daily candlestick chart with price zones' : 'Historical chart'}, ${labels[0]} to ${labels.at(-1)}, first close ${number(values[0])}, last close ${number(values.at(-1))}`}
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
          {zones.map((zone) => {
            const start = labels.findIndex((label) => label >= zone.confirmed_on);
            if (start < 0 || zone.high < min || zone.low > max) return null;
            const color = zone.direction === 'bullish' ? 'var(--teal)' : 'var(--red)';
            const top = y(Math.min(zone.high, max));
            return (
              <rect key={`${zone.direction}-${zone.confirmed_on}`}
                x={Math.min(x(start), w - candleWidth)} y={top} width={Math.max(candleWidth, x(values.length - 1) - x(start))}
                height={Math.max(1, y(Math.max(zone.low, min)) - top)} fill={color} fillOpacity=".16"
                stroke={color} strokeOpacity=".55" vectorEffect="non-scaling-stroke"
              >
                <title>{zone.direction} order block · {money(zone.low)} to {money(zone.high)}</title>
              </rect>
            );
          })}
          {levels.filter(({ price }) => price >= min && price <= max).map(({ label, price }) => (
            <line key={label} x1={pad} x2={w - pad} y1={y(price)} y2={y(price)}
              stroke="var(--muted)" strokeDasharray="5 5" vectorEffect="non-scaling-stroke"
            >
              <title>{label} · {money(price)}</title>
            </line>
          ))}
          {!candles && (
            <path
              d={`${path(values)} L${x(values.length - 1)},${plotH} L${pad},${plotH} Z`}
              fill={`url(#${id})`}
            />
          )}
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
          {validCandles ? (
            validCandles.map((bar, idx) => {
              if (!bar) return null;
              const color = bar.close >= bar.open ? 'var(--teal)' : 'var(--red)';
              return (
                <g key={bar.date} fill={color}>
                  <line x1={x(idx)} x2={x(idx)} y1={y(bar.high)} y2={y(bar.low)} stroke={color} />
                  <rect x={x(idx) - candleWidth / 2} y={y(Math.max(bar.close, bar.open))}
                    width={candleWidth} height={Math.max(1, Math.abs(y(bar.close) - y(bar.open)))} />
                </g>
              );
            })
          ) : (
            <path d={path(values)} fill="none" stroke="var(--teal)" strokeWidth="2.2" vectorEffect="non-scaling-stroke" />
          )}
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
