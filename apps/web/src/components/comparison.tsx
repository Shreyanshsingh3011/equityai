'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { GitCompareArrows, ArrowUpRight, Download, ShieldCheck } from 'lucide-react';
import { api, money, number, percent, downloadCSV } from '@/lib/api';
import type { Stock } from '@/lib/types';
import type { Comparison } from '@/lib/workspace-types';
import { useQuery, PageTitle, Panel, ErrorState, CompanyMark } from './shared';
import { Sparkline } from './charts';

export default function ComparisonPage() {
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  const [symbols, setSymbols] = useState(['TCS', 'INFY', '', '']);
  const [model, setModel] = useState<'long_term' | 'swing'>('long_term');
  const [result, setResult] = useState<Comparison | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  useEffect(() => {
    const values = new URLSearchParams(window.location.search)
      .get('symbols')
      ?.split(',')
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    if (values?.length) {
      const unique = [...new Set(values)].slice(0, 4);
      setSymbols([...unique, ...Array(4 - unique.length).fill('')]);
    }
  }, []);
  const chosen = symbols.filter(Boolean);
  async function compare(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const response = await api<Comparison>('/research/compare', { symbols: chosen, model });
      setResult(response);
      const url = new URL(window.location.href);
      url.searchParams.set('symbols', chosen.join(','));
      window.history.replaceState(window.history.state, '', url);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const rows: { name: string; value: (s: Comparison['items'][number]) => string }[] = [
    { name: 'Available close · INR', value: (s) => money(s.price) },
    { name: 'Last-session change', value: (s) => percent(s.change) },
    {
      name: 'Market capitalization · INR crore',
      value: (s) => number(s.market_cap == null ? null : s.market_cap / 10, 0),
    },
    { name: 'Trailing P/E · x', value: (s) => number(s.pe) },
    { name: 'Return on equity · %', value: (s) => number(s.roe) },
    { name: 'Revenue growth · %', value: (s) => number(s.revenue_growth) },
    { name: 'Research score · /100', value: (s) => number(s.analysis.score, 0) },
    { name: 'Metric coverage · %', value: (s) => number(s.coverage * 100, 1) },
    { name: 'Financial period', value: (s) => s.financial_period || 'Unavailable' },
    { name: 'Price cutoff', value: (s) => s.as_of },
  ];
  return (
    <div className="compare-workspace">
      <PageTitle
        eyebrow="A CLEARER COMPARISON"
        title="Same questions. Different businesses."
        description="Compare the observations, understand the trade-offs, and follow the evidence."
        action={
          <Link className="btn" href="/compare/filings">
            <ArrowUpRight size={15} /> Compare issuer filings
          </Link>
        }
      />
      <Panel
        title="Build your comparison"
        sub="Choose two to four companies and a research horizon."
      >
        <p className="notice">
          For qualitative questions and exact source excerpts, open a{' '}
          <Link className="text-link" href="/research-grids">
            private research grid
          </Link>{' '}
          or{' '}
          <Link className="text-link" href="/moat-notebook">
            moat notebook
          </Link>
          .
        </p>
        <form className="comparison-form" onSubmit={compare}>
          <div className="comparison-selects">
            {symbols.map((symbol, index) => (
              <label className="field" key={index}>
                Company {index + 1}
                {index > 1 ? ' · optional' : ''}
                <select
                  aria-label={`Comparison company ${index + 1}`}
                  disabled={busy || !companies.data}
                  value={symbol}
                  onChange={(e) => {
                    setSymbols((previous) =>
                      previous.map((s, i) => (i === index ? e.target.value : s)),
                    );
                    setResult(null);
                  }}
                >
                  <option value="">Select a company</option>
                  {companies.data?.items.map((s) => (
                    <option
                      value={s.symbol}
                      key={s.symbol}
                      disabled={s.symbol !== symbol && symbols.includes(s.symbol)}
                    >
                      {s.symbol} · {s.name}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          <div className="comparison-actions">
            <label className="field">
              Research horizon
              <select
                aria-label="Research horizon"
                value={model}
                disabled={busy}
                onChange={(e) => {
                  setModel(e.target.value as typeof model);
                  setResult(null);
                }}
              >
                <option value="long_term">Long-term fundamentals</option>
                <option value="swing">Swing research</option>
              </select>
            </label>
            <button className="btn primary" disabled={busy || chosen.length < 2 || !companies.data}>
              <GitCompareArrows size={16} />
              {busy ? 'Comparing observations…' : 'Compare stocks'}
            </button>
            <small>
              Scores are research signals. They do not establish a buy or sell decision.
            </small>
          </div>
        </form>
      </Panel>
      {(companies.error || error) && (
        <ErrorState
          message={companies.error || error}
          retry={companies.error ? companies.reload : undefined}
        />
      )}
      {!result && !busy && (
        <div className="comparison-empty">
          <GitCompareArrows size={30} />
          <h2>Put the numbers in context.</h2>
          <p>
            Compare quality, valuation, growth and factor contributions. Missing observations stay
            visible.
          </p>
          <div>
            <span>01 · Choose companies</span>
            <span>02 · Select your horizon</span>
            <span>03 · Explore the evidence</span>
          </div>
        </div>
      )}
      {busy && (
        <div role="status" className="loading">
          <span className="loading-dot" />
          Preparing a consistent source snapshot…
        </div>
      )}
      {result && (
        <>
          <div className="comparison-source">
            <span className="studio-data-pill">
              {result.data_status === 'simulated' ? 'SAMPLE DATA' : 'INTERNAL DATA'}
            </span>
            <span>
              {result.model === 'long_term' ? 'Long-term fundamentals' : 'Swing research'} · as of{' '}
              {result.as_of}
            </span>
            <button
              className="btn"
              onClick={() =>
                downloadCSV('equityai-comparison.csv', [
                  ['Measure', ...result.items.map((s) => s.symbol)],
                  ...rows.map((row) => [row.name, ...result.items.map(row.value)]),
                  ['Dataset version', ...result.items.map(() => result.dataset_version)],
                  ['Data status', ...result.items.map(() => result.data_status)],
                  ['Risk notice', ...result.items.map(() => result.disclaimer)],
                ])
              }
            >
              <Download size={14} />
              Export comparison
            </button>
          </div>
          {result.cross_sector && (
            <p className="comparison-caveat">
              <ShieldCheck size={17} />
              These businesses operate in different sectors. Their scores use different peer groups;
              read the factor breakdown before comparing totals.
            </p>
          )}
          <Panel className="comparison-results">
            <div className="table-wrap">
              <table>
                <caption className="sr-only">Company observations and factor contributions</caption>
                <thead>
                  <tr>
                    <th scope="col">A closer look</th>
                    {result.items.map((s) => (
                      <th scope="col" key={s.symbol}>
                        <div className="comparison-company">
                          <CompanyMark symbol={s.symbol} />
                          <strong>{s.symbol}</strong>
                          <small>{s.name}</small>
                          <span>{s.sector}</span>
                          <Link href={`/stocks/${encodeURIComponent(s.symbol)}`}>
                            Company details <ArrowUpRight size={12} />
                          </Link>
                        </div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.name}>
                      <th scope="row">{row.name}</th>
                      {result.items.map((s) => (
                        <td key={s.symbol}>{row.value(s)}</td>
                      ))}
                    </tr>
                  ))}
                  <tr>
                    <th scope="row">Recent available closes</th>
                    {result.items.map((s) => (
                      <td key={s.symbol}>
                        <Sparkline values={s.sparkline} />
                      </td>
                    ))}
                  </tr>
                  {Object.keys(result.items[0].analysis.components).map((factor) => (
                    <tr className="comparison-factor" key={factor}>
                      <th scope="row">
                        {factor.replaceAll('_', ' ')}
                        <small>Score · contribution · effective weight</small>
                      </th>
                      {result.items.map((s) => {
                        const value = s.analysis.components[factor];
                        return (
                          <td key={s.symbol}>
                            <strong>
                              {number(value?.score, 1)} <small>/100</small>
                            </strong>
                            <span>
                              {number(value?.contribution, 2)} points ·{' '}
                              {number(value ? value.effective_weight * 100 : null, 1)}% weight
                            </span>
                          </td>
                        );
                      })}
                    </tr>
                  ))}
                  <tr>
                    <th scope="row">Explore the reasoning</th>
                    {result.items.map((s) => (
                      <td key={s.symbol}>
                        <Link
                          className="text-link"
                          href={`/research?symbol=${encodeURIComponent(s.symbol)}`}
                        >
                          Ask about {s.symbol} <ArrowUpRight size={13} />
                        </Link>
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </Panel>
          <details className="comparison-method">
            <summary>Method, missing data and source version</summary>
            <p>
              Source version: <code>{result.dataset_version}</code>. Scores use{' '}
              {result.model === 'long_term' ? 'long-term' : 'swing'} weights over each company's
              sector peers. Null observations are shown as —.
            </p>
            <ul>
              {result.limitations.map((s) => (
                <li key={s}>{s}</li>
              ))}
              {result.items.map((s) => (
                <li key={s.symbol}>
                  {s.symbol}: {s.analysis.warnings.join(' ')}
                </li>
              ))}
            </ul>
          </details>
          <p className="workspace-risk">{result.disclaimer}</p>
        </>
      )}
    </div>
  );
}
