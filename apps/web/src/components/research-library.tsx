'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowUpRight, BookOpen, Download, Plus, Search, Trash2 } from 'lucide-react';
import { api, number } from '@/lib/api';
import type { Stock } from '@/lib/types';
import type {
  SourceDocument,
  DocumentSearch,
  SavedAnswer,
  ResearchChanges,
} from '@/lib/library-types';
import { useAlpha, useQuery, PageTitle, Panel, Loading, Empty, ErrorState } from './shared';

function download(name: string, data: unknown) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
  );
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const pageLink = (url: string, page: number) => url.split('#')[0] + '#page=' + page;
function LibraryShell({ changes = false }: { changes?: boolean }) {
  const { user, sessionReady, ensureSession } = useAlpha();
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  const [symbol, setSymbol] = useState('TCS'),
    [error, setError] = useState('');
  useEffect(() => {
    const value = new URLSearchParams(window.location.search).get('symbol');
    if (value && /^[A-Z0-9&.\-]{1,32}$/.test(value)) setSymbol(value);
  }, []);
  if (!sessionReady) return <Loading />;
  return (
    <div className="research-library">
      <PageTitle
        eyebrow={changes ? 'FOLLOW THE EVIDENCE' : 'YOUR SOURCE LIBRARY'}
        title={changes ? 'See what changed.' : 'Keep the source close.'}
        description={
          changes
            ? 'Compare two saved research answers, including observations, assumptions and conclusions.'
            : 'Keep company documents and page references beside your research.'
        }
      />
      <nav className="library-tabs" aria-label="Research tools">
        <Link
          href={'/documents?symbol=' + encodeURIComponent(symbol)}
          aria-current={!changes ? 'page' : undefined}
        >
          Document room
        </Link>
        <Link
          href={'/research-changes?symbol=' + encodeURIComponent(symbol)}
          aria-current={changes ? 'page' : undefined}
        >
          What changed?
        </Link>
      </nav>
      <div className="library-toolbar">
        <label>
          Company
          <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
            {!companies.data?.items.some((c) => c.symbol === symbol) && (
              <option value={symbol}>{symbol}</option>
            )}
            {companies.data?.items.map((c) => (
              <option key={c.symbol} value={c.symbol}>
                {c.symbol} · {c.name}
              </option>
            ))}
          </select>
        </label>
        <Link className="btn" href={'/research?symbol=' + encodeURIComponent(symbol)}>
          Open research <ArrowUpRight size={14} />
        </Link>
      </div>
      {error && <p role="alert">{error}</p>}
      {!user ? (
        <Empty
          title="Your research library stays private."
          description="Sign in for your saved sources and analysis history. An isolated sample workspace starts with no invented company documents."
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
      ) : changes ? (
        <Changes key={user.id + ':' + symbol} symbol={symbol} />
      ) : (
        <Documents key={user.id + ':' + symbol} symbol={symbol} />
      )}
    </div>
  );
}
export default function DocumentRoom() {
  return <LibraryShell />;
}
export function ResearchChangesPage() {
  return <LibraryShell changes />;
}

function Documents({ symbol }: { symbol: string }) {
  const { notify } = useAlpha();
  const query = useQuery<{ items: SourceDocument[]; notice: string; disclaimer: string }>(
    '/documents?symbol=' + encodeURIComponent(symbol),
  );
  const [open, setOpen] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [deleting, setDeleting] = useState('');
  const [title, setTitle] = useState(''),
    [kind, setKind] = useState('annual_report'),
    [url, setUrl] = useState(''),
    [published, setPublished] = useState(''),
    [period, setPeriod] = useState('');
  const [excerpts, setExcerpts] = useState([{ page: '1', text: '' }]);
  const [search, setSearch] = useState(''),
    [found, setFound] = useState<DocumentSearch | null>(null);
  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/documents', {
        symbol,
        title,
        kind,
        source_url: url,
        published_on: published,
        period_end: period || null,
        excerpts: excerpts
          .filter((v) => v.text.trim())
          .map((v) => ({ page: Number(v.page), text: v.text })),
      });
      setOpen(false);
      setTitle('');
      setUrl('');
      setPublished('');
      setPeriod('');
      setExcerpts([{ page: '1', text: '' }]);
      setFound(null);
      query.reload();
      notify('Source reference saved');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove(id: string) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/documents/' + id, undefined, 'DELETE');
      setDeleting('');
      setFound(null);
      query.reload();
      notify('Source reference deleted');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function find(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setFound(null);
    try {
      setFound(
        await api<DocumentSearch>(
          '/documents/search?symbol=' +
            encodeURIComponent(symbol) +
            '&q=' +
            encodeURIComponent(search),
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="library-notice">
        <BookOpen size={21} />
        <p>
          Save the original link and excerpts you have checked. These are investor-added references,
          separate from calculated market data. The source website opens in a new tab.
        </p>
      </div>
      <div className="library-toolbar">
        <span>
          {query.data?.items.length ?? '—'} saved references for {symbol}
        </span>
        <button className="btn primary" onClick={() => setOpen(!open)} aria-expanded={open}>
          <Plus size={14} />
          {open ? 'Close form' : 'Add source reference'}
        </button>
      </div>
      {error && (
        <p role="alert" className="library-notice">
          {error}
        </p>
      )}
      {open && (
        <Panel
          title="Add a company source"
          sub="References are saved as immutable snapshots. To correct one, delete it and add a new reference."
        >
          <form className="library-form" onSubmit={save}>
            <label>
              Document title
              <input
                required
                maxLength={160}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label>
              Document type
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="annual_report">Annual report</option>
                <option value="quarterly_results">Quarterly results</option>
                <option value="announcement">Announcement</option>
                <option value="other">Other source</option>
              </select>
            </label>
            <label className="library-wide">
              Original HTTPS source link
              <input
                required
                type="url"
                maxLength={2000}
                placeholder="https://…"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
              />
            </label>
            <label>
              Publication date
              <input
                required
                type="date"
                value={published}
                onChange={(e) => setPublished(e.target.value)}
              />
            </label>
            <label>
              Reporting period end · optional
              <input type="date" value={period} onChange={(e) => setPeriod(e.target.value)} />
            </label>
            <fieldset className="library-wide">
              <legend>Page excerpts · optional</legend>
              <p className="muted">
                Paste only passages you are entitled to save. Page numbers refer to the original
                document; EquityAI does not fetch or verify its contents.
              </p>
              {excerpts.map((row, i) => (
                <div className="library-excerpt-input" key={i}>
                  <label>
                    Page {i + 1}
                    <input
                      aria-label={'Source page ' + (i + 1)}
                      type="number"
                      required
                      min={1}
                      max={10000}
                      value={row.page}
                      onChange={(e) =>
                        setExcerpts((v) =>
                          v.map((r, n) => (n === i ? { ...r, page: e.target.value } : r)),
                        )
                      }
                    />
                  </label>
                  <label>
                    Excerpt {i + 1}
                    <textarea
                      aria-label={'Source excerpt ' + (i + 1)}
                      rows={3}
                      maxLength={2000}
                      value={row.text}
                      onChange={(e) =>
                        setExcerpts((v) =>
                          v.map((r, n) => (n === i ? { ...r, text: e.target.value } : r)),
                        )
                      }
                    />
                  </label>
                  {excerpts.length > 1 && (
                    <button
                      className="btn"
                      type="button"
                      aria-label={'Remove excerpt ' + (i + 1)}
                      onClick={() => setExcerpts((v) => v.filter((_, n) => n !== i))}
                    >
                      Remove
                    </button>
                  )}
                </div>
              ))}
              <button
                type="button"
                className="btn"
                disabled={excerpts.length >= 20}
                onClick={() => setExcerpts((v) => [...v, { page: '1', text: '' }])}
              >
                Add another excerpt
              </button>
            </fieldset>
            <div className="library-wide">
              <button className="btn primary" disabled={busy}>
                {busy ? 'Saving…' : 'Save source reference'}
              </button>
            </div>
          </form>
        </Panel>
      )}
      <Panel
        title="Find a passage"
        sub="Literal search within your saved excerpts. No AI summary or full-document search."
      >
        <form onSubmit={find} className="library-search">
          <label>
            Words in an excerpt
            <input
              disabled={busy}
              value={search}
              minLength={2}
              maxLength={160}
              required
              onChange={(e) => {
                setSearch(e.target.value);
                setFound(null);
              }}
              placeholder="e.g. operating margin"
            />
          </label>
          <button className="btn" disabled={busy}>
            <Search size={14} />
            Find passages
          </button>
        </form>
        {found && (
          <div role="status">
            <p>
              {found.total_matches} matching passages
              {found.total_matches > 20 ? ' · showing the first 20' : ''}
            </p>
            {found.items.map((hit, i) => (
              <blockquote className="library-quote" key={hit.document_id + ':' + i}>
                <p>{hit.text}</p>
                <cite>
                  <a
                    href={pageLink(hit.source_url, hit.page)}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {hit.title} · page {hit.page} ↗
                  </a>{' '}
                  · published {hit.published_on}
                </cite>
              </blockquote>
            ))}
            <p className="small muted">{found.notice}</p>
          </div>
        )}
      </Panel>
      {query.loading ? (
        <Loading />
      ) : query.error ? (
        <ErrorState message={query.error} retry={query.reload} />
      ) : !query.data?.items.length ? (
        <Empty
          title="Start with the original source."
          description="Add an annual report, results release or announcement. No company documents are prefilled or presented as verified."
        />
      ) : (
        <div className="library-documents">
          {query.data.items.map((doc) => (
            <article className="panel library-document" key={doc.id}>
              <div className="library-document-head">
                <span className="eyebrow">{doc.kind.replaceAll('_', ' ')}</span>
                <span className="library-badge">Investor added · unverified</span>
              </div>
              <h2>{doc.title}</h2>
              <p className="muted">
                Published {doc.published_on}
                {doc.period_end ? ' · period ended ' + doc.period_end : ''}
              </p>
              <a
                href={doc.source_url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-link"
              >
                Open original at {new URL(doc.source_url).hostname} <ArrowUpRight size={13} />
              </a>
              <details>
                <summary>{doc.excerpts.length} saved page excerpts</summary>
                {doc.excerpts.map((row, i) => (
                  <blockquote className="library-quote" key={i}>
                    <p>{row.text}</p>
                    <cite>
                      <a
                        href={pageLink(doc.source_url, row.page)}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        Page {row.page} ↗
                      </a>
                    </cite>
                  </blockquote>
                ))}
              </details>
              <details>
                <summary>Provenance and saved integrity</summary>
                <p>{doc.notice}</p>
                <p>
                  Saved {doc.created_at}. The digest checks this stored reference, not the
                  authenticity of the linked website.
                </p>
                <code className="library-hash">{doc.content_hash}</code>
              </details>
              <div className="library-card-actions">
                <button
                  className="btn"
                  onClick={() => download(symbol + '-source-reference.json', doc)}
                >
                  <Download size={14} />
                  Export reference
                </button>
                {deleting === doc.id ? (
                  <>
                    <button className="btn" disabled={busy} onClick={() => remove(doc.id)}>
                      Delete reference permanently
                    </button>
                    <button className="btn" onClick={() => setDeleting('')}>
                      Cancel
                    </button>
                  </>
                ) : (
                  <button className="btn" onClick={() => setDeleting(doc.id)}>
                    <Trash2 size={14} />
                    Delete reference
                  </button>
                )}
              </div>
            </article>
          ))}
        </div>
      )}
      <p className="small muted">{query.data?.notice}</p>
      <p className="stock-chat-risk">{query.data?.disclaimer}</p>
    </>
  );
}

function Changes({ symbol }: { symbol: string }) {
  const query = useQuery<{ items: SavedAnswer[]; disclaimer: string }>(
    '/research-changes/answers?symbol=' + encodeURIComponent(symbol),
  );
  const [before, setBefore] = useState(''),
    [after, setAfter] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [result, setResult] = useState<ResearchChanges | null>(null),
    [onlyChanged, setOnlyChanged] = useState(true);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    setBefore(params.get('before_id') || '');
    setAfter(params.get('after_id') || '');
  }, []);
  async function compare(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setResult(null);
    try {
      setResult(
        await api<ResearchChanges>('/research-changes/compare', {
          before_id: before,
          after_id: after,
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (query.loading) return <Loading />;
  if (query.error) return <ErrorState message={query.error} retry={query.reload} />;
  return (
    <>
      <div className="library-notice">
        <BookOpen size={21} />
        <p>
          Choose two saved answers for the same company and horizon. Source integrity is checked
          before comparison. A difference is not proof of cause.
        </p>
      </div>
      {(query.data?.items.length || 0) < 2 ? (
        <Empty
          title="Two saved answers tell the story."
          description="Ask a supported question in Research, then save another answer after changing the date or parameters. Comparisons use actual saved snapshots, without inventing history."
          action={
            <Link className="btn primary" href={'/research?symbol=' + encodeURIComponent(symbol)}>
              Open research <ArrowUpRight size={14} />
            </Link>
          }
        />
      ) : (
        <Panel
          title="Choose your snapshots"
          sub="Earlier analysis first. Different source types or investment horizons cannot be compared."
        >
          <form className="library-form" onSubmit={compare}>
            {[
              ['Earlier analysis', before, setBefore],
              ['Later analysis', after, setAfter],
            ].map(([label, value, setter]) => (
              <label key={label as string}>
                {label as string}
                <select
                  aria-label={label as string}
                  required
                  disabled={busy}
                  value={value as string}
                  onChange={(e) => {
                    (setter as (s: string) => void)(e.target.value);
                    setResult(null);
                  }}
                >
                  <option value="">Choose a saved answer</option>
                  {query.data?.items.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.generated_at.slice(0, 19).replace('T', ' ')} UTC · {item.question} ·
                      cutoff {item.as_of}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <button className="btn primary" disabled={busy}>
              {busy ? 'Comparing…' : 'Compare saved analyses'}
            </button>
          </form>
        </Panel>
      )}
      {error && (
        <p role="alert" className="library-notice">
          {error}
        </p>
      )}
      {result && (
        <section aria-label="Research changes">
          <div className="library-toolbar">
            <h2>Your evidence, side by side.</h2>
            <button
              className="btn"
              onClick={() => download(symbol + '-research-changes.json', result)}
            >
              <Download size={14} />
              Export comparison
            </button>
          </div>
          <div className="library-snapshots">
            {[result.before, result.after].map((snap, i) => (
              <Panel
                key={snap.id}
                title={i ? 'Later analysis' : 'Earlier analysis'}
                sub={'Valuation cutoff ' + snap.as_of}
              >
                <strong className="library-score">
                  {number(snap.score)} <small>/ 100</small>
                </strong>
                <p>
                  {snap.view.replaceAll('_', ' ')} ·{' '}
                  {snap.data_status === 'simulated' ? 'Sample data' : snap.data_status}
                </p>
                <p className="small muted">
                  {snap.dataset_version} · saved {snap.generated_at}
                </p>
                <details>
                  <summary>Saved evidence digest</summary>
                  <code className="library-hash">{snap.evidence_hash}</code>
                </details>
              </Panel>
            ))}
          </div>
          <p className="library-notice">
            {result.changed_observations} observations changed · {result.parameter_changes.length}{' '}
            parameter groups changed · source version{' '}
            {result.source_version_changed ? 'changed' : 'unchanged'}.
          </p>
          <Panel title="Applied parameters">
            <p>
              {result.parameter_changes.length
                ? 'These inputs changed between your saved answers.'
                : 'The comparison found no changes to your thresholds, minimum coverage or criterion definitions.'}
            </p>
            {result.parameter_changes.map((row) => (
              <details key={row.parameter}>
                <summary>{row.parameter.replaceAll('_', ' ')}</summary>
                <div className="library-snapshots">
                  <div>
                    <strong>Earlier</strong>
                    <pre>{JSON.stringify(row.before, null, 2)}</pre>
                  </div>
                  <div>
                    <strong>Later</strong>
                    <pre>{JSON.stringify(row.after, null, 2)}</pre>
                  </div>
                </div>
              </details>
            ))}
          </Panel>
          <Panel
            title="Underlying observations"
            sub="Changes can reflect a reporting-period change, a new source or different questions. A dash is unavailable, never zero."
          >
            <label className="library-check">
              <input
                type="checkbox"
                checked={onlyChanged}
                onChange={(e) => setOnlyChanged(e.target.checked)}
              />
              Show changed observations only
            </label>
            <div
              className="table-scroll"
              tabIndex={0}
              role="region"
              aria-label="Observation comparison"
            >
              <table>
                <thead>
                  <tr>
                    <th>Metric</th>
                    <th>Earlier</th>
                    <th>Later</th>
                    <th>Difference</th>
                  </tr>
                </thead>
                <tbody>
                  {result.observations
                    .filter((row) => !onlyChanged || row.changed)
                    .map((row) => (
                      <tr key={row.id}>
                        <th scope="row">
                          {row.name}
                          <small className="muted">
                            {row.id}
                            {row.period_changed ? ' · reporting period changed' : ''}
                          </small>
                        </th>
                        <td>
                          {row.before
                            ? number(row.before.value) + ' ' + row.before.unit
                            : 'Not included'}
                        </td>
                        <td>
                          {row.after
                            ? number(row.after.value) + ' ' + row.after.unit
                            : 'Not included'}
                        </td>
                        <td>
                          {row.comparable
                            ? number(row.delta, 6) + ' ' + row.after?.unit
                            : 'Not comparable'}
                          {row.changed && row.comparable && row.delta === 0 && (
                            <small className="muted">Dates or source changed</small>
                          )}
                          <details>
                            <summary>Dates and sources</summary>
                            {[row.before, row.after].map((v, i) => (
                              <div key={i}>
                                <strong>{i ? 'Later' : 'Earlier'}</strong>
                                <p>
                                  {v
                                    ? `Period ${v.period_end || 'unavailable'} · as of ${v.as_of || 'unavailable'} · ${v.validity_status}`
                                    : 'Not included in this answer'}
                                </p>
                                {v?.reason && <p>{v.reason}</p>}
                                {v && <p>Formula: {v.formula}</p>}
                                {v?.source_refs.map((ref, n) => (
                                  <p className="library-hash" key={n}>
                                    {ref}
                                  </p>
                                ))}
                                {v?.source_snapshot_id && (
                                  <code className="library-hash">{v.source_snapshot_id}</code>
                                )}
                              </div>
                            ))}
                          </details>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
            {!result.observations.some((row) => !onlyChanged || row.changed) && (
              <p>
                No observation changes in these saved answers. Review the parameter changes
                separately.
              </p>
            )}
          </Panel>
          <p className="small muted">{result.notice}</p>
          <p className="stock-chat-risk">{result.disclaimer}</p>
        </section>
      )}
      {!result && <p className="stock-chat-risk">{query.data?.disclaimer}</p>}
    </>
  );
}
