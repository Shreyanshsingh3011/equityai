'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  ArrowUpRight,
  BookOpen,
  CheckCheck,
  FilePlus2,
  ShieldCheck,
  FlaskConical,
} from 'lucide-react';
import { api, number } from '@/lib/api';
import type { Stock } from '@/lib/types';
import { useAlpha, useQuery, PageTitle, Panel, Empty, Loading, ErrorState } from './shared';

export type Source = {
  available: boolean;
  title?: string;
  published_on?: string;
  url?: string;
  page?: number;
  excerpt?: string;
  reader_path?: string;
  illustrative?: boolean;
};
type Observation = {
  id: string;
  metric: string;
  value: string;
  normalized_value: string;
  scale: string;
  currency: string;
  scope: string;
  frequency: string;
  period_start: string;
  period_end: string;
  document_id: string;
  document_kind: string;
  page: number;
  excerpt: string;
  status: string;
  source_family: string;
  content_hash: string;
  supersedes_id: string | null;
  review_history: { decision: string; at: string; note?: string; method?: string }[];
  source: Source;
};
type SourceDocument = {
  id: string;
  title: string;
  symbol: string;
  period_end: string | null;
  excerpts?: { page: number; text: string }[];
  pages?: { page: number; text: string }[];
};
type Workspace = {
  scope: string;
  currency: string;
  frequency: string;
  status: string;
  symbol: string;
  source_family: string;
  illustrative: boolean;
  period: string[] | null;
  previous_period: string[] | null;
  year_ago_period: string[] | null;
  available_periods: string[][];
  source_version: string;
  notice: string;
  quality_notice: string;
  disclaimer: string;
  rows: {
    metric: string;
    label: string;
    current: number | null;
    previous: number | null;
    year_ago: number | null;
    sequential: { percent: number | null; reason: string | null };
    yearly: { percent: number | null; reason: string | null };
    observations: Record<string, Observation | null>;
  }[];
  quality_checks: {
    id: string;
    label: string;
    status: string;
    detail: string;
    formula: string;
    sources: Source[];
  }[];
};
const metrics = [
  ['revenue', 'Revenue'],
  ['operating_profit', 'Operating profit'],
  ['net_income', 'Net income'],
  ['cfo', 'Operating cash flow'],
  ['receivables', 'Closing trade receivables'],
  ['inventory', 'Closing inventory'],
];
const labels = Object.fromEntries(metrics);
type Draft = {
  metric: string;
  value: string;
  scale: string;
  currency: string;
  scope: string;
  frequency: string;
  period_start: string;
  period_end: string;
  document_id: string;
  document_kind: string;
  page: number;
  excerpt: string;
  supersedes_id: string | null;
};
const blank: Draft = {
  metric: 'revenue',
  value: '',
  scale: 'millions',
  currency: 'INR',
  scope: 'consolidated',
  frequency: 'quarterly',
  period_start: '',
  period_end: '',
  document_id: '',
  document_kind: 'research_document',
  page: 1,
  excerpt: '',
  supersedes_id: null,
};

export default function EarningsPage({ symbol: fixedSymbol }: { symbol?: string }) {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [symbol, setSymbol] = useState(fixedSymbol || 'TCS'),
    [error, setError] = useState('');
  const companies = useQuery<{ items: Stock[] }>(fixedSymbol ? null : '/instruments?limit=100');
  useEffect(() => {
    if (!fixedSymbol) {
      const s = new URLSearchParams(window.location.search).get('symbol');
      if (s) setSymbol(s);
    }
  }, [fixedSymbol]);
  if (!sessionReady) return <Loading />;
  const selected = fixedSymbol || symbol;
  return (
    <div className="earnings-workspace">
      {!fixedSymbol && (
        <PageTitle
          eyebrow="EVIDENCE BEFORE CONCLUSIONS"
          title="Understand the quarter."
          description="Review statement figures, compare matching periods and see what deserves a closer look."
        />
      )}
      {!fixedSymbol && (
        <label className="field earnings-company">
          Research company
          <select
            aria-label="Research company"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {companies.data?.items.map((s) => (
              <option key={s.symbol} value={s.symbol}>
                {s.symbol} · {s.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {!user ? (
        <Empty
          title="Your financial evidence stays private."
          description="Sign in to review your own sources. Shared market scores remain separate from this statement workspace."
          action={
            <>
              <Link className="btn primary" href="/account">
                Sign in
              </Link>
              <button
                className="btn"
                onClick={() => ensureSession().catch((e) => setError(e.message))}
              >
                Try a private workspace
              </button>
            </>
          }
        />
      ) : (
        <PrivateEarnings key={user.id + ':' + selected} symbol={selected} />
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

function PrivateEarnings({ symbol }: { symbol: string }) {
  const { notify } = useAlpha();
  const [scope, setScope] = useState('consolidated'),
    [currency, setCurrency] = useState('INR'),
    [frequency, setFrequency] = useState('quarterly'),
    [family, setFamily] = useState('account_supplied');
  const [section, setSection] = useState('results'),
    [draft, setDraft] = useState<Draft | null>(null),
    [review, setReview] = useState<{ observation: Observation; decision: string } | null>(null),
    [note, setNote] = useState(''),
    [confirmed, setConfirmed] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [removeId, setRemoveId] = useState('');
  const observations = useQuery<{ items: Observation[]; notice: string }>(
    '/financial-evidence/observations?symbol=' + encodeURIComponent(symbol),
  );
  const params = new URLSearchParams({ symbol, scope, currency, frequency, source_family: family });
  const workspace = useQuery<Workspace>('/financial-evidence/workspace?' + params);
  function refresh() {
    observations.reload();
    workspace.reload();
  }
  async function action(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await work();
      refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const all = observations.data?.items || [],
    pending = all.filter((v) => v.status === 'candidate').length;
  return (
    <>
      <div className="pilot-hero earnings-hero">
        <div>
          <span className="eyebrow">
            {family === 'illustrative'
              ? 'SYNTHETIC WORKED EXAMPLE'
              : 'YOUR PRIVATE STATEMENT RESEARCH'}
          </span>
          <h2>The figures. The changes. The evidence.</h2>
          <p>
            Only reviewed observations enter this workspace. Every comparison keeps its reporting
            period, scope and source. Personal review is separate from independent validation.
          </p>
        </div>
        <ShieldCheck size={38} aria-hidden="true" />
      </div>
      <div className="earnings-actions">
        <Link className="text-link" href={'/commitments?symbol=' + encodeURIComponent(symbol)}>
          Track management statements ↗
        </Link>
        <Link className="text-link" href={'/valuation-lab?symbol=' + encodeURIComponent(symbol)}>
          Explore valuation assumptions ↗
        </Link>
        <div className="tabs" role="group" aria-label="Earnings workspace views">
          <button
            className={section === 'results' ? 'active' : ''}
            onClick={() => setSection('results')}
          >
            Earnings & quality
          </button>
          <button
            className={section === 'observations' ? 'active' : ''}
            onClick={() => setSection('observations')}
          >
            Observation review{pending > 0 ? ` · ${pending} pending` : ''}
          </button>
        </div>
        <button
          className="btn primary"
          onClick={() => {
            setDraft({ ...blank });
            setSection('observations');
          }}
        >
          <FilePlus2 size={15} />
          Add an observation
        </button>
      </div>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {workspace.error && <ErrorState message={workspace.error} retry={workspace.reload} />}
      {section === 'results' && (
        <>
          <div className="earnings-filters">
            <label className="field">
              Reporting scope
              <select
                aria-label="Reporting scope"
                value={scope}
                onChange={(e) => setScope(e.target.value)}
              >
                <option value="consolidated">Consolidated</option>
                <option value="standalone">Standalone</option>
              </select>
            </label>
            <label className="field">
              Period basis
              <select
                aria-label="Period basis"
                value={frequency}
                onChange={(e) => setFrequency(e.target.value)}
              >
                <option value="quarterly">Quarterly</option>
                <option value="annual">Annual</option>
              </select>
            </label>
            <label className="field">
              Statement currency
              <select
                aria-label="Statement currency"
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
              >
                <option>INR</option>
                <option>USD</option>
              </select>
            </label>
            <label className="field">
              Evidence collection
              <select
                aria-label="Evidence collection"
                value={family}
                onChange={(e) => setFamily(e.target.value)}
              >
                <option value="account_supplied">My supplied sources</option>
                <option value="illustrative">Synthetic example sources</option>
              </select>
            </label>
          </div>
          {workspace.loading ? (
            <Loading />
          ) : (
            workspace.data && (
              <Results
                value={workspace.data}
                currency={currency}
                onAdd={() => {
                  setDraft({ ...blank, currency, scope, frequency });
                  setSection('observations');
                }}
              />
            )
          )}
          {symbol === 'TCS' && (
            <Panel
              title="Learn the workflow with an example"
              sub="Adds 30 synthetic observations and five source references to your private workspace. These are invented exercise figures, not TCS financial statements."
            >
              <div className="earnings-body">
                <button
                  className="btn"
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      await api('/financial-evidence/worked-example', {});
                      setFamily('illustrative');
                      notify(
                        'Synthetic exercise added privately. No real-company analysis was created.',
                      );
                    })
                  }
                >
                  <FlaskConical size={15} />
                  Explore a synthetic example
                </button>
              </div>
            </Panel>
          )}
        </>
      )}
      {section === 'observations' && (
        <>
          {draft && (
            <ObservationForm
              key={draft.supersedes_id || 'new'}
              symbol={symbol}
              initial={draft}
              busy={busy}
              onCancel={() => setDraft(null)}
              onSave={(body) =>
                action(async () => {
                  await api('/financial-evidence/observations', { symbol, ...body });
                  setDraft(null);
                  notify(
                    'Candidate saved. Review its value, unit and reporting period before using it.',
                  );
                })
              }
            />
          )}
          {review && (
            <Panel
              title={
                review.decision === 'reviewed'
                  ? 'Review the original before accepting'
                  : review.decision === 'withdrawn'
                    ? 'Withdraw this observation'
                    : 'Reject this candidate'
              }
            >
              <form
                className="earnings-body"
                onSubmit={(e) => {
                  e.preventDefault();
                  action(async () => {
                    await api(
                      '/financial-evidence/observations/' +
                        encodeURIComponent(review.observation.id) +
                        '/review',
                      {
                        expected_hash: review.observation.content_hash,
                        decision: review.decision,
                        confirmed,
                        note,
                      },
                    );
                    setReview(null);
                    setNote('');
                    setConfirmed(false);
                    notify('Review recorded. Earlier values are not silently restored.');
                  });
                }}
              >
                <SourceEvidence source={review.observation.source} />
                <p>
                  <strong>
                    {labels[review.observation.metric]}: {review.observation.value}{' '}
                    {review.observation.currency} {review.observation.scale}
                  </strong>{' '}
                  · {review.observation.scope} · {review.observation.period_start} to{' '}
                  {review.observation.period_end}
                </p>
                <label className="field">
                  Review note
                  <textarea
                    required
                    minLength={8}
                    maxLength={1000}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="Record what you checked or why this observation needs to be rejected or withdrawn."
                  />
                </label>
                <label className="earnings-confirm">
                  <input
                    type="checkbox"
                    required
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />
                  I checked the original source, value, sign, unit, period and reporting scope. This
                  is my personal review.
                </label>
                <div className="earnings-actions">
                  <button className="btn primary" disabled={busy || !confirmed}>
                    Record review
                  </button>
                  <button type="button" className="btn" onClick={() => setReview(null)}>
                    Cancel review
                  </button>
                </div>
              </form>
            </Panel>
          )}
          <Panel
            title="Observation register"
            sub="Candidates are excluded from calculations. Corrections preserve the previous value; deleting a current value never revives an earlier one."
          >
            {observations.error ? (
              <ErrorState message={observations.error} retry={observations.reload} />
            ) : observations.loading ? (
              <Loading />
            ) : all.length === 0 ? (
              <Empty
                title="Start with a source and one figure."
                description="Add a reference or upload a text PDF, then record the metric, unit, period and exact excerpt."
                action={
                  <Link className="btn" href={'/documents?symbol=' + encodeURIComponent(symbol)}>
                    Open document room <ArrowUpRight size={14} />
                  </Link>
                }
              />
            ) : (
              <div className="earnings-register">
                {all.toReversed().map((v) => (
                  <article key={v.id} className="earnings-observation">
                    <div className="earnings-actions">
                      <div>
                        <span className={'earnings-state ' + v.status}>
                          {v.status === 'reviewed'
                            ? v.source_family === 'illustrative'
                              ? 'Synthetic exercise'
                              : 'Personally reviewed'
                            : v.status}
                        </span>
                        <h3>
                          {labels[v.metric]} · {v.value} {v.currency} {v.scale}
                        </h3>
                        <p className="small muted">
                          {v.period_start} → {v.period_end} · {v.frequency} · {v.scope}
                        </p>
                      </div>
                    </div>
                    <details>
                      <summary>Source and review history</summary>
                      <SourceEvidence source={v.source} />
                      {v.review_history.map((r, i) => (
                        <p key={i} className="small">
                          {r.decision} · {r.at} · {r.method?.replaceAll('_', ' ')}
                          <br />
                          {r.note}
                        </p>
                      ))}
                    </details>
                    <div className="earnings-actions">
                      {(v.status === 'candidate'
                        ? ['reviewed', 'rejected']
                        : v.status === 'reviewed'
                          ? ['withdrawn']
                          : []
                      ).map((decision) => (
                        <button
                          key={decision}
                          className="btn"
                          disabled={busy}
                          onClick={() => {
                            setReview({ observation: v, decision });
                            setNote('');
                            setConfirmed(false);
                          }}
                        >
                          {decision === 'reviewed'
                            ? 'Review observation'
                            : decision === 'rejected'
                              ? 'Reject candidate'
                              : 'Withdraw observation'}
                        </button>
                      ))}
                      {v.status === 'reviewed' && (
                        <button
                          className="btn"
                          disabled={busy}
                          onClick={() => {
                            setDraft({
                              ...blank,
                              metric: v.metric,
                              value: v.value,
                              scale: v.scale,
                              currency: v.currency,
                              scope: v.scope,
                              frequency: v.frequency,
                              period_start: v.period_start,
                              period_end: v.period_end,
                              document_id: v.document_id,
                              document_kind: v.document_kind,
                              page: v.page,
                              excerpt: v.excerpt,
                              supersedes_id: v.id,
                            });
                            setReview(null);
                          }}
                        >
                          Create correction
                        </button>
                      )}
                      <button
                        className="btn"
                        disabled={busy}
                        onClick={() => {
                          if (removeId !== v.id) setRemoveId(v.id);
                          else
                            action(async () => {
                              await api(
                                '/financial-evidence/observations/' + encodeURIComponent(v.id),
                                undefined,
                                'DELETE',
                              );
                              setRemoveId('');
                            });
                        }}
                      >
                        {removeId === v.id ? 'Confirm removal' : 'Remove observation'}
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </Panel>
        </>
      )}
      <p className="small muted">
        Account-private calculations only. No source is fetched or authenticated here. No paid data
        or AI service is used. Ordinary PDF figure notes and shared market scores remain separate.
      </p>
      <p className="stock-chat-risk">
        {workspace.data?.disclaimer ||
          'Investments in securities are subject to market risk. You may lose capital.'}
      </p>
    </>
  );
}

function Results({
  value,
  currency,
  onAdd,
}: {
  value: Workspace;
  currency: string;
  onAdd: () => void;
}) {
  function display(v: number | null) {
    return v == null ? '—' : number(v / 1000000, 3);
  }
  return (
    <>
      {value.status !== 'available' ? (
        <Empty
          title="Reviewed evidence comes first."
          description="No accepted observations match this collection, currency, reporting scope and period basis. Add and review source figures, or explore the separate synthetic example below."
          action={
            <button className="btn" onClick={onAdd}>
              Add source-backed figures
            </button>
          }
        />
      ) : (
        <>
          {value.illustrative && (
            <p className="notice">
              <strong>Synthetic exercise only.</strong> These numbers illustrate the workflow and
              are not reported company results.
            </p>
          )}
          <Panel
            title="Quarterly and annual comparisons"
            sub={`Amounts in ${currency} millions. Latest reviewed period: ${value.period?.join(' to ')}. Missing observations remain unavailable.`}
          >
            <div
              className="table-wrap"
              tabIndex={0}
              role="region"
              aria-label="Scrollable statement comparison"
            >
              <table className="earnings-table">
                <caption className="sr-only">
                  Reviewed statement comparisons, {currency} millions
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Observation</th>
                    <th scope="col">Latest reviewed</th>
                    <th scope="col">Previous period</th>
                    <th scope="col">Year-ago period</th>
                    <th scope="col">Sequential change</th>
                    <th scope="col">Year-on-year change</th>
                  </tr>
                </thead>
                <tbody>
                  {value.rows.map((row) => (
                    <tr key={row.metric}>
                      <th scope="row">{row.label}</th>
                      <td>{display(row.current)}</td>
                      <td>{display(row.previous)}</td>
                      <td>{display(row.year_ago)}</td>
                      <td title={row.sequential.reason || undefined}>
                        {row.sequential.percent == null
                          ? '—'
                          : number(row.sequential.percent) + '%'}
                      </td>
                      <td title={row.yearly.reason || undefined}>
                        {row.yearly.percent == null ? '—' : number(row.yearly.percent) + '%'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="earnings-body">
              <p className="small muted">
                Previous: {value.previous_period?.join(' to ') || 'No contiguous comparable period'}
                . Year ago: {value.year_ago_period?.join(' to ') || 'No comparable period'}.
                Percentage growth requires a positive baseline. Closing balances are labelled
                separately from period flows.
              </p>
              <details>
                <summary>Inspect observations, periods and source pages</summary>
                {value.rows.map((row) => (
                  <div key={row.metric} className="earnings-source-row">
                    <h3>{row.label}</h3>
                    {Object.entries(row.observations).map(([name, obs]) =>
                      obs ? (
                        <div key={name}>
                          <strong>
                            {name.replaceAll('_', ' ')} · {obs.period_start} to {obs.period_end}
                          </strong>
                          <SourceEvidence source={obs.source} />
                        </div>
                      ) : null,
                    )}
                  </div>
                ))}
              </details>
            </div>
          </Panel>
          <Panel
            title="What deserves a closer look?"
            sub="Transparent review cues with supporting observations. A cue does not establish fraud, business quality or an instruction to trade."
          >
            <div className="earnings-cues">
              {value.quality_checks.map((cue) => (
                <article key={cue.id} className={'earnings-cue ' + cue.status}>
                  <span className="earnings-state">
                    {cue.status === 'review'
                      ? 'Review condition met'
                      : cue.status === 'within_rule'
                        ? 'Within this rule'
                        : 'Evidence unavailable'}
                  </span>
                  <h3>{cue.label}</h3>
                  <p>{cue.detail}</p>
                  <details>
                    <summary>Formula and supporting evidence</summary>
                    <p className="small">{cue.formula}</p>
                    {cue.sources.map((source, i) => (
                      <SourceEvidence key={i} source={source} />
                    ))}
                  </details>
                </article>
              ))}
            </div>
            <div className="earnings-body small muted">{value.quality_notice}</div>
          </Panel>
        </>
      )}
      {value.status === 'available' && (
        <EvidenceChat
          key={value.source_version + value.scope + value.currency + value.frequency}
          workspace={value}
        />
      )}
      <p className="small muted">{value.notice}</p>
    </>
  );
}

function EvidenceChat({ workspace }: { workspace: Workspace }) {
  const [question, setQuestion] = useState('Is profit backed by cash?'),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [answer, setAnswer] = useState<{
      status: string;
      answer: string[];
      sources: Source[];
      disclaimer: string;
      evidence_hash: string;
    } | null>(null);
  async function ask(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setAnswer(null);
    try {
      setAnswer(
        await api('/financial-evidence/explain', {
          symbol: workspace.symbol,
          scope: workspace.scope,
          currency: workspace.currency,
          frequency: workspace.frequency,
          source_family: workspace.source_family,
          source_version: workspace.source_version,
          question,
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Panel
      title="Ask this financial evidence"
      sub="Answers use only this reviewed collection, with its exact source version. No paid model is used."
    >
      <div className="earnings-body">
        <form onSubmit={ask}>
          <label className="field">
            Question about reviewed statements
            <input
              required
              minLength={3}
              maxLength={500}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
            />
          </label>
          <div className="earnings-actions">
            <button className="btn primary" disabled={busy}>
              {busy ? 'Checking evidence…' : 'Explain with sources'}
            </button>
            <span className="small muted">
              Try cash conversion, revenue changes or margin changes.
            </span>
          </div>
        </form>
        {error && <p role="alert">{error}</p>}
        {answer && (
          <div role="region" aria-label="Reviewed financial evidence answer">
            <span className="earnings-state">{answer.status.replaceAll('_', ' ')}</span>
            {answer.answer.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
            <details>
              <summary>Supporting sources</summary>
              {answer.sources.map((source, i) => (
                <SourceEvidence key={i} source={source} />
              ))}
              <p className="small muted">Evidence receipt: {answer.evidence_hash}</p>
            </details>
            <p className="small">{answer.disclaimer}</p>
          </div>
        )}
      </div>
    </Panel>
  );
}

export function SourceEvidence({ source }: { source: Source }) {
  if (!source.available)
    return (
      <p className="notice">Source unavailable. This observation cannot enter calculations.</p>
    );
  return (
    <div className="earnings-source">
      <p>
        <BookOpen size={14} aria-hidden="true" /> <strong>{source.title}</strong> · page{' '}
        {source.page} · published {source.published_on}
      </p>
      <blockquote>{source.excerpt}</blockquote>
      <div className="earnings-actions">
        {source.reader_path && (
          <Link className="text-link" href={source.reader_path}>
            Inspect source library <ArrowUpRight size={13} />
          </Link>
        )}
        {source.url && (
          <a className="text-link" href={source.url} target="_blank" rel="noopener noreferrer">
            Recorded source link <ArrowUpRight size={13} />
          </a>
        )}
      </div>
      <p className="small muted">
        {source.illustrative
          ? 'Synthetic example, not real-company evidence.'
          : 'Account-supplied reference. Publisher and reported figures are not independently authenticated.'}
      </p>
    </div>
  );
}

function ObservationForm({
  symbol,
  initial,
  busy,
  onSave,
  onCancel,
}: {
  symbol: string;
  initial: Draft;
  busy: boolean;
  onSave: (value: Draft) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState(initial);
  const references = useQuery<{ items: SourceDocument[] }>(
    '/documents?symbol=' + encodeURIComponent(symbol),
  );
  const pdfs = useQuery<{ items: SourceDocument[] }>(
    '/pdf-documents?symbol=' + encodeURIComponent(symbol),
  );
  const pdf = useQuery<SourceDocument>(
    form.document_kind === 'pdf_document' && form.document_id
      ? '/pdf-documents/' + encodeURIComponent(form.document_id)
      : null,
  );
  const docs = [
    ...(references.data?.items || []).map((d) => ({ ...d, kind: 'research_document' })),
    ...(pdfs.data?.items || []).map((d) => ({ ...d, kind: 'pdf_document' })),
  ];
  const selected = docs.find((d) => d.id === form.document_id);
  const excerpts =
    selected?.kind === 'pdf_document'
      ? pdf.data?.pages
          ?.flatMap((p) =>
            p.text
              .split('\n')
              .filter((t) => t.trim().length > 1)
              .map((t) => ({ page: p.page, text: t.slice(0, 2000) })),
          )
          .slice(0, 100)
      : selected?.excerpts;
  function update<K extends keyof Draft>(key: K, value: Draft[K]) {
    setForm((v) => ({ ...v, [key]: value }));
  }
  return (
    <Panel
      title={
        initial.supersedes_id ? 'Create an explicit correction' : 'Record a source-backed candidate'
      }
      sub="Values enter comparisons only after a separate review. Copy the exact excerpt, then check the amount, sign, unit and reporting scope."
    >
      <form
        className="earnings-body"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(form);
        }}
      >
        {(references.error || pdfs.error || pdf.error) && (
          <p role="alert">{references.error || pdfs.error || pdf.error}</p>
        )}
        <label className="field">
          Source document
          <select
            aria-label="Source document"
            required
            value={form.document_id}
            onChange={(e) => {
              const d = docs.find((v) => v.id === e.target.value);
              setForm((v) => ({
                ...v,
                document_id: e.target.value,
                document_kind: d?.kind || 'research_document',
                excerpt: '',
                page: 1,
              }));
            }}
          >
            <option value="">Choose a private source</option>
            {docs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.title} · {d.kind === 'pdf_document' ? 'PDF' : 'reference'}
              </option>
            ))}
          </select>
        </label>
        <div className="earnings-actions">
          <Link className="text-link" href={'/documents?symbol=' + encodeURIComponent(symbol)}>
            Add a reference <ArrowUpRight size={13} />
          </Link>
          <Link className="text-link" href={'/pdf-reader?symbol=' + encodeURIComponent(symbol)}>
            Upload a PDF <ArrowUpRight size={13} />
          </Link>
        </div>
        {excerpts && excerpts.length > 0 && (
          <details>
            <summary>Choose an exact source excerpt</summary>
            <div className="earnings-excerpts">
              {excerpts.map((p, i) => (
                <button
                  type="button"
                  key={i}
                  onClick={() => setForm((v) => ({ ...v, page: p.page, excerpt: p.text }))}
                >
                  <strong>Page {p.page}</strong> · {p.text}
                </button>
              ))}
            </div>
          </details>
        )}
        <div className="earnings-form-grid">
          <label className="field">
            Financial observation
            <select
              aria-label="Financial observation"
              value={form.metric}
              onChange={(e) => update('metric', e.target.value)}
            >
              {metrics.map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Reported amount
            <input
              required
              inputMode="decimal"
              value={form.value}
              onChange={(e) => update('value', e.target.value)}
              placeholder="As reported, without separators"
            />
          </label>
          <label className="field">
            Currency
            <select
              aria-label="Currency"
              value={form.currency}
              onChange={(e) => update('currency', e.target.value)}
            >
              <option>INR</option>
              <option>USD</option>
            </select>
          </label>
          <label className="field">
            Reported unit multiplier
            <select
              aria-label="Reported unit multiplier"
              value={form.scale}
              onChange={(e) => update('scale', e.target.value)}
            >
              {['units', 'thousands', 'lakhs', 'millions', 'crores'].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label className="field">
            Observation reporting scope
            <select
              aria-label="Observation reporting scope"
              value={form.scope}
              onChange={(e) => update('scope', e.target.value)}
            >
              <option value="consolidated">Consolidated</option>
              <option value="standalone">Standalone</option>
            </select>
          </label>
          <label className="field">
            Observation period basis
            <select
              aria-label="Observation period basis"
              value={form.frequency}
              onChange={(e) => update('frequency', e.target.value)}
            >
              <option value="quarterly">Quarterly</option>
              <option value="annual">Annual</option>
              <option value="ytd">Year to date · excluded from quarterly comparisons</option>
            </select>
          </label>
          <label className="field">
            Period starts
            <input
              required
              type="date"
              value={form.period_start}
              onChange={(e) => update('period_start', e.target.value)}
            />
          </label>
          <label className="field">
            Period ends
            <input
              required
              type="date"
              value={form.period_end}
              onChange={(e) => update('period_end', e.target.value)}
            />
          </label>
          <label className="field">
            Source page
            <input
              required
              type="number"
              min="1"
              max="10000"
              value={form.page}
              onChange={(e) => update('page', Number(e.target.value))}
            />
          </label>
        </div>
        <label className="field">
          Exact supporting excerpt
          <textarea
            required
            minLength={2}
            maxLength={2000}
            value={form.excerpt}
            onChange={(e) => update('excerpt', e.target.value)}
          />
        </label>
        <p className="small muted">
          The excerpt must match the saved source page. Matching text does not automatically verify
          the typed number or the source publisher. Receivables and inventory are closing balances;
          cash flow must cover the stated period.
        </p>
        <div className="earnings-actions">
          <button className="btn primary" disabled={busy}>
            <CheckCheck size={15} />
            Save candidate
          </button>
          <button className="btn" type="button" onClick={onCancel}>
            Cancel candidate
          </button>
        </div>
      </form>
    </Panel>
  );
}
