'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import { Columns3, ShieldCheck, Plus, ArrowUpRight, Download, RefreshCw } from 'lucide-react';
import { api, downloadCSV } from '@/lib/api';
import type { Stock } from '@/lib/types';
import { useAlpha, useQuery, PageTitle, Panel, Loading, Empty, ErrorState } from './shared';
import { SourceEvidence, type Source } from './earnings-workspace';
import SourcePicker, { type CitationInput } from './research-source-picker';
const ResearchMemo = dynamic(() => import('./research-memo'), { loading: Loading });
const EvidenceChanges = dynamic(() => import('./evidence-changes'), { loading: Loading });

type Template = 'company_grid' | 'moat';
type Question = { key: string; label: string; prompt: string };
type Note = CitationInput & {
  id: string;
  symbol: string;
  question_key: string;
  stance: string;
  interpretation: string;
  as_of: string;
  status: string;
  content_hash: string;
  evidence_current: boolean;
  source: Source;
  observation_id?: string | null;
  withdrawal_reason?: string;
};
type Coverage = { cells: number; with_current_evidence: number; missing: number; changed: number };
type Review = {
  conclusion: string;
  created_at: string;
  evidence_version: string;
  coverage: Coverage;
};
type Board = {
  id: string;
  title: string;
  template: Template;
  symbols: string[];
  questions: Question[];
  review_on: string | null;
  reviews: Review[];
};
type BoardView = Board & {
  cells: { symbol: string; question_key: string; status: string; notes: Note[] }[];
  note_history: Note[];
  coverage: Coverage;
  latest_review_current: boolean;
  needs_review: boolean;
  version: string;
  evidence_version: string;
  notice: string;
  disclaimer: string;
};
type Observation = CitationInput & {
  id: string;
  metric: string;
  value: string;
  scale: string;
  status: string;
  source: Source;
};
type Draft = CitationInput & {
  request_id: string;
  symbol: string;
  question_key: string;
  stance: string;
  interpretation: string;
  as_of: string;
  confirmed: boolean;
  observation_id: string | null;
  supersedes_id: string | null;
};
const today = () =>
  new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());
const base = '/research-boards';
const route = (template: Template) => (template === 'moat' ? '/moat-notebook' : '/research-grids');

export default function ResearchBoards({ template = 'company_grid' }: { template?: Template }) {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [error, setError] = useState('');
  if (!sessionReady) return <Loading />;
  return (
    <div className="global-research research-boards">
      <PageTitle
        eyebrow={
          template === 'moat'
            ? 'COMPETITIVE ADVANTAGE, EXAMINED'
            : 'ONE QUESTION. MULTIPLE COMPANIES.'
        }
        title={template === 'moat' ? 'An advantage needs evidence.' : 'Compare the evidence.'}
        description={
          template === 'moat'
            ? 'Keep claims about durable advantages beside supporting sources, threats and your own dated conclusions.'
            : 'Ask the same questions across companies. See exact citations, counter-evidence and the gaps still worth researching.'
        }
      />
      {!user ? (
        <Empty
          title="Your evidence workspace stays private."
          description="Sign in to build reusable research questions, attach exact source excerpts and revisit your conclusions."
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
        <Workspace key={user.id + ':' + template} template={template} />
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
function Workspace({ template }: { template: Template }) {
  const query = useQuery<{ items: Omit<Board, 'reviews'>[] }>(base),
    templates = useQuery<{ items: { id: Template; questions: Question[] }[] }>(base + '/templates'),
    companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  const [selected, setSelected] = useState(''),
    [creating, setCreating] = useState(false),
    [seed, setSeed] = useState<Board | null>(null),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false);
  const items = query.data?.items.filter((b) => b.template === template) || [];
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('board');
    if (id) setSelected(id);
  }, []);
  const current = items.find((b) => b.id === selected) || items[0];
  const questions =
    seed?.questions || templates.data?.items.find((t) => t.id === template)?.questions;
  async function create(value: unknown) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const board = await api<Board>(base, value);
      setSelected(board.id);
      setCreating(false);
      setSeed(null);
      query.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {!current && (
        <div className="board-intro">
          <div className="board-intro-icon">
            {template === 'moat' ? <ShieldCheck size={28} /> : <Columns3 size={28} />}
          </div>
          <div>
            <span className="eyebrow">YOUR RESEARCH, WITH A PAPER TRAIL</span>
            <h2>
              {template === 'moat'
                ? 'Test the advantage. Keep the objections.'
                : 'A consistent way to ask better questions.'}
            </h2>
            <p>
              Source quotes and personal interpretations stay separate. Empty cells stay empty until
              you add evidence.
            </p>
          </div>
          <Link className="text-link" href={route(template === 'moat' ? 'company_grid' : 'moat')}>
            {template === 'moat' ? 'Research grids' : 'Moat notebook'} <ArrowUpRight size={15} />
          </Link>
        </div>
      )}
      <div className="board-toolbar">
        <label className="field">
          {template === 'moat' ? 'Your notebooks' : 'Your grids'}
          <select
            aria-label="Saved research board"
            value={current?.id || ''}
            onChange={(e) => {
              setSelected(e.target.value);
              setCreating(false);
            }}
          >
            <option value="" disabled>
              {items.length ? 'Choose a board' : 'Nothing saved yet'}
            </option>
            {items.map((b) => (
              <option key={b.id} value={b.id}>
                {b.title}
              </option>
            ))}
          </select>
        </label>
        <button
          className="btn primary"
          disabled={!questions || busy}
          onClick={() => {
            setSeed(null);
            setCreating(true);
          }}
        >
          <Plus size={16} />
          {template === 'moat' ? 'New notebook' : 'New research grid'}
        </button>
      </div>
      {(query.error || templates.error || companies.error) && (
        <ErrorState
          message={query.error || templates.error || companies.error || ''}
          retry={() => {
            query.reload();
            templates.reload();
            companies.reload();
          }}
        />
      )}
      {error && <p role="alert">{error}</p>}
      {creating && questions && (
        <CreateBoard
          key={seed?.id || 'new'}
          template={template}
          seed={seed}
          questions={questions}
          companies={companies.data?.items || []}
          busy={busy}
          onSave={create}
          onCancel={() => setCreating(false)}
        />
      )}
      {query.loading ? (
        <Loading />
      ) : current ? (
        <BoardDetail
          key={current.id}
          id={current.id}
          onReuse={(b) => {
            setSeed(b);
            setCreating(true);
          }}
          onRemoved={() => {
            setSelected('');
            query.reload();
          }}
        />
      ) : (
        !creating && (
          <Empty
            title={
              template === 'moat'
                ? 'Start with one claimed advantage.'
                : 'Start with two companies and one question.'
            }
            description="Choose a template, adjust the questions, then add excerpts from your private source library. No automated company claims are filled in."
          />
        )
      )}
    </>
  );
}
function CreateBoard({
  template,
  seed,
  questions,
  companies,
  busy,
  onSave,
  onCancel,
}: {
  template: Template;
  seed: Board | null;
  questions: Question[];
  companies: Stock[];
  busy: boolean;
  onSave: (value: unknown) => void;
  onCancel: () => void;
}) {
  const [title, setTitle] = useState(seed ? seed.title.slice(0, 88) + ' · copy' : ''),
    [symbols, setSymbols] = useState(
      seed?.symbols || (template === 'moat' ? ['TCS'] : ['TCS', 'INFY']),
    ),
    [qs, setQs] = useState(questions.map((q) => ({ ...q }))),
    [reviewOn, setReviewOn] = useState(''),
    [requestId] = useState(() => crypto.randomUUID());
  return (
    <Panel
      title={
        seed
          ? 'Reuse these questions'
          : template === 'moat'
            ? 'Create a moat notebook'
            : 'Create a research grid'
      }
      sub="Questions can be reused. Evidence and conclusions are never copied into a new board."
    >
      <form
        className="board-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSave({
            request_id: requestId,
            title,
            template,
            symbols,
            questions: qs,
            review_on: reviewOn || null,
          });
        }}
      >
        <label className="field">
          Board title
          <input
            required
            minLength={3}
            maxLength={100}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="e.g. IT services · pricing power"
          />
        </label>
        <fieldset className="board-companies">
          <legend>Companies · {template === 'moat' ? '1' : '2'}–4</legend>
          {symbols.map((symbol, i) => (
            <div key={i}>
              <label className="field">
                Company {i + 1}
                <select
                  aria-label={'Board company ' + (i + 1)}
                  value={symbol}
                  onChange={(e) =>
                    setSymbols(symbols.map((v, j) => (j === i ? e.target.value : v)))
                  }
                >
                  {companies.map((c) => (
                    <option
                      key={c.symbol}
                      value={c.symbol}
                      disabled={symbols.includes(c.symbol) && c.symbol !== symbol}
                    >
                      {c.symbol} · {c.name}
                    </option>
                  ))}
                </select>
              </label>
              {symbols.length > (template === 'moat' ? 1 : 2) && (
                <button
                  type="button"
                  className="btn small"
                  onClick={() => setSymbols(symbols.filter((_, j) => i !== j))}
                >
                  Remove company {i + 1}
                </button>
              )}
            </div>
          ))}
          <button
            className="btn"
            type="button"
            disabled={symbols.length >= 4 || !companies.some((c) => !symbols.includes(c.symbol))}
            onClick={() => {
              const next = companies.find((c) => !symbols.includes(c.symbol));
              if (next) setSymbols([...symbols, next.symbol]);
            }}
          >
            Add company
          </button>
        </fieldset>
        <details className="board-question-editor">
          <summary>Review or customise {qs.length} research questions</summary>
          {qs.map((q, i) => (
            <div className="board-question-edit" key={q.key}>
              <label className="field">
                Question {i + 1} title
                <input
                  required
                  minLength={2}
                  maxLength={80}
                  value={q.label}
                  onChange={(e) =>
                    setQs(qs.map((v, j) => (j === i ? { ...v, label: e.target.value } : v)))
                  }
                />
              </label>
              <label className="field">
                Question {i + 1} prompt
                <textarea
                  aria-label={'Question ' + (i + 1) + ' prompt'}
                  required
                  minLength={8}
                  maxLength={240}
                  value={q.prompt}
                  onChange={(e) =>
                    setQs(qs.map((v, j) => (j === i ? { ...v, prompt: e.target.value } : v)))
                  }
                />
              </label>
              {qs.length > 1 && (
                <button
                  type="button"
                  className="btn small"
                  onClick={() => setQs(qs.filter((_, j) => j !== i))}
                >
                  Remove question {i + 1}
                </button>
              )}
            </div>
          ))}
          {qs.length < 6 && (
            <button
              type="button"
              className="btn"
              onClick={() =>
                setQs([
                  ...qs,
                  {
                    key: 'q_' + crypto.randomUUID().replaceAll('-', '').slice(0, 12),
                    label: '',
                    prompt: '',
                  },
                ])
              }
            >
              Add question
            </button>
          )}
        </details>
        <label className="field">
          Review on · optional
          <input
            type="date"
            min={today()}
            value={reviewOn}
            onChange={(e) => setReviewOn(e.target.value)}
          />
        </label>
        <div className="earnings-actions">
          <button className="btn primary" disabled={busy}>
            {busy ? 'Saving…' : 'Create private board'}
          </button>
          <button className="btn" type="button" onClick={onCancel} disabled={busy}>
            Cancel
          </button>
        </div>
      </form>
    </Panel>
  );
}
function BoardDetail({
  id,
  onReuse,
  onRemoved,
}: {
  id: string;
  onReuse: (board: Board) => void;
  onRemoved: () => void;
}) {
  const query = useQuery<BoardView>(base + '/' + id),
    { notify } = useAlpha();
  const [editing, setEditing] = useState<{
      symbol: string;
      question: Question;
      note?: Note;
    } | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [remove, setRemove] = useState(false),
    [memoOpen, setMemoOpen] = useState(false),
    [changesOpen, setChangesOpen] = useState(false);
  useEffect(() => {
    const search = new URLSearchParams(window.location.search);
    if (search.get('board') === id && search.get('review') === 'changes') setChangesOpen(true);
  }, [id]);
  async function act(work: () => Promise<void>, refresh = true) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await work();
      if (refresh) query.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (query.loading) return <Loading />;
  if (query.error) return <ErrorState message={query.error} retry={query.reload} />;
  const b = query.data;
  if (!b) return null;
  async function exportBoard(csv = false) {
    await act(async () => {
      const value = await api<{ board: BoardView }>(base + '/' + id + '/export');
      const board = value.board;
      if (csv)
        downloadCSV('equityai-research-grid.csv', [
          [
            'Private research. Subject to market risk. Personal interpretations; no independent source validation.',
          ],
          [
            'Board',
            'Company',
            'Question',
            'Cell status',
            'Stance',
            'Interpretation',
            'Evidence date',
            'Source title',
            'Published',
            'Page',
            'Exact quote',
            'Current evidence',
            'Synthetic source',
          ],
          ...board.cells.flatMap((c) => {
            const label =
              board.questions.find((q) => q.key === c.question_key)?.label || c.question_key;
            return c.notes.length
              ? c.notes.map((n) => [
                  board.title,
                  c.symbol,
                  label,
                  c.status,
                  n.stance,
                  n.interpretation,
                  n.as_of,
                  n.source.title,
                  n.source.published_on,
                  n.page,
                  n.excerpt,
                  n.evidence_current,
                  n.source.illustrative,
                ])
              : [[board.title, c.symbol, label, c.status]];
          }),
        ]);
      else {
        const url = URL.createObjectURL(
          new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }),
        );
        const a = document.createElement('a');
        a.href = url;
        a.download = 'equityai-private-board.json';
        a.click();
        URL.revokeObjectURL(url);
      }
      notify('Private export downloaded.');
    }, false);
  }
  return (
    <>
      <section className="board-heading">
        <div>
          <span className="eyebrow">PRIVATE EVIDENCE BOARD</span>
          <h2>{b.title}</h2>
          <p>
            {b.symbols.join(' · ')} <span aria-hidden="true">/</span> {b.questions.length} questions{' '}
            {b.review_on && <>/ review {b.review_on}</>}
          </p>
        </div>
        <div className="earnings-actions">
          <button
            className="btn primary"
            disabled={busy || !!editing}
            onClick={() => {
              setMemoOpen(!memoOpen);
              setChangesOpen(false);
            }}
          >
            {memoOpen ? 'Back to evidence' : 'Research memo'}
          </button>
          <button
            className="btn"
            disabled={busy || !!editing}
            onClick={() => {
              setChangesOpen(!changesOpen);
              setMemoOpen(false);
            }}
          >
            {changesOpen ? 'Back to evidence' : 'Review evidence changes'}
          </button>
          <button className="btn" disabled={busy} onClick={() => onReuse(b)}>
            Reuse questions
          </button>
          <button className="btn" disabled={busy} onClick={() => exportBoard()}>
            <Download size={15} />
            JSON receipt
          </button>
          <button className="btn" disabled={busy} onClick={() => exportBoard(true)}>
            CSV
          </button>
          <button
            className="icon-btn"
            aria-label="Refresh evidence board"
            onClick={query.reload}
            disabled={busy}
          >
            <RefreshCw size={17} />
          </button>
        </div>
      </section>
      <div className="stats-row three board-stats">
        <div className="stat">
          <span>Cells with current evidence</span>
          <strong>
            {b.coverage.with_current_evidence}
            <small> / {b.coverage.cells}</small>
          </strong>
        </div>
        <div className="stat">
          <span>Research gaps</span>
          <strong>{b.coverage.missing}</strong>
        </div>
        <div className="stat">
          <span>Conclusion status</span>
          <strong className="board-status">
            {!b.reviews.length
              ? 'Not recorded'
              : b.latest_review_current
                ? 'Evidence current'
                : 'Revisit evidence'}
          </strong>
        </div>
      </div>
      <p className="small muted">
        Coverage counts cells with at least one current source note. It is not a quality score or a
        measure of investment merit.
      </p>
      {error && <p role="alert">{error}</p>}
      {b.needs_review && (
        <p className="notice" role="status">
          Review needed:{' '}
          {b.reviews.length && !b.latest_review_current
            ? 'evidence changed since your last conclusion.'
            : 'your scheduled review is due.'}{' '}
          Inspect the evidence before recording another conclusion.
        </p>
      )}
      {memoOpen && <ResearchMemo key={b.version} id={id} version={b.version} symbols={b.symbols} />}
      {changesOpen && (
        <EvidenceChanges
          key={b.version}
          id={id}
          version={b.version}
          symbols={b.symbols}
          onRefreshBoard={query.reload}
        />
      )}
      <div className="board-evidence-content" hidden={memoOpen || changesOpen}>
        {editing && (
          <EvidenceForm
            key={editing.note?.id || editing.symbol + ':' + editing.question.key}
            symbol={editing.symbol}
            question={editing.question}
            initial={editing.note}
            busy={busy}
            onCancel={() => setEditing(null)}
            onSave={(body) =>
              act(async () => {
                await api(base + '/' + id + '/notes', body);
                setEditing(null);
                notify('Source-linked evidence saved.');
              })
            }
          />
        )}
        <div
          className="board-grid-scroll"
          tabIndex={0}
          role="region"
          aria-label="Evidence comparison grid"
        >
          <table className="board-grid">
            <caption className="sr-only">
              {b.title}: research questions and source evidence by company
            </caption>
            <thead>
              <tr>
                <th scope="col">Research question</th>
                {b.symbols.map((s) => (
                  <th scope="col" key={s}>
                    <Link href={'/stocks/' + encodeURIComponent(s)}>
                      {s} <ArrowUpRight size={14} />
                    </Link>
                    <span>Source-led research</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {b.questions.map((q) => (
                <tr key={q.key}>
                  <th scope="row">
                    <strong>{q.label}</strong>
                    <p>{q.prompt}</p>
                  </th>
                  {b.symbols.map((s) => {
                    const cell = b.cells.find((c) => c.symbol === s && c.question_key === q.key)!;
                    return (
                      <td key={s}>
                        <div className="board-cell">
                          <span className={'board-cell-status ' + cell.status}>
                            {cell.status === 'missing_evidence'
                              ? 'Missing evidence'
                              : cell.status === 'evidence_changed'
                                ? 'Evidence needs review'
                                : 'Evidence recorded'}
                          </span>
                          {cell.notes.map((n) => (
                            <EvidenceNote
                              key={n.id}
                              note={n}
                              busy={busy}
                              onCorrect={() => setEditing({ symbol: s, question: q, note: n })}
                              onWithdraw={(reason) =>
                                act(async () => {
                                  await api(base + '/notes/' + n.id + '/withdraw', {
                                    expected_hash: n.content_hash,
                                    reason,
                                  });
                                })
                              }
                              onDelete={() =>
                                act(async () => {
                                  await api(base + '/notes/' + n.id, undefined, 'DELETE');
                                })
                              }
                            />
                          ))}
                          {!cell.notes.length && (
                            <p className="board-gap">
                              Add a source excerpt before drawing a conclusion.
                            </p>
                          )}
                          <button
                            className="btn small board-add"
                            aria-label={'Add evidence · ' + s + ' · ' + q.label}
                            disabled={busy || cell.notes.length >= 4}
                            onClick={() => setEditing({ symbol: s, question: q })}
                          >
                            <Plus size={14} />
                            Add evidence
                          </button>
                        </div>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ReviewForm
          key={b.version}
          board={b}
          busy={busy}
          onSave={(body) =>
            act(async () => {
              await api(base + '/' + id + '/review', body);
              notify('Personal conclusion saved with an evidence snapshot.');
            })
          }
        />
        {!!b.note_history.filter((n) => n.status !== 'active').length && (
          <Panel
            title="Evidence history"
            sub="Corrections preserve earlier notes. Removing a correction does not reactivate the original."
          >
            <div className="board-history">
              {b.note_history
                .filter((n) => n.status !== 'active')
                .map((n) => (
                  <article key={n.id}>
                    <span className="eyebrow">
                      {n.symbol} · {n.status}
                    </span>
                    <p>{n.interpretation}</p>
                    {n.withdrawal_reason && (
                      <p className="small">Withdrawal: {n.withdrawal_reason}</p>
                    )}
                    <SourceEvidence source={n.source} />
                  </article>
                ))}
            </div>
          </Panel>
        )}
        <p className="notice">
          {b.notice} {b.disclaimer}
        </p>
        <div className="board-delete">
          <p className="small muted">
            Deleting a source removes its evidence notes. Saved conclusions remain as dated personal
            records and are marked for review. Delete this board to remove its notes and
            conclusions.
          </p>
          <button
            className="btn danger"
            disabled={busy}
            onClick={() => {
              if (!remove) {
                setRemove(true);
                return;
              }
              act(async () => {
                await api(base + '/' + id, undefined, 'DELETE');
                onRemoved();
              });
            }}
          >
            {remove ? 'Confirm delete board and notes' : 'Delete board'}
          </button>
          {remove && (
            <button className="btn" onClick={() => setRemove(false)} disabled={busy}>
              Keep board
            </button>
          )}
        </div>
      </div>
    </>
  );
}
function EvidenceNote({
  note: n,
  busy,
  onCorrect,
  onWithdraw,
  onDelete,
}: {
  note: Note;
  busy: boolean;
  onCorrect: () => void;
  onWithdraw: (reason: string) => void;
  onDelete: () => void;
}) {
  const [withdrawing, setWithdrawing] = useState(false),
    [reason, setReason] = useState(''),
    [remove, setRemove] = useState(false);
  return (
    <article className={'board-note ' + n.stance}>
      <span className="board-stance">
        {n.stance === 'support'
          ? 'Supporting evidence'
          : n.stance === 'challenge'
            ? 'Counter-evidence'
            : 'Context'}
      </span>
      <p>{n.interpretation}</p>
      <span className="small muted">Personal interpretation · as of {n.as_of}</span>
      {!n.evidence_current && (
        <p className="notice">Evidence changed or is unavailable. Revisit this interpretation.</p>
      )}
      <details>
        <summary>Inspect citation & actions</summary>
        <SourceEvidence source={n.source} />
        {n.observation_id && (
          <p className="small">
            Linked reviewed financial observation ·{' '}
            {n.evidence_current ? 'current' : 'needs review'}
          </p>
        )}
        <div className="earnings-actions">
          <button className="btn small" disabled={busy} onClick={onCorrect}>
            Correct note
          </button>
          <button
            className="btn small"
            disabled={busy}
            onClick={() => setWithdrawing(!withdrawing)}
          >
            Withdraw note
          </button>
          <button
            className="btn small danger"
            disabled={busy}
            onClick={() => (remove ? onDelete() : setRemove(true))}
          >
            {remove ? 'Confirm delete note' : 'Delete note'}
          </button>
        </div>
        {withdrawing && (
          <form
            className="board-form"
            onSubmit={(e) => {
              e.preventDefault();
              onWithdraw(reason);
            }}
          >
            <label className="field">
              Withdrawal reason
              <textarea
                aria-label="Withdrawal reason"
                required
                minLength={8}
                maxLength={1000}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <button className="btn" disabled={busy}>
              Confirm withdrawal
            </button>
          </form>
        )}
      </details>
    </article>
  );
}
function EvidenceForm({
  symbol,
  question,
  initial,
  busy,
  onSave,
  onCancel,
}: {
  symbol: string;
  question: Question;
  initial?: Note;
  busy: boolean;
  onSave: (body: Draft) => void;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<Draft>(() => ({
    request_id: crypto.randomUUID(),
    symbol,
    question_key: question.key,
    document_id: initial?.document_id || '',
    document_kind: initial?.document_kind || 'research_document',
    page: initial?.page || 1,
    excerpt: initial?.excerpt || '',
    stance: initial?.stance || 'context',
    interpretation: initial?.interpretation || '',
    as_of: initial?.as_of || today(),
    confirmed: false,
    observation_id: initial?.observation_id || null,
    supersedes_id: initial?.id || null,
  }));
  const observations = useQuery<{ items: Observation[] }>(
    '/financial-evidence/observations?symbol=' + encodeURIComponent(symbol),
  );
  const available =
    observations.data?.items.filter((o) => o.status === 'reviewed' && o.source.available) || [];
  return (
    <Panel
      title={
        (initial ? 'Correct evidence' : 'Add evidence') + ' · ' + symbol + ' · ' + question.label
      }
      sub={question.prompt}
    >
      <form
        className="board-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(draft);
        }}
      >
        <div className="form-grid">
          <label className="field">
            Evidence position
            <select
              aria-label="Evidence position"
              value={draft.stance}
              onChange={(e) => setDraft({ ...draft, stance: e.target.value })}
            >
              <option value="context">Context</option>
              <option value="support">Supports the case</option>
              <option value="challenge">Challenges the case</option>
            </select>
          </label>
          <label className="field">
            Evidence as of
            <input
              required
              type="date"
              max={today()}
              value={draft.as_of}
              onChange={(e) => setDraft({ ...draft, as_of: e.target.value })}
            />
          </label>
        </div>
        {observations.error && <p role="alert">{observations.error}</p>}
        <label className="field">
          Link a reviewed observation · optional
          <select
            aria-label="Link a reviewed observation · optional"
            value={draft.observation_id || ''}
            onChange={(e) => {
              const o = available.find((v) => v.id === e.target.value);
              setDraft({
                ...draft,
                observation_id: o?.id || null,
                ...(o
                  ? {
                      document_id: o.document_id,
                      document_kind: o.document_kind,
                      page: o.page,
                      excerpt: o.excerpt,
                    }
                  : {}),
              });
            }}
          >
            <option value="">Use a source excerpt directly</option>
            {available.map((o) => (
              <option key={o.id} value={o.id}>
                {o.metric} · {o.value} {o.scale} · {o.source.title}
              </option>
            ))}
          </select>
        </label>
        <SourcePicker
          symbol={symbol}
          value={draft}
          onChange={(value) => setDraft({ ...draft, ...value, observation_id: null })}
        />
        <label className="field">
          Your interpretation
          <textarea
            aria-label="Your interpretation"
            required
            minLength={12}
            maxLength={1200}
            value={draft.interpretation}
            onChange={(e) => setDraft({ ...draft, interpretation: e.target.value })}
            placeholder="Explain what this excerpt supports or challenges. Separate your inference from the reported facts."
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            required
            checked={draft.confirmed}
            onChange={(e) => setDraft({ ...draft, confirmed: e.target.checked })}
          />
          I checked the exact quote, page, company and date. This is my interpretation, not
          independently verified research.
        </label>
        <div className="earnings-actions">
          <button className="btn primary" disabled={busy}>
            {busy ? 'Saving…' : initial ? 'Save correction' : 'Save evidence note'}
          </button>
          <button className="btn" type="button" disabled={busy} onClick={onCancel}>
            Cancel evidence
          </button>
        </div>
      </form>
    </Panel>
  );
}
function ReviewForm({
  board: b,
  busy,
  onSave,
}: {
  board: BoardView;
  busy: boolean;
  onSave: (body: unknown) => void;
}) {
  const [conclusion, setConclusion] = useState(''),
    [confirmed, setConfirmed] = useState(false),
    [next, setNext] = useState('');
  return (
    <Panel
      title="Your conclusion"
      sub="A dated personal assessment tied to the current evidence. Supporting and challenging notes remain visible."
    >
      {b.reviews.length > 0 && (
        <div className="board-conclusions">
          {[...b.reviews].reverse().map((v, i) => (
            <article key={v.created_at + ':' + i}>
              <span
                className={
                  'board-cell-status ' +
                  (v.evidence_version === b.evidence_version
                    ? 'evidence_recorded'
                    : 'evidence_changed')
                }
              >
                {v.evidence_version === b.evidence_version
                  ? 'Evidence snapshot current'
                  : 'Evidence changed since this conclusion'}
              </span>
              <p>{v.conclusion}</p>
              <span className="small muted">
                {new Date(v.created_at).toLocaleString('en-IN')} ·{' '}
                {v.coverage.with_current_evidence}/{v.coverage.cells} cells had current evidence
              </span>
            </article>
          ))}
        </div>
      )}
      <form
        className="board-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSave({
            expected_version: b.version,
            conclusion,
            confirmed,
            next_review_on: next || null,
          });
        }}
      >
        <label className="field">
          Personal conclusion
          <textarea
            aria-label="Personal conclusion"
            required
            minLength={12}
            maxLength={1500}
            value={conclusion}
            onChange={(e) => setConclusion(e.target.value)}
            placeholder="What does the evidence suggest, what contradicts it, and what would change your view?"
          />
        </label>
        <label className="field">
          Next review · optional
          <input
            type="date"
            min={new Date(Date.now() + 86400000).toLocaleDateString('en-CA', {
              timeZone: 'Asia/Kolkata',
            })}
            value={next}
            onChange={(e) => setNext(e.target.value)}
          />
        </label>
        <label className="check">
          <input
            type="checkbox"
            required
            checked={confirmed}
            onChange={(e) => setConfirmed(e.target.checked)}
          />
          I reviewed the evidence and gaps. This conclusion is my own assessment and remains subject
          to market risk.
        </label>
        <button className="btn primary" disabled={busy || b.reviews.length >= 20}>
          {busy ? 'Saving…' : 'Record conclusion'}
        </button>
      </form>
    </Panel>
  );
}
