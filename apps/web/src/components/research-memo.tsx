'use client';
import { useEffect, useRef, useState } from 'react';
import { Download, FileText } from 'lucide-react';
import { api } from '@/lib/api';
import { Panel, Empty } from './shared';

type Note = {
  id: string;
  stance: string;
  interpretation: string;
  as_of: string;
  evidence_current: boolean;
  citation: number;
};
type Citation = {
  number: number;
  title: string;
  page: number;
  published_on: string | null;
  excerpt: string;
  url: string | null;
  available: boolean;
  illustrative: boolean;
};
type Memo = {
  title: string;
  symbols: string[];
  generated_at: string;
  needs_review: boolean;
  coverage: { cells: number; with_current_evidence: number; missing: number; changed: number };
  conclusion: {
    text: string;
    recorded_at: string;
    evidence_current: boolean;
    applies_to: string[];
  } | null;
  sections: {
    key: string;
    label: string;
    prompt: string;
    companies: { symbol: string; status: string; notes: Note[] }[];
  }[];
  citations: Citation[];
  notice: string;
  disclaimer: string;
  content_hash: string;
};
type Receipt = { memo: Memo; markdown: string; html: string };
const position = (value: string) =>
  value === 'support'
    ? 'Supporting evidence'
    : value === 'challenge'
      ? 'Counter-evidence'
      : 'Context';

export default function ResearchMemo({
  id,
  version,
  symbols,
}: {
  id: string;
  version: string;
  symbols: string[];
}) {
  const [scope, setScope] = useState('all'),
    [result, setResult] = useState<Receipt | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const generation = useRef(0);
  useEffect(
    () => () => {
      generation.current++;
    },
    [],
  );
  async function build() {
    if (busy) return;
    const run = ++generation.current;
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const receipt = await api<Receipt>('/research-boards/' + id + '/memo', {
        expected_version: version,
        symbols: scope === 'all' ? null : [scope],
      });
      if (generation.current === run) setResult(receipt);
    } catch (e) {
      if (generation.current === run) setError((e as Error).message);
    } finally {
      if (generation.current === run) setBusy(false);
    }
  }
  function change(value: string) {
    generation.current++;
    setScope(value);
    setResult(null);
    setError('');
    setBusy(false);
  }
  function download(kind: 'html' | 'markdown' | 'json') {
    if (!result) return;
    const content = kind === 'json' ? JSON.stringify(result.memo, null, 2) : result[kind];
    const url = URL.createObjectURL(
      new Blob([content], {
        type:
          kind === 'html'
            ? 'text/html;charset=utf-8'
            : kind === 'markdown'
              ? 'text/markdown;charset=utf-8'
              : 'application/json',
      }),
    );
    const a = document.createElement('a');
    a.href = url;
    a.download = 'equityai-private-research-memo.' + (kind === 'markdown' ? 'md' : kind);
    a.click();
    URL.revokeObjectURL(url);
  }
  const m = result?.memo;
  return (
    <Panel
      title="Make your research readable."
      sub="A private report assembled from your recorded notes. No new company claims are written."
    >
      <div className="memo-controls">
        <label className="field">
          Memo company scope
          <select
            aria-label="Memo company scope"
            value={scope}
            onChange={(e) => change(e.target.value)}
          >
            <option value="all">All board companies</option>
            {symbols.map((s) => (
              <option key={s} value={s}>
                {s} only
              </option>
            ))}
          </select>
        </label>
        <button className="btn primary" disabled={busy} onClick={build}>
          <FileText size={16} />
          {busy ? 'Building memo…' : 'Build private memo'}
        </button>
      </div>
      {error && (
        <p className="notice" role="alert">
          {error} Use “Back to evidence”, then refresh the board to load changes.
        </p>
      )}
      {!m ? (
        <Empty
          title={busy ? 'Organising your evidence…' : 'Your notes, in one reviewable report.'}
          description="Includes source citations, opposing evidence, open questions and the latest board-wide personal conclusion. Download a private snapshot to keep a copy."
        />
      ) : (
        <>
          <div className="memo-downloads">
            <div className="earnings-actions">
              <button className="btn" onClick={() => download('html')}>
                <Download size={15} />
                Printable HTML
              </button>
              <button className="btn" onClick={() => download('markdown')}>
                Markdown
              </button>
              <button className="btn" onClick={() => download('json')}>
                Memo JSON
              </button>
            </div>
            <p className="small muted">
              To save a PDF, download the HTML, open it and choose Print → Save as PDF. Exports
              contain private excerpts and do not update when sources change.
            </p>
          </div>
          <article className="memo-paper" aria-label="Private research memo preview">
            <header>
              <span className="eyebrow">EQUITYAI · PRIVATE RESEARCH MEMO</span>
              <h2>{m.title}</h2>
              <p className="small muted">
                {m.symbols.join(' · ')} · generated{' '}
                {new Date(m.generated_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST
              </p>
              <p className="notice">{m.notice}</p>
              <p className="small">{m.disclaimer}</p>
            </header>
            <div className="memo-coverage">
              <strong>
                {m.coverage.with_current_evidence}/{m.coverage.cells} cells with current evidence
              </strong>
              <span>
                {m.coverage.missing} missing · {m.coverage.changed} need review
              </span>
            </div>
            <p className="small muted">Coverage is not a measure of investment merit.</p>
            {m.needs_review && (
              <p className="notice">
                Review needed: evidence changed or a scheduled review is due.
              </p>
            )}
            <section className="memo-section">
              <h3>Board-wide personal conclusion</h3>
              {m.conclusion ? (
                <>
                  <p className="small muted">
                    Applies to {m.conclusion.applies_to.join(' · ')} · recorded{' '}
                    {new Date(m.conclusion.recorded_at).toLocaleString('en-IN', {
                      timeZone: 'Asia/Kolkata',
                    })}{' '}
                    IST
                  </p>
                  <p className="notice">
                    {m.conclusion.evidence_current
                      ? 'Evidence snapshot current.'
                      : 'Evidence changed since this conclusion.'}
                  </p>
                  <p className="memo-text">{m.conclusion.text}</p>
                </>
              ) : (
                <p>No personal conclusion recorded.</p>
              )}
            </section>
            {m.sections.map((s) => (
              <section className="memo-section" key={s.key}>
                <h3>{s.label}</h3>
                <p className="muted memo-text">{s.prompt}</p>
                {s.companies.map((c) => (
                  <div className="memo-company" key={c.symbol}>
                    <h4>{c.symbol}</h4>
                    <p className="small muted">
                      {c.status === 'missing_evidence'
                        ? 'Missing evidence'
                        : c.status === 'evidence_changed'
                          ? 'Evidence needs review'
                          : 'Evidence recorded'}
                    </p>
                    {!c.notes.length && (
                      <p>No evidence note recorded. This research gap has not been filled.</p>
                    )}
                    {c.notes.map((n) => (
                      <article className={'memo-note ' + n.stance} key={n.id}>
                        <span className="board-stance">
                          {position(n.stance)}{' '}
                          <a
                            href={'#memo-source-' + n.citation}
                            aria-label={'Inspect memo citation ' + n.citation}
                          >
                            [{n.citation}]
                          </a>
                        </span>
                        <p className="memo-text">{n.interpretation}</p>
                        <p className="small muted">
                          Personal interpretation · as of {n.as_of} ·{' '}
                          {n.evidence_current ? 'evidence current' : 'evidence needs review'}
                        </p>
                      </article>
                    ))}
                  </div>
                ))}
              </section>
            ))}
            <section className="memo-section">
              <h3>Source appendix</h3>
              {!m.citations.length && <p>No source excerpts recorded.</p>}
              {m.citations.map((c) => (
                <article className="memo-citation" id={'memo-source-' + c.number} key={c.number}>
                  <h4>
                    [{c.number}] {c.title}
                  </h4>
                  <p className="small muted">
                    Page {c.page} · published {c.published_on || 'unavailable'}
                  </p>
                  <p className="small">
                    {c.illustrative
                      ? 'Synthetic example, not real-company evidence.'
                      : 'Account-supplied source; not independently authenticated.'}{' '}
                    {c.available ? 'Source available at export.' : 'Source unavailable at export.'}
                  </p>
                  <blockquote className="memo-text">{c.excerpt}</blockquote>
                  {c.url && (
                    <a className="text-link" href={c.url} target="_blank" rel="noopener noreferrer">
                      Recorded source link ↗
                    </a>
                  )}
                </article>
              ))}
            </section>
            <footer>
              <p className="small">{m.disclaimer}</p>
              <details>
                <summary>Report details</summary>
                <p className="small memo-hash">Content digest: {m.content_hash}</p>
                <p className="small muted">
                  A digest checks content integrity, not financial accuracy.
                </p>
              </details>
            </footer>
          </article>
        </>
      )}
    </Panel>
  );
}
