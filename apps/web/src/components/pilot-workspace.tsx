'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowUpRight, Bell, BookOpen, Check, RefreshCw, ShieldCheck, Trash2 } from 'lucide-react';
import { api, number } from '@/lib/api';
import type { Stock } from '@/lib/types';
import type { FilingThesis } from '@/lib/issuer-filings';
import FilingThesisList from './filing-thesis-list';
import {
  useAlpha,
  useLinkedWorkspaceRow,
  useQuery,
  PageTitle,
  Panel,
  Loading,
  ErrorState,
  Empty,
} from './shared';
export type Briefing = {
  filing_theses?: FilingThesis[];
  board_reviews?: { id: string; title: string; template: string; reason: string }[];
  commitment_reviews?: {
    id: string;
    symbol: string;
    label: string;
    due_on: string;
    current_decision: string;
  }[];
  today: string;
  due_notes: { id: string; symbol: string; title: string; review_on: string }[];
  references: { id: string; symbol: string; title: string; published_on: string; kind: string }[];
  triggered_alerts: { id: string; symbol: string; kind: string; triggered_at?: string | null }[];
  research_changes: {
    symbol: string;
    after_id: string;
    before_id: string;
    changed_observations: number;
    parameter_changes: number;
  }[];
  thesis_checks: {
    id: string;
    symbol: string;
    label: string;
    value: number | null;
    unit: string | null;
    status: string;
    criterion: { metric_id: string; operator: string; threshold: number };
    metric_name: string;
    as_of: string;
    period_end: string | null;
    source_refs: string[];
  }[];
  email_enabled: boolean;
  email_eligible: boolean;
  email_channel: string;
  notice: string;
  disclaimer: string;
};
export default function PersonalBriefing({ embedded = false }: { embedded?: boolean }) {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [error, setError] = useState('');
  if (!sessionReady) return <Loading />;
  return (
    <div className="pilot-briefing">
      {!embedded && (
        <PageTitle
          eyebrow="YOUR NEXT RESEARCH STEP"
          title="A little clarity for today."
          description="Revisit changed research, source documents and the conditions you chose to monitor."
        />
      )}
      {error && <p role="alert">{error}</p>}
      {!user ? (
        <Empty
          title="Your briefing is personal."
          description="Sign in for your own saved research, due notes and thesis conditions."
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
        <BriefingContent key={user.id} />
      )}
    </div>
  );
}
function BriefingContent() {
  const query = useQuery<Briefing>('/briefing'),
    companies = useQuery<{ items: Stock[] }>('/instruments?limit=100'),
    parameters = useQuery<{ metrics: { id: string; name: string; unit: string }[] }>(
      '/stock-chat/parameters',
    );
  const [symbol, setSymbol] = useState('TCS'),
    [metric, setMetric] = useState('04-01'),
    [operator, setOperator] = useState('lte'),
    [threshold, setThreshold] = useState(''),
    [label, setLabel] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  useEffect(() => {
    const value = new URLSearchParams(window.location.search).get('symbol');
    if (value) setSymbol(value);
  }, []);
  async function act(path: string, body?: unknown, method?: string) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api(path, body, method);
      query.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function add(e: React.FormEvent) {
    e.preventDefault();
    await act('/briefing/thesis-rules', {
      symbol,
      label,
      criterion: { metric_id: metric, operator, threshold: Number(threshold) },
    });
  }
  useLinkedWorkspaceRow(query.data, 'condition-');
  useLinkedWorkspaceRow(query.data, 'filing-follow-');
  if (query.error) return <ErrorState message={query.error} retry={query.reload} />;
  if (!query.data) return <Loading />;
  const b = query.data;
  return (
    <>
      <div className="pilot-hero">
        <div>
          <span className="eyebrow">{b.today} · INDIA CALENDAR</span>
          <h2>What deserves another look?</h2>
          <p>{b.notice}</p>
        </div>
        <button className="btn" onClick={query.reload}>
          <RefreshCw size={15} />
          Refresh briefing
        </button>
      </div>
      <FilingThesisList
        theses={b.filing_theses ?? []}
        busy={busy}
        remove={(id) =>
          void act('/issuer-filings/follows/' + encodeURIComponent(id), undefined, 'DELETE')
        }
      />
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <div className="pilot-counts">
        <div>
          <strong>{b.due_notes.length}</strong>
          <span>Research notes due</span>
        </div>
        <div>
          <strong>{b.research_changes.length}</strong>
          <span>Saved research comparisons</span>
        </div>
        <div>
          <strong>
            {b.thesis_checks.filter((r) => r.status === 'review_condition_breached').length}
          </strong>
          <span>Thesis conditions to review</span>
        </div>
      </div>
      <div className="pilot-two">
        <Panel
          title="Changed saved research"
          sub="Compares actual saved snapshots. No fabricated history or news attribution."
        >
          <div className="pilot-panel-body">
            {b.research_changes.length ? (
              b.research_changes.map((r, i) => (
                <Link
                  className="pilot-task"
                  key={r.symbol + ':' + i}
                  href={
                    '/research-changes?symbol=' +
                    encodeURIComponent(r.symbol) +
                    '&after_id=' +
                    encodeURIComponent(r.after_id)
                  }
                >
                  <span>
                    <strong>{r.symbol}</strong>
                    <small>
                      {r.changed_observations} observation/provenance changes ·{' '}
                      {r.parameter_changes} parameter groups
                    </small>
                  </span>
                  <ArrowUpRight size={16} />
                </Link>
              ))
            ) : (
              <p>
                No comparable changed snapshots yet. Save research over time to build your own
                history.
              </p>
            )}
          </div>
        </Panel>
        <Panel title="Research to revisit">
          <div className="pilot-panel-body">
            {b.due_notes.length ? (
              b.due_notes.map((n) => (
                <Link
                  className="pilot-task"
                  key={n.id}
                  href={'/journal?note_id=' + encodeURIComponent(n.id)}
                >
                  <span>
                    <strong>{n.title}</strong>
                    <small>
                      {n.symbol} · review date {n.review_on}
                    </small>
                  </span>
                  <ArrowUpRight size={16} />
                </Link>
              ))
            ) : (
              <p>No active notes are due. Set a review date when you save a thesis.</p>
            )}
            <Link className="btn" href="/journal">
              My research journal
            </Link>
          </div>
        </Panel>
      </div>
      <div className="pilot-two">
        <Panel
          title="My source library"
          sub="Recent saved references and uploaded PDFs, not an automatic filing feed."
        >
          <div className="pilot-panel-body">
            {b.references.length ? (
              b.references.map((r) => (
                <Link
                  className="pilot-task"
                  key={r.id}
                  href={
                    (r.kind === 'pdf_document' ? '/pdf-reader' : '/documents') +
                    '?symbol=' +
                    encodeURIComponent(r.symbol)
                  }
                >
                  <BookOpen size={17} />
                  <span>
                    <strong>{r.title}</strong>
                    <small>
                      {r.symbol} · published {r.published_on} · unverified source
                    </small>
                  </span>
                </Link>
              ))
            ) : (
              <p>No sources saved yet. Start with a company document you can inspect.</p>
            )}
            <Link className="btn" href="/pdf-reader">
              Open PDF reader
            </Link>
          </div>
        </Panel>
        <Panel
          title="Stored alert history"
          sub="Previously triggered records can remain after the original condition changes."
        >
          <div className="pilot-panel-body">
            {b.triggered_alerts.length ? (
              b.triggered_alerts.map((a) => (
                <p key={a.id}>
                  <Bell size={14} /> {a.symbol} · {a.kind} alert
                </p>
              ))
            ) : (
              <p>No triggered alerts are stored.</p>
            )}
            <Link className="btn" href="/reviews/alerts">
              Manage alerts
            </Link>
          </div>
        </Panel>
      </div>
      <Panel
        title="Evidence boards to revisit"
        sub="Recheck a scheduled review or a conclusion whose evidence changed."
      >
        <div className="pilot-panel-body">
          {b.board_reviews?.length ? (
            b.board_reviews.map((v) => (
              <Link
                key={v.id}
                className="pilot-task"
                href={
                  (v.template === 'moat' ? '/moat-notebook' : '/research-grids') +
                  '?board=' +
                  v.id +
                  '&review=changes'
                }
              >
                <div>
                  <strong>{v.title}</strong>
                  <p>{v.reason}</p>
                </div>
                <ArrowUpRight size={16} />
              </Link>
            ))
          ) : (
            <p className="muted">No evidence boards currently need review.</p>
          )}
        </div>
      </Panel>
      <Panel
        title="Management statements to revisit"
        sub="Due reviews and changed outcome evidence from your private statement tracker."
      >
        <div className="pilot-panel-body">
          {b.commitment_reviews?.length ? (
            b.commitment_reviews.map((v) => (
              <p key={v.id}>
                <Link
                  className="text-link"
                  href={'/commitments?symbol=' + encodeURIComponent(v.symbol)}
                >
                  {v.symbol} · {v.label} <ArrowUpRight size={13} />
                </Link>
                <span className="small muted">
                  Review by {v.due_on} · {v.current_decision.replaceAll('_', ' ')}
                </span>
              </p>
            ))
          ) : (
            <p>No management statement reviews are due.</p>
          )}
          <Link className="btn" href="/commitments">
            Open management statements <ArrowUpRight size={14} />
          </Link>
        </div>
      </Panel>
      <Panel
        title="My thesis conditions"
        sub="Your thresholds, evaluated when you open or refresh the briefing. They are review cues, not orders."
      >
        <div className="pilot-panel-body">
          {b.thesis_checks.map((r) => (
            <div className="pilot-task linked-workspace-row" key={r.id} id={`condition-${r.id}`}>
              <ShieldCheck size={18} />
              <span>
                <strong>
                  {r.symbol} · {r.label}
                </strong>
                <small>
                  {r.status.replaceAll('_', ' ')} · observed {number(r.value)} {r.unit || ''}
                  {' · as of '}
                  {r.as_of}
                </small>
                <details>
                  <summary>Applied condition and source</summary>
                  <p>
                    {r.metric_name} {r.criterion.operator === 'gte' ? '≥' : '≤'}{' '}
                    {number(r.criterion.threshold)} {r.unit || ''} · period{' '}
                    {r.period_end || 'unavailable'}
                  </p>
                  {r.source_refs.map((ref, i) => (
                    <code className="library-hash" key={i}>
                      {ref}
                    </code>
                  ))}
                </details>
              </span>
              <button
                className="btn"
                aria-label={'Delete thesis condition ' + r.label}
                disabled={busy}
                onClick={() => act('/briefing/thesis-rules/' + r.id, undefined, 'DELETE')}
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
          <form className="library-form" onSubmit={add}>
            <label>
              Thesis company
              <select
                aria-label="Thesis company"
                value={symbol}
                onChange={(e) => setSymbol(e.target.value)}
              >
                {!companies.data?.items.some((c) => c.symbol === symbol) && (
                  <option>{symbol}</option>
                )}
                {companies.data?.items.map((c) => (
                  <option key={c.symbol} value={c.symbol}>
                    {c.symbol}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Thesis condition name
              <input
                required
                minLength={2}
                maxLength={100}
                value={label}
                onChange={(e) => setLabel(e.target.value)}
                placeholder="e.g. Check borrowing levels"
              />
            </label>
            <label>
              Thesis metric
              <select
                aria-label="Thesis metric"
                value={metric}
                onChange={(e) => setMetric(e.target.value)}
              >
                {parameters.data?.metrics.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name} · {m.unit}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Condition holds when
              <select
                aria-label="Condition holds when"
                value={operator}
                onChange={(e) => setOperator(e.target.value)}
              >
                <option value="lte">Value is at most</option>
                <option value="gte">Value is at least</option>
              </select>
            </label>
            <label>
              My threshold
              <input
                type="number"
                required
                step="any"
                value={threshold}
                onChange={(e) => setThreshold(e.target.value)}
              />
            </label>
            <button className="btn primary" disabled={busy}>
              Save thesis condition
            </button>
          </form>
        </div>
      </Panel>
      <Panel
        title="Optional daily email"
        sub="Off by default. Requires a verified account email and an owner-configured SMTP channel."
      >
        <div className="pilot-panel-body">
          <p>
            Channel: {b.email_channel}. Daily email: {b.email_enabled ? 'enabled' : 'off'}. The
            scheduled run sends at most two opted-in briefings per day at the current free pilot
            capacity.
          </p>
          {b.email_eligible || b.email_enabled ? (
            <button
              className="btn"
              disabled={busy}
              onClick={() =>
                act('/briefing/preferences', { daily_email_enabled: !b.email_enabled }, 'PUT')
              }
            >
              {b.email_enabled ? 'Turn off daily email' : 'Enable daily research email'}
            </button>
          ) : (
            <p className="small muted">
              Email is unavailable until the channel and verified address are ready. The in-app
              briefing works without it.
            </p>
          )}
        </div>
      </Panel>
      <Link className="text-link" href="/feedback">
        Help improve the investor workflow <ArrowUpRight size={14} />
      </Link>
      <p className="stock-chat-risk">{b.disclaimer}</p>
    </>
  );
}
export function PilotFeedback() {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [task, setTask] = useState('find_evidence'),
    [completed, setCompleted] = useState(false),
    [rating, setRating] = useState('3'),
    [comment, setComment] = useState(''),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState(''),
    [error, setError] = useState('');
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await ensureSession();
      const r = await api<{ message: string }>('/pilot-feedback', {
        task,
        completed,
        rating: Number(rating),
        comment,
      });
      setMessage(r.message);
      setComment('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!sessionReady) return <Loading />;
  return (
    <div className="pilot-feedback">
      <PageTitle
        eyebrow="HELP SHAPE EQUITYAI"
        title="Was the evidence easy to follow?"
        description="Try one research task, then tell us what worked and what got in your way."
      />
      <Panel title="Three useful pilot tasks">
        <ol className="pilot-panel-body">
          <li>Open a stock brief and find the dated source for one numerical observation.</li>
          <li>Find a piece of counter-evidence and explain what it means in your own words.</li>
          <li>Save a thesis with a risk and a review date in your journal.</li>
        </ol>
        <p className="pilot-panel-body">
          Your response is stored privately for the product owner’s review and included in your
          account export. Avoid personal financial details.
        </p>
      </Panel>
      <Panel title="Share your experience">
        <form className="library-form pilot-panel-body" onSubmit={save}>
          <label>
            Task tested
            <select aria-label="Task tested" value={task} onChange={(e) => setTask(e.target.value)}>
              <option value="find_evidence">Find supporting evidence</option>
              <option value="understand_counter_case">Understand the counter-case</option>
              <option value="save_thesis">Save a thesis</option>
              <option value="general">General experience</option>
            </select>
          </label>
          <label>
            Ease of use · 1 difficult, 5 easy
            <select
              aria-label="Ease of use"
              value={rating}
              onChange={(e) => setRating(e.target.value)}
            >
              {[1, 2, 3, 4, 5].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          <label className="pilot-check library-wide">
            <input
              type="checkbox"
              checked={completed}
              onChange={(e) => setCompleted(e.target.checked)}
            />
            I completed the task without assistance.
          </label>
          <label className="library-wide">
            What could be clearer?
            <textarea
              maxLength={1500}
              rows={4}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
          </label>
          <button className="btn primary" disabled={busy}>
            {busy
              ? 'Saving…'
              : user
                ? 'Save feedback'
                : 'Start a private workspace and save feedback'}
          </button>
        </form>
        {message && (
          <p className="pilot-panel-body" role="status">
            <Check size={15} />
            {message}
          </p>
        )}
        {error && (
          <p className="pilot-panel-body" role="alert">
            {error}
          </p>
        )}
      </Panel>
    </div>
  );
}
export function PilotOperations() {
  const { user, sessionReady } = useAlpha();
  const query = useQuery<Record<string, unknown>>(
    user?.role === 'admin' ? '/admin/pilot-operations' : null,
  );
  if (!sessionReady) return <Loading />;
  return (
    <div>
      <PageTitle
        eyebrow="OWNER OPERATIONS"
        title="Know what is actually connected."
        description="Free pilot readiness, storage usage and observed scheduled runs."
      />
      {user?.role !== 'admin' ? (
        <Empty
          title="Owner access is required."
          description="Source credentials and operational checks are private to the owner."
        />
      ) : query.error ? (
        <ErrorState message={query.error} retry={query.reload} />
      ) : !query.data ? (
        <Loading />
      ) : (
        <Panel title="Current checks">
          <div className="pilot-panel-body">
            <button className="btn" onClick={query.reload}>
              Refresh operational checks
            </button>
            <dl className="pilot-operations">
              {Object.entries(query.data).map(([key, value]) => (
                <div key={key}>
                  <dt>{key.replaceAll('_', ' ')}</dt>
                  <dd>
                    {typeof value === 'object'
                      ? JSON.stringify(value)
                      : String(value ?? 'Not observed')}
                  </dd>
                </div>
              ))}
            </dl>
            <Link className="btn" href="/connections">
              Configure private source connection
            </Link>
            <Link className="btn" href="/release">
              Independent validation review
            </Link>
          </div>
        </Panel>
      )}
    </div>
  );
}
