'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { BookOpen, Plus, RefreshCw } from 'lucide-react';
import { api, number } from '@/lib/api';
import type { Stock } from '@/lib/types';
import { useAlpha, useQuery, PageTitle, Panel, Loading, Empty, ErrorState } from './shared';
import { SourceEvidence, type Source } from './earnings-workspace';
import SourcePicker, { type CitationInput } from './research-source-picker';
type Target = {
  metric: string;
  operator: string;
  value: string;
  scale: string;
  currency: string;
  scope: string;
  frequency: string;
  period_start: string;
  period_end: string;
};
type Actual = {
  id: string;
  value: string;
  scale: string;
  currency: string;
  document_id: string;
  document_kind: string;
  page: number;
  excerpt: string;
  content_hash: string;
  source: Source;
};
type Assessment = {
  id: string;
  decision: string;
  note: string;
  created_at: string;
  evidence_current: boolean;
  source: Source;
};
type Commitment = {
  id: string;
  label: string;
  speaker: string;
  category: string;
  statement_on: string;
  due_on: string;
  status: string;
  version: string;
  current_decision: string;
  needs_review: boolean;
  target: Target | null;
  target_condition: boolean | null;
  actual: Actual | null;
  source: Source;
  assessments: Assessment[];
  archive_reason?: string;
};
const citation: CitationInput = {
  document_id: '',
  document_kind: 'research_document',
  page: 1,
  excerpt: '',
};
const targetDefault: Target = {
  metric: 'revenue',
  operator: 'gte',
  value: '',
  scale: 'millions',
  currency: 'INR',
  scope: 'consolidated',
  frequency: 'annual',
  period_start: '',
  period_end: '',
};
const metrics = [
  ['revenue', 'Revenue'],
  ['operating_profit', 'Operating profit'],
  ['net_income', 'Net income'],
  ['cfo', 'Operating cash flow'],
  ['receivables', 'Closing trade receivables'],
  ['inventory', 'Closing inventory'],
];
export default function ManagementCommitments() {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [symbol, setSymbol] = useState('TCS'),
    [error, setError] = useState('');
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  useEffect(() => {
    const s = new URLSearchParams(window.location.search).get('symbol');
    if (s) setSymbol(s);
  }, []);
  if (!sessionReady) return <Loading />;
  return (
    <div className="global-research">
      <PageTitle
        eyebrow="FOLLOW THE ORIGINAL STATEMENT"
        title="What was said. What happened."
        description="Keep management guidance and aspirations beside dated source evidence and your own outcome reviews."
      />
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
      {!user ? (
        <Empty
          title="Your statement tracker stays private."
          description="Sign in to record exact statements, review deadlines and later evidence. Nothing here assigns an honesty score to management."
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
        <PrivateTracker key={user.id + ':' + symbol} symbol={symbol} />
      )}{' '}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
function PrivateTracker({ symbol }: { symbol: string }) {
  const { notify } = useAlpha(),
    query = useQuery<{ items: Commitment[]; notice: string; disclaimer: string }>(
      '/commitments?symbol=' + encodeURIComponent(symbol),
    );
  const [creating, setCreating] = useState(false),
    [assessing, setAssessing] = useState<Commitment | null>(null),
    [archiving, setArchiving] = useState<Commitment | null>(null),
    [reason, setReason] = useState(''),
    [remove, setRemove] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  async function action(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await work();
      query.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const items = query.data?.items || [];
  return (
    <>
      <div className="pilot-hero">
        <div>
          <span className="eyebrow">SOURCE-LED FOLLOW-THROUGH</span>
          <h2>A statement is the start of a review.</h2>
          <p>
            Preserve the wording, who said it and when. Compare a numeric target only with matching
            reviewed observations. Record your interpretation with supporting evidence.
          </p>
        </div>
        <BookOpen size={36} aria-hidden="true" />
      </div>
      <div className="stats-row three">
        <div className="stat">
          <span>Open statements</span>
          <strong>{items.filter((v) => v.status === 'open').length}</strong>
        </div>
        <div className="stat">
          <span>Need a review</span>
          <strong>{items.filter((v) => v.needs_review).length}</strong>
        </div>
        <div className="stat">
          <span>With outcome evidence</span>
          <strong>{items.filter((v) => v.assessments.length).length}</strong>
        </div>
      </div>
      <div className="earnings-actions">
        <button
          className="btn primary"
          onClick={() => {
            setCreating(true);
            setAssessing(null);
          }}
        >
          <Plus size={15} />
          Record a statement
        </button>
        <Link className="btn" href={'/earnings?symbol=' + encodeURIComponent(symbol)}>
          Reviewed financial outcomes ↗
        </Link>
        <button className="btn" disabled={busy} onClick={query.reload}>
          <RefreshCw size={14} />
          Refresh statements
        </button>
      </div>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {creating && (
        <StatementForm
          symbol={symbol}
          busy={busy}
          cancel={() => setCreating(false)}
          save={(body) =>
            action(async () => {
              await api('/commitments', body);
              setCreating(false);
              notify('Statement saved with its original source.');
            })
          }
        />
      )}{' '}
      {assessing && (
        <OutcomeForm
          key={assessing.version}
          symbol={symbol}
          commitment={assessing}
          busy={busy}
          cancel={() => setAssessing(null)}
          save={(body) =>
            action(async () => {
              await api('/commitments/' + encodeURIComponent(assessing.id) + '/assess', body);
              setAssessing(null);
              notify('Personal outcome review added. Earlier reviews remain in the history.');
            })
          }
        />
      )}{' '}
      {archiving && (
        <Panel title="Archive this statement">
          <form
            className="earnings-body"
            onSubmit={(e) => {
              e.preventDefault();
              action(async () => {
                await api('/commitments/' + encodeURIComponent(archiving.id) + '/archive', {
                  expected_version: archiving.version,
                  reason,
                });
                setArchiving(null);
                setReason('');
              });
            }}
          >
            <p>{archiving.label}</p>
            <label className="field">
              Archive reason
              <textarea
                required
                minLength={8}
                maxLength={1000}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <div className="earnings-actions">
              <button className="btn primary" disabled={busy}>
                Confirm archive
              </button>
              <button className="btn" type="button" onClick={() => setArchiving(null)}>
                Cancel archive
              </button>
            </div>
          </form>
        </Panel>
      )}
      {query.error ? (
        <ErrorState message={query.error} retry={query.reload} />
      ) : query.loading ? (
        <Loading />
      ) : items.length === 0 ? (
        <Empty
          title="Start with an exact statement."
          description="Use a permitted transcript, presentation or filing in your private source library. Record an aspiration separately from formal guidance."
          action={
            <Link className="btn" href={'/documents?symbol=' + encodeURIComponent(symbol)}>
              Open document room ↗
            </Link>
          }
        />
      ) : (
        <div className="commitment-list">
          {items.toReversed().map((v) => (
            <Panel
              key={v.id}
              title={v.label}
              sub={`${v.speaker} · ${v.category} · stated ${v.statement_on} · review by ${v.due_on}`}
            >
              <article className="earnings-body">
                <div className="earnings-actions">
                  <span className="earnings-state">
                    {v.status === 'archived'
                      ? 'Archived'
                      : v.needs_review
                        ? 'Needs review'
                        : v.current_decision.replaceAll('_', ' ')}
                  </span>
                  <span className="small muted">
                    {v.source.illustrative ? 'Synthetic source' : 'Account-supplied source'} ·
                    personal interpretation
                  </span>
                </div>
                <details>
                  <summary>Original statement and target</summary>
                  <SourceEvidence source={v.source} />
                  {v.target && (
                    <p className="global-target">
                      <strong>Target:</strong>{' '}
                      {metrics.find(([id]) => id === v.target?.metric)?.[1]}{' '}
                      {v.target.operator === 'gte' ? '≥' : '≤'} {v.target.value} {v.target.currency}{' '}
                      {v.target.scale} · {v.target.scope} · {v.target.period_start} to{' '}
                      {v.target.period_end}
                    </p>
                  )}
                </details>
                {v.target && (
                  <div className="global-outcome">
                    <h3>Matching reviewed outcome</h3>
                    {v.actual ? (
                      <>
                        <p>
                          {v.actual.value} {v.actual.currency} {v.actual.scale} · target condition{' '}
                          {v.target_condition ? 'met' : 'not met'}. This numeric comparison is
                          separate from assessing the statement.
                        </p>
                        <details>
                          <summary>Outcome observation source</summary>
                          <SourceEvidence source={v.actual.source} />
                        </details>
                      </>
                    ) : (
                      <p className="muted">
                        No matching current reviewed observation. Period, scope, currency and source
                        collection must all match.
                      </p>
                    )}
                  </div>
                )}
                <details>
                  <summary>Outcome review history · {v.assessments.length}</summary>
                  {v.assessments.length ? (
                    v.assessments.map((a) => (
                      <div key={a.id} className="global-review">
                        <span className="earnings-state">
                          {a.decision.replaceAll('_', ' ')} ·{' '}
                          {a.evidence_current ? 'evidence current' : 'evidence changed — reassess'}
                        </span>
                        <p>{a.note}</p>
                        <p className="small muted">Personal review · {a.created_at}</p>
                        <SourceEvidence source={a.source} />
                      </div>
                    ))
                  ) : (
                    <p>No outcome review has been recorded.</p>
                  )}
                </details>
                {v.archive_reason && <p className="small">Archived: {v.archive_reason}</p>}
                <div className="earnings-actions">
                  {v.status === 'open' && (
                    <>
                      <button
                        className="btn primary"
                        disabled={busy}
                        onClick={() => {
                          setAssessing(v);
                          setCreating(false);
                        }}
                      >
                        Add outcome review
                      </button>
                      <button
                        className="btn"
                        disabled={busy}
                        onClick={() => {
                          setArchiving(v);
                          setReason('');
                        }}
                      >
                        Archive statement
                      </button>
                    </>
                  )}
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() => {
                      if (remove !== v.id) setRemove(v.id);
                      else
                        action(async () => {
                          await api(
                            '/commitments/' + encodeURIComponent(v.id),
                            undefined,
                            'DELETE',
                          );
                          setRemove('');
                        });
                    }}
                  >
                    {remove === v.id ? 'Confirm statement removal' : 'Remove statement'}
                  </button>
                </div>
              </article>
            </Panel>
          ))}
        </div>
      )}
      <p className="small muted">{query.data?.notice}</p>
      <p className="stock-chat-risk">
        {query.data?.disclaimer ||
          'Investments in securities are subject to market risk. You may lose capital.'}
      </p>
    </>
  );
}
function StatementForm({
  symbol,
  busy,
  cancel,
  save,
}: {
  symbol: string;
  busy: boolean;
  cancel: () => void;
  save: (body: unknown) => void;
}) {
  const [source, setSource] = useState(citation),
    [label, setLabel] = useState(''),
    [speaker, setSpeaker] = useState(''),
    [category, setCategory] = useState('guidance'),
    [stated, setStated] = useState(''),
    [due, setDue] = useState(''),
    [numeric, setNumeric] = useState(false),
    [target, setTarget] = useState(targetDefault),
    [requestId] = useState(() => crypto.randomUUID());
  function t(key: keyof Target, value: string) {
    setTarget((v) => ({ ...v, [key]: value }));
  }
  return (
    <Panel
      title="Record the original statement"
      sub="Source excerpts must match exactly. This record does not independently authenticate the speaker or interpret the statement."
    >
      <form
        className="earnings-body"
        onSubmit={(e) => {
          e.preventDefault();
          save({
            symbol,
            ...source,
            request_id: requestId,
            label,
            speaker,
            category,
            statement_on: stated,
            due_on: due,
            target: numeric ? target : null,
          });
        }}
      >
        <SourcePicker symbol={symbol} value={source} onChange={setSource} />
        <div className="earnings-form-grid">
          <label className="field">
            Statement label
            <input
              required
              minLength={3}
              maxLength={120}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
            />
          </label>
          <label className="field">
            Speaker
            <input
              required
              minLength={2}
              maxLength={100}
              value={speaker}
              onChange={(e) => setSpeaker(e.target.value)}
            />
          </label>
          <label className="field">
            Statement category
            <select
              aria-label="Statement category"
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="guidance">Guidance</option>
              <option value="aspiration">Aspiration</option>
            </select>
          </label>
          <label className="field">
            Statement date
            <input
              required
              type="date"
              value={stated}
              onChange={(e) => setStated(e.target.value)}
            />
          </label>
          <label className="field">
            Review deadline
            <input required type="date" value={due} onChange={(e) => setDue(e.target.value)} />
          </label>
        </div>
        <label className="earnings-confirm">
          <input type="checkbox" checked={numeric} onChange={(e) => setNumeric(e.target.checked)} />
          Record an explicit numeric target
        </label>
        {numeric && (
          <div className="earnings-form-grid">
            <label className="field">
              Target metric
              <select
                aria-label="Target metric"
                value={target.metric}
                onChange={(e) => t('metric', e.target.value)}
              >
                {metrics.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Target condition
              <select
                aria-label="Target condition"
                value={target.operator}
                onChange={(e) => t('operator', e.target.value)}
              >
                <option value="gte">At least</option>
                <option value="lte">At most</option>
              </select>
            </label>
            <label className="field">
              Target amount
              <input
                required
                inputMode="decimal"
                value={target.value}
                onChange={(e) => t('value', e.target.value)}
              />
            </label>
            <label className="field">
              Target currency
              <select
                aria-label="Target currency"
                value={target.currency}
                onChange={(e) => t('currency', e.target.value)}
              >
                <option>INR</option>
                <option>USD</option>
              </select>
            </label>
            <label className="field">
              Target unit
              <select
                aria-label="Target unit"
                value={target.scale}
                onChange={(e) => t('scale', e.target.value)}
              >
                {['units', 'thousands', 'lakhs', 'millions', 'crores'].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label className="field">
              Target scope
              <select
                aria-label="Target scope"
                value={target.scope}
                onChange={(e) => t('scope', e.target.value)}
              >
                <option value="consolidated">Consolidated</option>
                <option value="standalone">Standalone</option>
              </select>
            </label>
            <label className="field">
              Target reporting basis
              <select
                aria-label="Target reporting basis"
                value={target.frequency}
                onChange={(e) => t('frequency', e.target.value)}
              >
                <option value="annual">Annual</option>
                <option value="quarterly">Quarterly</option>
                <option value="ytd">Year to date</option>
              </select>
            </label>
            <label className="field">
              Target period starts
              <input
                required
                type="date"
                value={target.period_start}
                onChange={(e) => t('period_start', e.target.value)}
              />
            </label>
            <label className="field">
              Target period ends
              <input
                required
                type="date"
                value={target.period_end}
                onChange={(e) => t('period_end', e.target.value)}
              />
            </label>
          </div>
        )}
        <div className="earnings-actions">
          <button className="btn primary" disabled={busy}>
            Save statement
          </button>
          <button className="btn" type="button" onClick={cancel}>
            Cancel statement
          </button>
        </div>
      </form>
    </Panel>
  );
}
function OutcomeForm({
  symbol,
  commitment: v,
  busy,
  cancel,
  save,
}: {
  symbol: string;
  commitment: Commitment;
  busy: boolean;
  cancel: () => void;
  save: (body: unknown) => void;
}) {
  const [source, setSource] = useState<CitationInput>(
      v.actual
        ? {
            document_id: v.actual.document_id,
            document_kind: v.actual.document_kind,
            page: v.actual.page,
            excerpt: v.actual.excerpt,
          }
        : citation,
    ),
    [decision, setDecision] = useState(
      v.target
        ? v.actual
          ? v.target_condition
            ? 'met'
            : 'not_met'
          : 'not_assessable'
        : 'not_assessable',
    ),
    [note, setNote] = useState(''),
    [confirmed, setConfirmed] = useState(false),
    [requestId] = useState(() => crypto.randomUUID());
  const linksNumeric = Boolean(v.target && ['met', 'not_met', 'partially_met'].includes(decision));
  return (
    <Panel title="Review the subsequent evidence" sub={v.label}>
      <form
        className="earnings-body"
        onSubmit={(e) => {
          e.preventDefault();
          save({
            ...source,
            request_id: requestId,
            expected_version: v.version,
            decision,
            note,
            confirmed,
            actual_observation_id: linksNumeric ? v.actual?.id || null : null,
          });
        }}
      >
        <SourcePicker symbol={symbol} value={source} onChange={setSource} />
        <label className="field">
          Personal outcome assessment
          <select
            aria-label="Personal outcome assessment"
            value={decision}
            onChange={(e) => setDecision(e.target.value)}
          >
            {['met', 'partially_met', 'not_met', 'changed', 'not_assessable'].map((s) => (
              <option
                key={s}
                value={s}
                disabled={
                  !!v.target && !v.actual && ['met', 'partially_met', 'not_met'].includes(s)
                }
              >
                {s.replaceAll('_', ' ')}
              </option>
            ))}
          </select>
        </label>
        {linksNumeric && (
          <p className="small muted">
            The matching reviewed observation is required. Use its original outcome source; the
            server checks the current observation and target condition again.
          </p>
        )}
        <label className="field">
          Outcome reasoning
          <textarea
            required
            minLength={12}
            maxLength={1500}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <label className="earnings-confirm">
          <input
            required
            type="checkbox"
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
          />
          I reviewed the original statement and subsequent evidence. This is my personal
          interpretation.
        </label>
        <div className="earnings-actions">
          <button className="btn primary" disabled={busy || !confirmed}>
            Save outcome review
          </button>
          <button type="button" className="btn" onClick={cancel}>
            Cancel outcome review
          </button>
        </div>
      </form>
    </Panel>
  );
}
