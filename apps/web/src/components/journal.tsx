'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Plus,
  NotebookPen,
  Search,
  ArrowUpRight,
  Download,
  Check,
  Archive,
  Trash2,
  X,
  ShieldCheck,
} from 'lucide-react';
import { api } from '@/lib/api';
import type { Stock } from '@/lib/types';
import type { ResearchNote } from '@/lib/workspace-types';
import { useAlpha, useQuery, PageTitle, ErrorState, Loading, Empty } from './shared';

type Draft = {
  symbol: string;
  title: string;
  thesis: string;
  risks: string;
  status: ResearchNote['status'];
  review_on: string;
  evidence_id: string | null;
};
const blank: Draft = {
  symbol: 'TCS',
  title: '',
  thesis: '',
  risks: '',
  status: 'exploring',
  review_on: '',
  evidence_id: null,
};
const labels = { exploring: 'Exploring', reviewing: 'Under review', archived: 'Archived' };
const localDate = (value: string) =>
  new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeZone: 'Asia/Kolkata' }).format(
    new Date(value.length === 10 ? value + 'T00:00:00+05:30' : value),
  );

export default function JournalPage() {
  const { user, ensureSession, notify, sessionReady } = useAlpha();
  const notes = useQuery<{ items: ResearchNote[]; limit: number; disclaimer: string }>(
    user ? '/journal' : null,
  );
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  const [query, setQuery] = useState(''),
    [status, setStatus] = useState('all');
  const [draft, setDraft] = useState<Draft>(blank),
    [editing, setEditing] = useState<ResearchNote | null>(null),
    [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [deleting, setDeleting] = useState(false);
  // User-authored text must never remain visible after switching accounts.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search),
      symbol = p.get('symbol');
    setEditing(null);
    setDeleting(false);
    setError('');
    setDraft({
      ...blank,
      ...(symbol ? { symbol: symbol.toUpperCase(), evidence_id: p.get('evidence_id') } : {}),
    });
    setOpen(!!symbol);
  }, [user?.id]);
  const start = useCallback((note?: ResearchNote) => {
    setError('');
    setDeleting(false);
    setEditing(note || null);
    setDraft(
      note
        ? {
            symbol: note.symbol,
            title: note.title,
            thesis: note.thesis,
            risks: note.risks,
            status: note.status,
            review_on: note.review_on || '',
            evidence_id: note.evidence?.id || null,
          }
        : blank,
    );
    setOpen(true);
  }, []);
  const openedNote = useRef('');
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('note_id');
    if (!id || !user || !notes.data) return;
    const key = user.id + ':' + id;
    if (openedNote.current === key) return;
    openedNote.current = key;
    const note = notes.data.items.find((item) => item.id === id);
    if (note) start(note);
    else setError('This research note is not available in your account.');
  }, [user, notes.data, start]);
  const visible = (notes.data?.items || []).filter(
    (note) =>
      (status === 'all' || note.status === status) &&
      `${note.symbol} ${note.title} ${note.thesis}`.toLowerCase().includes(query.toLowerCase()),
  );
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await ensureSession();
      const body = {
        ...draft,
        review_on: draft.review_on || null,
        ...(editing ? { revision: editing.revision } : {}),
      };
      const saved = await api<ResearchNote>(
        editing ? `/journal/${editing.id}` : '/journal',
        body,
        editing ? 'PUT' : 'POST',
      );
      setEditing(saved);
      notes.reload();
      setOpen(false);
      notify('Research note saved');
      const url = new URL(window.location.href);
      url.searchParams.delete('evidence_id');
      window.history.replaceState(window.history.state, '', url);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!editing || busy) return;
    setBusy(true);
    setError('');
    try {
      await api(`/journal/${editing.id}?revision=${editing.revision}`, undefined, 'DELETE');
      setOpen(false);
      setEditing(null);
      setDeleting(false);
      notes.reload();
      notify('Research note deleted');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function reloadEditing() {
    if (!editing || busy) return;
    setBusy(true);
    try {
      const latest = await api<{ items: ResearchNote[] }>('/journal');
      const saved = latest.items.find((note) => note.id === editing.id);
      if (!saved) throw Error('This note has been deleted. Close the editor to start another.');
      start(saved);
      notes.reload();
      notify('Latest saved note loaded');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function exportNotes() {
    if (!notes.data) return;
    const url = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            {
              notes: notes.data.items,
              disclaimer: notes.data.disclaimer,
              exported_at: new Date().toISOString(),
            },
            null,
            2,
          ),
        ],
        { type: 'application/json' },
      ),
    );
    const link = document.createElement('a');
    link.href = url;
    link.download = 'equityai-research-journal.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  if (!sessionReady) return <Loading />;
  return (
    <div className="journal-workspace">
      <PageTitle
        eyebrow="THINK IT THROUGH. KEEP THE REASONING."
        title="Your research has a home."
        description="Keep your thesis, the counter-case and the evidence. Revisit your thinking as facts change."
        action={
          <>
            <button className="btn" disabled={!notes.data?.items.length} onClick={exportNotes}>
              <Download size={15} />
              Export journal
            </button>
            {user ? (
              <button className="btn primary" onClick={() => start()}>
                <Plus size={16} />
                New research note
              </button>
            ) : (
              <Link className="btn primary" href="/account">
                <Plus size={16} />
                Sign in to write
              </Link>
            )}
          </>
        }
      />
      <div className="journal-intro">
        <NotebookPen size={23} />
        <p>
          <strong>A clear thesis includes what could prove it wrong.</strong>
          <span>
            These are your own research notes. Linked answers retain their original observations and
            source version.
          </span>
        </p>
        <Link href="/research">
          Find supporting evidence <ArrowUpRight size={15} />
        </Link>
      </div>
      {!user && (
        <div className="journal-session">
          <h2>Keep your research private.</h2>
          <p>Sign in to save notes across devices, or try an isolated sample workspace.</p>
          <Link className="btn primary" href="/account">
            Sign in
          </Link>
          <button
            className="btn"
            onClick={async () => {
              try {
                await ensureSession();
              } catch (e) {
                setError((e as Error).message);
              }
            }}
          >
            Try a sample workspace
          </button>
        </div>
      )}
      {(notes.error || error) && <ErrorState message={notes.error || error} retry={notes.reload} />}
      {user && (
        <>
          <div className="journal-toolbar">
            <label className="journal-search">
              <Search size={16} />
              <input
                aria-label="Search research notes"
                placeholder="Search your companies or ideas…"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
            <label className="field">
              Status
              <select
                aria-label="Filter note status"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                <option value="all">All notes</option>
                {Object.entries(labels).map(([key, value]) => (
                  <option key={key} value={key}>
                    {value}
                  </option>
                ))}
              </select>
            </label>
            <span className="muted small">
              {notes.data
                ? `${notes.data.items.length} / ${notes.data.limit} notes`
                : 'Loading your notes…'}
            </span>
          </div>
          <div className={`journal-layout ${open ? 'is-editing' : ''}`}>
            <section className="journal-notes" aria-label="Saved research notes">
              {notes.loading ? (
                <Loading />
              ) : !visible.length ? (
                <Empty
                  title={
                    query || status !== 'all' ? 'No matching notes' : 'Your next idea starts here.'
                  }
                  description={
                    query || status !== 'all'
                      ? 'Try another company or status.'
                      : 'Write down what you believe, the risks, and what you want to check next.'
                  }
                  action={
                    <button className="btn" onClick={() => start()}>
                      <Plus size={15} />
                      Write your first note
                    </button>
                  }
                />
              ) : (
                visible.map((note) => (
                  <article
                    className={`journal-note ${editing?.id === note.id && open ? 'selected' : ''}`}
                    key={note.id}
                  >
                    <div className="journal-note-meta">
                      <strong>{note.symbol}</strong>
                      <span className={`journal-status status-${note.status}`}>
                        {labels[note.status]}
                      </span>
                      {note.evidence && (
                        <ShieldCheck size={15} aria-label="Linked to saved evidence" />
                      )}
                    </div>
                    <button className="journal-note-title" onClick={() => start(note)}>
                      {note.title}
                    </button>
                    <p>{note.thesis || 'No thesis added yet.'}</p>
                    {note.review_on && (
                      <small className="journal-review-date">
                        Review on {localDate(note.review_on)}
                      </small>
                    )}
                    <footer>
                      <span>Updated {localDate(note.updated_at)}</span>
                      <button className="text-link" onClick={() => start(note)}>
                        Open note <ArrowUpRight size={13} />
                      </button>
                    </footer>
                  </article>
                ))
              )}
            </section>
            {open && (
              <section className="journal-editor" aria-label="Research note editor">
                <div className="journal-editor-head">
                  <div>
                    <span className="eyebrow">YOUR THINKING, IN YOUR WORDS</span>
                    <h2>{editing ? 'Review your thesis' : 'Start a research note'}</h2>
                  </div>
                  <button
                    className="icon-btn"
                    aria-label="Close note editor"
                    disabled={busy}
                    onClick={() => setOpen(false)}
                  >
                    <X size={17} />
                  </button>
                </div>
                <form onSubmit={save}>
                  <label className="field">
                    Company
                    <select
                      value={draft.symbol}
                      disabled={busy || !companies.data}
                      onChange={(e) =>
                        setDraft({ ...draft, symbol: e.target.value, evidence_id: null })
                      }
                    >
                      {companies.data?.items.map((s) => (
                        <option key={s.symbol} value={s.symbol}>
                          {s.symbol} · {s.name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    Note title
                    <input
                      value={draft.title}
                      autoFocus
                      maxLength={120}
                      required
                      placeholder="What is the idea worth exploring?"
                      onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                    />
                  </label>
                  <label className="field">
                    My thesis
                    <textarea
                      rows={5}
                      maxLength={6000}
                      value={draft.thesis}
                      placeholder="What supports your view? Which observations matter?"
                      onChange={(e) => setDraft({ ...draft, thesis: e.target.value })}
                    />
                  </label>
                  <label className="field">
                    Risks and counter-evidence
                    <textarea
                      rows={3}
                      maxLength={3000}
                      value={draft.risks}
                      placeholder="What could change your mind? What is missing?"
                      onChange={(e) => setDraft({ ...draft, risks: e.target.value })}
                    />
                  </label>
                  <div className="journal-editor-row">
                    <label className="field">
                      Research status
                      <select
                        aria-label="Research status"
                        value={draft.status}
                        onChange={(e) =>
                          setDraft({ ...draft, status: e.target.value as Draft['status'] })
                        }
                      >
                        {Object.entries(labels).map(([key, value]) => (
                          <option value={key} key={key}>
                            {value}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field">
                      Review date · optional
                      <input
                        type="date"
                        value={draft.review_on}
                        onChange={(e) => setDraft({ ...draft, review_on: e.target.value })}
                      />
                    </label>
                  </div>
                  {draft.evidence_id && (
                    <div className="journal-evidence">
                      <ShieldCheck size={17} />
                      <div>
                        <strong>Saved research answer attached</strong>
                        {editing?.evidence && (
                          <>
                            <p>{editing.evidence.question}</p>
                            <small>
                              As of {editing.evidence.as_of} · {editing.evidence.data_status}
                            </small>
                            <Link
                              href={`/research?symbol=${encodeURIComponent(draft.symbol)}&conversation=${encodeURIComponent(editing.evidence.conversation_id)}`}
                            >
                              Inspect original answer <ArrowUpRight size={12} />
                            </Link>
                          </>
                        )}
                        <small>The original answer keeps its dates, parameters and sources.</small>
                      </div>
                      <button
                        type="button"
                        className="icon-btn"
                        aria-label="Remove linked evidence"
                        onClick={() => setDraft({ ...draft, evidence_id: null })}
                      >
                        <X size={14} />
                      </button>
                    </div>
                  )}
                  <div className="journal-save">
                    <button className="btn primary" disabled={busy}>
                      <Check size={15} />
                      {busy ? 'Saving…' : 'Save research note'}
                    </button>
                    <button
                      className="btn"
                      type="button"
                      disabled={busy}
                      onClick={() => setOpen(false)}
                    >
                      Cancel
                    </button>
                    {editing && (
                      <button
                        type="button"
                        className="icon-btn"
                        aria-label="Delete research note"
                        disabled={busy}
                        onClick={() => setDeleting(true)}
                      >
                        <Trash2 size={16} />
                      </button>
                    )}
                  </div>
                  {editing && deleting && (
                    <div className="journal-delete" role="alert">
                      <p>
                        Delete “{editing.title}”? This removes the note. Its original chat evidence
                        remains saved.
                      </p>
                      <button type="button" className="btn" onClick={() => setDeleting(false)}>
                        Keep note
                      </button>
                      <button type="button" className="btn" disabled={busy} onClick={remove}>
                        <Trash2 size={14} />
                        Delete permanently
                      </button>
                    </div>
                  )}
                  {error && (
                    <div className="journal-save-error">
                      <p role="alert">{error}</p>
                      {editing && (
                        <button
                          className="btn"
                          type="button"
                          disabled={busy}
                          onClick={reloadEditing}
                        >
                          Reload saved note
                        </button>
                      )}
                    </div>
                  )}
                </form>
                <p className="journal-editor-foot">
                  <Archive size={13} />
                  Archive a note to keep your research history without treating it as an active
                  idea.
                </p>
              </section>
            )}
          </div>
        </>
      )}
      <p className="workspace-risk">
        Investments in securities are subject to market risk. Your notes are personal research, not
        verified recommendations.
      </p>
    </div>
  );
}
