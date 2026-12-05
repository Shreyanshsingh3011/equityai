'use client';

import { useState } from 'react';
import Link from 'next/link';
import { money } from '@/lib/api';
import { Empty, ErrorState, Loading, PageTitle, Panel, Stat, useQuery } from './shared';

type Direction = 'bullish' | 'bearish';
type Zone = {
  direction: Direction;
  low: number;
  high: number;
  origin_on: string;
  confirmed_on: string;
  retested_on: string | null;
  invalidated_on: string | null;
  displacement_atr: number;
  status: 'fresh' | 'retested' | 'invalidated';
  strength: number;
};
const levelLabels = {
  support: 'Support',
  resistance: 'Resistance',
  liquidity_above: 'Estimated liquidity above',
  liquidity_below: 'Estimated liquidity below',
} as const;

export type OrderBlocks = {
  status: 'ready' | 'insufficient_history';
  as_of: string | null;
  source_mode: string;
  zones: Zone[];
  levels: Record<keyof typeof levelLabels, { price: number; date: string } | null>;
  sweeps: { date: string; price: number; side: 'above' | 'below' }[];
};
type Breadth = Record<Direction | 'no_zone' | 'insufficient_history', number>;
type Board = {
  cutoff: string;
  source_mode: string;
  breadth: Breadth;
  sectors: (Breadth & { sector: string })[];
  items: { symbol: string; name: string; sector: string; as_of: string; zone: Zone }[];
};

const directions = { bullish: 'Bullish', bearish: 'Bearish' } as const;
const statuses = { fresh: 'Fresh', retested: 'Retested', invalidated: 'Invalidated' } as const;
const sourceLabel = (mode: string) =>
  mode === 'demo' ? 'Synthetic demo data' : 'Provider daily prices · corporate action adjustments unverified';
const zoneRange = (zone: Zone) => `${money(zone.low)}–${money(zone.high)}`;

export function orderBlockLevels(levels: OrderBlocks['levels']) {
  return (Object.keys(levelLabels) as (keyof typeof levelLabels)[]).flatMap((key) =>
    levels[key] ? [{ label: levelLabels[key], ...levels[key] }] : [],
  );
}

export function OrderBlockDetails({ snapshot }: { snapshot: OrderBlocks }) {
  const levels = orderBlockLevels(snapshot.levels);
  return (
    <section aria-label="Order block details">
      <h3>Order blocks and liquidity</h3>
      <p className="muted">
        {sourceLabel(snapshot.source_mode)}{snapshot.as_of && ` · Last candle ${snapshot.as_of}`}
      </p>
      {snapshot.status === 'insufficient_history' ? (
        <p>At least 25 valid daily candles are required.</p>
      ) : (
        <>
          {snapshot.zones.length ? (
            <div className="table-wrap">
              <table aria-label="Daily order blocks">
                <thead><tr><th>Direction</th><th>Range</th><th>Status</th><th>Confirmed</th></tr></thead>
                <tbody>
                  {snapshot.zones.map((zone) => (
                    <tr key={`${zone.direction}-${zone.confirmed_on}`}>
                      <td>{directions[zone.direction]}</td>
                      <td>{zoneRange(zone)}</td>
                      <td>{statuses[zone.status]}{zone.invalidated_on || zone.retested_on ? ` · ${zone.invalidated_on ?? zone.retested_on}` : ''}</td>
                      <td>{zone.confirmed_on}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p>No confirmed zones in the daily analysis window.</p>}
          {levels.length > 0 && (
            <ul aria-label="Price levels">
              {levels.map(({ label, price }) => <li key={label}>{label} · {money(price)}</li>)}
            </ul>
          )}
          {snapshot.sweeps.length > 0 && (
            <p className="muted">
              Latest wick sweep {snapshot.sweeps[0].side} {money(snapshot.sweeps[0].price)} on {snapshot.sweeps[0].date}
            </p>
          )}
        </>
      )}
      <Link href="/order-blocks" className="back-link">Open order block scanner →</Link>
    </section>
  );
}

export default function OrderBlockBoard() {
  const { data, error, loading, reload } = useQuery<Board>('/market/order-blocks');
  const [direction, setDirection] = useState<'all' | Direction>('all');
  const items = data?.items.filter((row) => direction === 'all' || row.zone.direction === direction);
  return (
    <>
      <PageTitle title="Order blocks" description="Scan daily stock charts for bullish and bearish zones and compare breadth across sectors." />
      {error && <ErrorState message={error} retry={reload} />}
      {loading && <Loading />}
      {data && items && (
        <>
          <p className="muted">{sourceLabel(data.source_mode)} · Scan cutoff {data.cutoff}</p>
          <div className="stats-row four">
            <Stat label="Bullish" value={data.breadth.bullish.toLocaleString()} />
            <Stat label="Bearish" value={data.breadth.bearish.toLocaleString()} />
            <Stat label="No active zone" value={data.breadth.no_zone.toLocaleString()} />
            <Stat label="Insufficient data" value={data.breadth.insufficient_history.toLocaleString()} />
          </div>
          <Panel title="Stock scanner" sub="One active zone per stock, ranked by displacement, proximity, age, and freshness."
            action={
              <div className="segment" role="group" aria-label="Filter by zone direction">
                {(['all', 'bullish', 'bearish'] as const).map((side) => (
                  <button key={side} className={direction === side ? 'selected' : ''} aria-pressed={direction === side}
                    onClick={() => setDirection(side)}>{side === 'all' ? 'All' : directions[side]}</button>
                ))}
              </div>
            }
          >
            {items.length ? (
              <div className="table-wrap">
                <table aria-label="Ranked stock zones">
                  <thead><tr><th>Stock</th><th>Sector</th><th>Direction</th><th>Zone</th><th>Status</th><th>Strength / 100</th><th>Last candle</th></tr></thead>
                  <tbody>
                    {items.map(({ symbol, name, sector, as_of, zone }) => (
                      <tr key={symbol}>
                        <td><Link href={`/stocks/${encodeURIComponent(symbol)}/order-blocks`} title={name}><strong>{symbol}</strong></Link></td>
                        <td>{sector}</td>
                        <td>{directions[zone.direction]}</td>
                        <td>{zoneRange(zone)}</td>
                        <td>{statuses[zone.status]}</td>
                        <td>{zone.strength.toFixed(1)}</td>
                        <td>{as_of}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <Empty title="No active zones for this filter" description="Check another direction or select All." />}
          </Panel>
          <Panel title="Sector breadth" sub="Stocks grouped by their strongest active zone within the EquityAI market universe.">
            <div className="table-wrap">
              <table aria-label="Sector breadth">
                <thead><tr><th>Sector</th><th>Bullish</th><th>Bearish</th><th>No active zone</th><th>Insufficient data</th></tr></thead>
                <tbody>
                  {data.sectors.map((row) => (
                    <tr key={row.sector}>
                      <th scope="row">{row.sector}</th><td>{row.bullish}</td><td>{row.bearish}</td>
                      <td>{row.no_zone}</td><td>{row.insufficient_history}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        </>
      )}
    </>
  );
}
