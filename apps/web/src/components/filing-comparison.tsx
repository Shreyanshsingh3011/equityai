'use client';

import Link from 'next/link';
import { ArrowUpRight, ExternalLink } from 'lucide-react';
import { percent } from '@/lib/api';
import {
  filingDate,
  filingRupees,
  filingURL,
  type FilingComparison,
  type FilingPeerGroup,
} from '@/lib/issuer-filings';
import { Empty, ErrorState, Loading, PageTitle, Panel, useQuery } from './shared';

const groups: { id: FilingPeerGroup; label: string }[] = [
  { id: 'it', label: 'TCS and Infosys' },
  { id: 'banks', label: 'HDFC Bank and ICICI Bank' },
];

function ComparisonTable({ data }: { data: FilingComparison }) {
  const first = data.items[0].evidence;
  const rows = [
    {
      label: `${data.incomeLabel} · ${filingDate(first.periodEnd)}`,
      cells: data.items.map(({ evidence, precision }) =>
        filingRupees(precision).format(evidence.source.figures.income.current),
      ),
    },
    {
      label: `${data.incomeLabel} · ${filingDate(first.priorPeriodEnd)}`,
      cells: data.items.map(({ evidence, precision }) =>
        filingRupees(precision).format(evidence.source.figures.income.prior),
      ),
    },
    {
      label: 'Income growth · year over year',
      cells: data.items.map(({ evidence }) => percent(evidence.incomeGrowth)),
    },
    {
      label: `Profit attributable to shareholders · ${filingDate(first.periodEnd)}`,
      cells: data.items.map(({ evidence, precision }) =>
        filingRupees(precision).format(evidence.source.figures.profit.current),
      ),
    },
    {
      label: `Profit attributable to shareholders · ${filingDate(first.priorPeriodEnd)}`,
      cells: data.items.map(({ evidence, precision }) =>
        filingRupees(precision).format(evidence.source.figures.profit.prior),
      ),
    },
    {
      label: 'Profit growth · year over year',
      cells: data.items.map(({ evidence }) => percent(evidence.profitGrowth)),
    },
  ];
  const usingOlderPeriod = data.latestPeriods.some((item) => item.periodEnd !== first.periodEnd);

  return (
    <>
      <Panel
        title="Matched annual results"
        sub="Audited consolidated figures · INR crore unless marked %"
      >
        <div className="pilot-panel-body filing-comparison">
          {usingOlderPeriod && (
            <p className="notice">
              Showing the latest period available for both companies.{' '}
              {data.latestPeriods
                .map(
                  ({ symbol, periodEnd }) =>
                    `${symbol} has results through ${filingDate(periodEnd)}`,
                )
                .join(' · ')}
            </p>
          )}
          <table className="filing-comparison-table" aria-label="Matched filing figures">
            <thead>
              <tr>
                <th scope="col">Metric and year end</th>
                {data.items.map((item) => (
                  <th scope="col" key={item.symbol}>
                    {item.symbol}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ label, cells }) => (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  {cells.map((value, index) => (
                    <td key={data.items[index].symbol}>{value}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small muted">
            Growth uses the two annual columns from each filing. A dash marks growth that cannot be
            calculated from a zero or negative prior-year figure.
          </p>
          <div className="issuer-filing-figures" aria-label="Original sources">
            {data.items.map(({ symbol, company, evidence }) => (
              <div className="filing-comparison-source" key={symbol}>
                <h3>{company}</h3>
                <small className="muted">Published {filingDate(evidence.source.publishedOn)}</small>
                <a
                  className="text-link"
                  href={filingURL(evidence.source)}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {symbol} original PDF · page {evidence.source.page}{' '}
                  <ExternalLink size={13} aria-hidden="true" />
                </a>
                <Link
                  className="text-link"
                  href={`/stocks/${encodeURIComponent(symbol)}#issuer-filings`}
                >
                  Open {symbol} stock brief <ArrowUpRight size={13} aria-hidden="true" />
                </Link>
              </div>
            ))}
          </div>
        </div>
      </Panel>
      <p className="stock-chat-risk">{data.disclaimer}</p>
    </>
  );
}

export default function FilingComparisonPage({ group }: { group: FilingPeerGroup }) {
  const query = useQuery<FilingComparison>(`/issuer-filings/compare/${group}`);
  return (
    <div className="compare-workspace">
      <PageTitle
        title="Compare issuer filings"
        description="Compare reported income and profit for the same annual periods, with both original sources."
        action={
          <Link className="btn" href="/compare">
            Stock comparison
          </Link>
        }
      />
      <nav className="inbox-nav" aria-label="Filing peer groups">
        {groups.map(({ id, label }) => (
          <Link
            key={id}
            href={`/compare/filings/${id}`}
            aria-current={id === group ? 'page' : undefined}
          >
            {label}
          </Link>
        ))}
      </nav>
      {query.error ? (
        <ErrorState message={query.error} retry={query.reload} />
      ) : !query.data ? (
        <Loading />
      ) : query.data.status === 'comparable' ? (
        <ComparisonTable data={query.data} />
      ) : (
        <Empty
          title="No matching filing periods"
          description="Both companies need the same reporting periods and income definition. Use their original stock briefs to inspect the available figures."
          action={
            <div className="issuer-actions">
              {query.data.latestPeriods.map(({ symbol, periodEnd }) => (
                <Link
                  className="btn"
                  key={symbol}
                  href={`/stocks/${encodeURIComponent(symbol)}#issuer-filings`}
                >
                  {symbol} · {filingDate(periodEnd)}
                </Link>
              ))}
            </div>
          }
        />
      )}
    </div>
  );
}
