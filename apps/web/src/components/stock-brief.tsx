'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  ArrowUpRight,
  BookOpen,
  CalendarDays,
  ShieldCheck,
  TrendingUp,
  TrendingDown,
} from 'lucide-react';
import { api, number } from '@/lib/api';
import { useAlpha, useLinkedWorkspaceRow, useQuery, Panel, Loading, ErrorState } from './shared';
import type { IssuerFiling } from '@/lib/issuer-filings';
import IssuerFilingPanel from './issuer-filing';
import QuarterlyEvidencePanel, { type QuarterlyEvidence } from './quarterly-evidence';
type Fact = {
  id: string;
  name: string;
  value: number | null;
  unit: string;
  reason: string | null;
  formula: string;
  period_end: string | null;
  as_of: string | null;
  source_refs: string[];
};
type Factor = {
  factor: string;
  score: number | null;
  contribution: number;
  evidence_ids: string[];
};
type Brief = {
  symbol: string;
  name: string;
  business_description: string;
  view: string;
  score: number | null;
  coverage: number;
  strengths: Factor[];
  concerns: Factor[];
  facts: Fact[];
  criteria: {
    metric_id: string;
    name: string;
    value: number | null;
    unit: string;
    operator: string;
    threshold: number;
    result: string;
  }[];
  dataset_version: string;
  as_of: string;
  illustrative: boolean;
  valuation_notice: string;
  limitations: string[];
  disclaimer: string;
};
type Scenario = {
  revenue: number;
  reported_net_income: number;
  reported_margin_pct: number;
  hypothetical_net_income: number;
  hypothetical_margin_pct: number;
  margin_change_pp: number;
  unit: string;
  period_end: string;
  formula: string;
  notice: string;
  dataset_version: string;
  source_refs: string[];
};
export default function StockBrief({
  symbol,
  openChat,
}: {
  symbol: string;
  openChat: (question: string) => void;
}) {
  const { user } = useAlpha();
  const query = useQuery<Brief>('/instruments/' + encodeURIComponent(symbol) + '/brief');
  const filings = useQuery<{ items: IssuerFiling[] }>('/issuer-filings');
  const quarterly = useQuery<{ quarters: QuarterlyEvidence[] }>(
    '/issuer-filings/quarterly/' + encodeURIComponent(symbol),
  );
  const [move, setMove] = useState('-2'),
    [scenario, setScenario] = useState<Scenario | null>(null),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [quarter, setQuarter] = useState<{
      status: string;
      reason?: string;
      periods_available?: string[];
      items: { field: string; before: number | null; after: number | null; unit: string }[];
    } | null>(null);
  useEffect(() => {
    setScenario(null);
    setQuarter(null);
    setError('');
  }, [symbol, user?.id, query.data?.dataset_version]);
  const filing = filings.data?.items.find((item) => item.symbol === symbol);
  useLinkedWorkspaceRow(query.data && filing, 'issuer-filings');
  useLinkedWorkspaceRow(query.data && quarterly.data?.quarters.length, 'earnings-expectations');
  if (query.error) return <ErrorState message={query.error} retry={query.reload} />;
  if (!query.data) return <Loading />;
  const b = query.data;
  async function calculate(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !b) return;
    setBusy(true);
    setError('');
    setScenario(null);
    try {
      setScenario(
        await api<Scenario>('/instruments/' + encodeURIComponent(symbol) + '/margin-scenario', {
          dataset_version: b.dataset_version,
          margin_change_pp: Number(move),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function compareQuarter() {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      setQuarter(await api('/instruments/' + encodeURIComponent(symbol) + '/quarter-comparison'));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="pilot-stock-brief">
      <div className="pilot-hero">
        <div>
          <span className="eyebrow">
            {b.illustrative
              ? 'SAMPLE RESEARCH · NO INVESTMENT INFERENCE'
              : 'INTERNAL SOURCE RESEARCH'}
          </span>
          <h2>{symbol} research brief</h2>
          <p>{b.business_description}</p>
        </div>
        <div className="pilot-score">
          <strong>{number(b.score)}</strong>
          <span>/ 100 · {b.view.replaceAll('_', ' ')}</span>
          <small>
            {number(b.coverage * 100, 0)}% factor coverage · cutoff {b.as_of}
          </small>
        </div>
      </div>
      {filing && <IssuerFilingPanel key={filing.version} filing={filing} />}
      {filings.error && <ErrorState message={filings.error} retry={filings.reload} />}
      {quarterly.data?.quarters.length ? (
        <QuarterlyEvidencePanel quarters={quarterly.data.quarters} openChat={openChat} />
      ) : null}
      {quarterly.error ? <ErrorState message={quarterly.error} retry={quarterly.reload} /> : null}
      <div className="stock-brief-cards">
        <Panel title="What changed" sub="Compare available results across reporting periods.">
          <div className="pilot-panel-body">
            <button className="btn" disabled={busy} onClick={compareQuarter}>
              <CalendarDays size={15} />
              Compare with the previous quarter
            </button>
            {quarter && (
              <div role="status">
                <p>{quarter.reason || 'Comparable quarterly observations are available.'}</p>
                {quarter.periods_available && (
                  <p className="small muted">
                    Available periods: {quarter.periods_available.join(', ')}
                  </p>
                )}
                {quarter.items.map((row) => (
                  <p key={row.field}>
                    {row.field}: {number(row.before)} → {number(row.after)} {row.unit}
                  </p>
                ))}
              </div>
            )}
            <button
              className="text-link brief-chat-link"
              onClick={() => openChat('Compare with the previous quarter')}
            >
              Look at changes in chat <ArrowUpRight size={14} />
            </button>
          </div>
        </Panel>
        <Panel title="What supports the case" sub="Relative to available sector peers.">
          <div className="pilot-panel-body">
            {b.strengths.length ? (
              b.strengths.map((f) => (
                <FactorCard key={f.factor} factor={f} openChat={openChat} positive />
              ))
            ) : (
              <p>No available factor supports the case above the peer midpoint.</p>
            )}
            <button
              className="text-link brief-chat-link"
              onClick={() => openChat('Why a buy case?')}
            >
              Ask what supports the case <ArrowUpRight size={14} />
            </button>
          </div>
        </Panel>
        <Panel
          title="What challenges the case"
          sub="Risks and evidence that could change your view."
        >
          <div className="pilot-panel-body">
            {b.concerns.length ? (
              b.concerns.map((f) => <FactorCard key={f.factor} factor={f} openChat={openChat} />)
            ) : (
              <p>
                No available factor falls below the peer midpoint. This does not establish low risk.
              </p>
            )}
            <button
              className="text-link brief-chat-link"
              onClick={() => openChat('Why a sell case?')}
            >
              Ask what challenges the case <ArrowUpRight size={14} />
            </button>
          </div>
        </Panel>
      </div>
      <Panel
        title="The numbers behind the brief"
        sub="Open any observation for its formula, reporting period and source references."
      >
        <div className="pilot-facts">
          {b.facts.map((f) => (
            <details key={f.id}>
              <summary>
                <span>{f.name}</span>
                <strong>
                  {number(f.value)} {f.unit}
                </strong>
              </summary>
              <p>{f.formula}</p>
              <p>
                Period {f.period_end || 'unavailable'} · price session {f.as_of || 'unavailable'}
              </p>
              {f.reason && <p>{f.reason}</p>}
              {f.source_refs.map((ref, i) => (
                <code className="library-hash" key={i}>
                  {ref}
                </code>
              ))}
            </details>
          ))}
        </div>
        <p className="pilot-panel-body small muted">{b.valuation_notice}</p>
      </Panel>
      <div className="pilot-two">
        <Panel
          title="What would need a review?"
          sub="Current research criteria, not recommended allocations or trade orders."
        >
          <div className="pilot-panel-body">
            {b.criteria.map((c) => (
              <div className="pilot-condition" key={c.metric_id}>
                <ShieldCheck size={16} />
                <span>
                  {c.name} {c.operator === 'gte' ? '≥' : '≤'} {number(c.threshold)} {c.unit}
                  <small>
                    {c.result.replaceAll('_', ' ')} · observed {number(c.value)} {c.unit}
                  </small>
                </span>
              </div>
            ))}
            <Link className="btn" href={'/reviews/briefing?symbol=' + encodeURIComponent(symbol)}>
              Set my own thesis condition <ArrowUpRight size={14} />
            </Link>
          </div>
        </Panel>
        <details className="stock-advanced">
          <summary>Advanced stock simulation</summary>
          <Panel
            title="What if net margins changed?"
            sub="A hypothetical sensitivity with reported revenue held fixed."
          >
            <form className="pilot-panel-body" onSubmit={calculate}>
              <label className="field">
                Margin change · percentage points
                <input
                  required
                  type="number"
                  step="0.1"
                  min={-100}
                  max={100}
                  value={move}
                  onChange={(e) => {
                    setMove(e.target.value);
                    setScenario(null);
                  }}
                />
              </label>
              <button className="btn primary" disabled={busy}>
                Preview margin scenario
              </button>
            </form>
            {scenario && (
              <div className="pilot-panel-body" role="status">
                <strong>
                  Hypothetical net income: {number(scenario.hypothetical_net_income)}{' '}
                  {scenario.unit}
                </strong>
                <p>
                  Reported: {number(scenario.reported_net_income)} {scenario.unit} · period{' '}
                  {scenario.period_end}
                </p>
                <p>
                  Net margin: {number(scenario.reported_margin_pct)}% →{' '}
                  {number(scenario.hypothetical_margin_pct)}%
                </p>
                <details>
                  <summary>Formula and sources</summary>
                  <p>{scenario.formula}</p>
                  {scenario.source_refs.map((ref, i) => (
                    <code className="library-hash" key={i}>
                      {ref}
                    </code>
                  ))}
                </details>
                <p className="small muted">{scenario.notice}</p>
              </div>
            )}
          </Panel>
        </details>
      </div>
      <Panel title="Ask the next question">
        <div className="pilot-panel-body pilot-card-actions">
          <Link className="btn" href={'/pdf-reader?symbol=' + encodeURIComponent(symbol)}>
            <BookOpen size={14} />
            Read source PDFs
          </Link>
          <Link className="btn" href={'/earnings?symbol=' + encodeURIComponent(symbol)}>
            Review statement results <ArrowUpRight size={14} />
          </Link>
          <Link className="btn" href={'/journal?symbol=' + encodeURIComponent(symbol)}>
            Write my thesis <ArrowUpRight size={14} />
          </Link>
        </div>
      </Panel>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <details>
        <summary>Evidence availability and limitations</summary>
        <ul>
          {b.limitations.map((v, i) => (
            <li key={i}>{v}</li>
          ))}
        </ul>
        <p>
          Source version {b.dataset_version}. The brief summarises available observations; source
          completeness and independent validation are separate.
        </p>
      </details>
      <p className="stock-chat-risk">{b.disclaimer}</p>
    </div>
  );
}
function FactorCard({
  factor,
  openChat,
  positive = false,
}: {
  factor: Factor;
  openChat: (question: string) => void;
  positive?: boolean;
}) {
  return (
    <details className="pilot-factor">
      <summary>
        {positive ? <TrendingUp size={16} /> : <TrendingDown size={16} />}
        <span>{factor.factor}</span>
        <strong>{number(factor.score, 1)} / 100</strong>
      </summary>
      <p>
        {number(factor.contribution)} weighted score points. This factor compares available sector
        peers.
      </p>
      <p className="small muted">Evidence metrics: {factor.evidence_ids.join(', ')}</p>
      <button
        className="text-link brief-chat-link"
        onClick={() => openChat('Explain the applied parameters')}
      >
        Inspect applied parameters and evidence <ArrowUpRight size={13} />
      </button>
    </details>
  );
}
