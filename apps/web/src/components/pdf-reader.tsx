'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import {
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Download,
  Upload,
  Search,
  Trash2,
  ShieldCheck,
} from 'lucide-react';
import { api, number } from '@/lib/api';
import type { Stock } from '@/lib/types';
import { useAlpha, useQuery, PageTitle, Panel, Empty, Loading, ErrorState } from './shared';
type Page = {
  page: number;
  text: string;
  text_available: boolean;
  truncated: boolean;
  table_rows: { text: string; cells: string[] }[];
};
type Pdf = {
  id: string;
  title: string;
  symbol: string;
  published_on: string;
  period_end: string | null;
  page_count: number;
  text_pages: number;
  byte_size: number;
  file_hash: string;
  content_hash: string;
  truncated: boolean;
  pages: Page[];
};
type Hit = { page: number; text: string; matched_terms: number };
type Answer = { status: string; citations: Hit[]; notice: string; disclaimer: string };
type Figure = {
  id: string;
  page: number;
  label: string;
  value: number;
  unit: string;
  period_end: string;
  review_status: string;
};
function OriginalPage({ id, page }: { id: string; page: number }) {
  const [show, setShow] = useState(false),
    [failed, setFailed] = useState(false);
  return (
    <div className="pilot-original-page">
      <button
        type="button"
        className="btn"
        onClick={() => {
          setFailed(false);
          setShow(!show);
        }}
      >
        {show ? 'Hide original page preview' : 'Preview original page'}
      </button>
      <p className="small muted">
        Original-page image, rendered locally. Preview allowance: 30 pages per account per UTC day.
      </p>
      {show &&
        (failed ? (
          <p role="alert">
            Preview unavailable or the free allowance was reached. You can still inspect the
            extracted text or download the original.
          </p>
        ) : (
          <img
            src={'/api/v1/pdf-documents/' + id + '/pages/' + page + '/preview'}
            alt={'Original PDF page ' + page}
            onError={() => setFailed(true)}
          />
        ))}
    </div>
  );
}
export default function PdfReaderPage() {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [symbol, setSymbol] = useState('TCS'),
    [error, setError] = useState('');
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  useEffect(() => {
    const p = new URLSearchParams(window.location.search).get('symbol');
    if (p) setSymbol(p);
  }, []);
  if (!sessionReady) return <Loading />;
  return (
    <div className="pilot-pdf">
      <PageTitle
        eyebrow="READ THE ORIGINAL EVIDENCE"
        title="The source, one page at a time."
        description="Upload a private PDF, inspect extracted pages and keep the citation with your research."
      />
      <div className="pilot-toolbar">
        <label className="field">
          PDF company
          <select
            aria-label="PDF company"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {!companies.data?.items.some((c) => c.symbol === symbol) && <option>{symbol}</option>}
            {companies.data?.items.map((c) => (
              <option value={c.symbol} key={c.symbol}>
                {c.symbol} · {c.name}
              </option>
            ))}
          </select>
        </label>
        <Link className="btn" href={'/documents?symbol=' + encodeURIComponent(symbol)}>
          My source references
        </Link>
        <Link className="btn" href={'/stocks/' + encodeURIComponent(symbol)}>
          Stock brief
        </Link>
      </div>
      {error && <p role="alert">{error}</p>}
      {!user ? (
        <Empty
          title="Your uploaded PDFs stay private."
          description="Sign in or start a private sample workspace. No company reports are invented or preloaded."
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
        <PrivateReader key={user.id + ':' + symbol} symbol={symbol} />
      )}
    </div>
  );
}
function PrivateReader({ symbol }: { symbol: string }) {
  const { notify } = useAlpha();
  const list = useQuery<{ items: Omit<Pdf, 'pages'>[]; notice: string; disclaimer: string }>(
    '/pdf-documents?symbol=' + encodeURIComponent(symbol),
  );
  const [selected, setSelected] = useState(''),
    [title, setTitle] = useState(''),
    [published, setPublished] = useState(''),
    [period, setPeriod] = useState(''),
    [file, setFile] = useState<File | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [uploadOpen, setUploadOpen] = useState(false);
  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!file || busy) return;
    setBusy(true);
    setError('');
    try {
      if (file.size > 4194304) throw Error('Use a PDF no larger than 4 MiB.');
      const p = new URLSearchParams({ symbol, title, published_on: published });
      if (period) p.set('period_end', period);
      const r = await fetch('/api/v1/pdf-documents/upload?' + p, {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/pdf' },
        body: file,
      });
      const value = await r.json();
      if (!r.ok) throw Error(value.error?.message || 'The PDF could not be uploaded.');
      setSelected(value.id);
      list.reload();
      setUploadOpen(false);
      setFile(null);
      setTitle('');
      notify('PDF saved privately. Check its extracted pages against the original.');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <div className="library-notice">
        <ShieldCheck size={20} />
        <p>
          Free local extraction. No paid AI or external document service. Up to 4 MiB and 150 pages
          per PDF; 12 MiB per account. Scanned pages have no searchable text here; you can still
          preview or download them.
        </p>
      </div>
      <div className="pilot-toolbar">
        <label className="field">
          Saved PDF
          <select
            aria-label="Saved PDF"
            value={selected}
            onChange={(e) => setSelected(e.target.value)}
          >
            <option value="">Choose an uploaded PDF</option>
            {list.data?.items.map((p) => (
              <option key={p.id} value={p.id}>
                {p.title} · {p.page_count} pages
              </option>
            ))}
          </select>
        </label>
        <button
          className="btn primary"
          aria-expanded={uploadOpen}
          onClick={() => setUploadOpen(!uploadOpen)}
        >
          <Upload size={15} />
          Upload a PDF
        </button>
      </div>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      {list.error && <ErrorState message={list.error} retry={list.reload} />}
      {uploadOpen && (
        <Panel title="Add a private PDF">
          <form className="library-form pilot-panel-body" onSubmit={upload}>
            <label>
              PDF file
              <input
                required
                type="file"
                accept="application/pdf,.pdf"
                onChange={(e) => {
                  const value = e.target.files?.[0] || null;
                  setFile(value);
                  if (value && !title) setTitle(value.name.replace(/\.pdf$/i, ''));
                }}
              />
            </label>
            <label>
              PDF title
              <input
                required
                minLength={2}
                maxLength={160}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </label>
            <label>
              PDF publication date
              <input
                type="date"
                required
                value={published}
                onChange={(e) => setPublished(e.target.value)}
              />
            </label>
            <label>
              PDF reporting period end
              <input type="date" value={period} onChange={(e) => setPeriod(e.target.value)} />
            </label>
            <p className="small muted">
              Upload only material you are entitled to retain. Text extraction may change layout or
              omit content; always check the original. Uploads are not independently verified.
            </p>
            <button className="btn primary" disabled={busy || !file}>
              {busy ? 'Extracting safely…' : 'Upload and extract PDF'}
            </button>
          </form>
        </Panel>
      )}
      {selected ? (
        <Document
          key={selected}
          id={selected}
          onDeleted={() => {
            setSelected('');
            list.reload();
          }}
        />
      ) : list.loading ? (
        <Loading />
      ) : (
        <Empty
          title="Choose the evidence you want to read."
          description="Upload an original PDF or choose one from your private library. A source link alone does not supply the document’s full contents."
        />
      )}
      <p className="stock-chat-risk">{list.data?.disclaimer}</p>
    </>
  );
}
function Document({ id, onDeleted }: { id: string; onDeleted: () => void }) {
  const query = useQuery<Pdf>('/pdf-documents/' + id),
    figures = useQuery<{ items: Figure[] }>('/pdf-documents/' + id + '/figures');
  const [pageNo, setPageNo] = useState(1),
    [question, setQuestion] = useState(''),
    [answer, setAnswer] = useState<Answer | null>(null),
    [highlight, setHighlight] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [deleting, setDeleting] = useState(false),
    [excerpt, setExcerpt] = useState(''),
    [label, setLabel] = useState(''),
    [value, setValue] = useState(''),
    [unit, setUnit] = useState(''),
    [period, setPeriod] = useState(''),
    [confirmed, setConfirmed] = useState(false);
  if (query.error) return <ErrorState message={query.error} retry={query.reload} />;
  if (!query.data) return <Loading />;
  const doc = query.data,
    page = doc.pages[pageNo - 1];
  function choose(hit: Hit) {
    setPageNo(hit.page);
    setHighlight(hit.text);
    setExcerpt(hit.text);
    setConfirmed(false);
  }
  async function ask(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setAnswer(null);
    try {
      setAnswer(await api<Answer>('/pdf-documents/' + id + '/ask', { question }));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function review(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/pdf-documents/' + id + '/figures', {
        page: pageNo,
        excerpt,
        label,
        value: Number(value),
        unit,
        period_end: period,
        confirmed,
      });
      figures.reload();
      setConfirmed(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await api('/pdf-documents/' + id, undefined, 'DELETE');
      onDeleted();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const at = highlight ? page.text.indexOf(highlight) : -1;
  return (
    <section className="pilot-document" aria-label="Private PDF reader">
      <div className="pilot-toolbar">
        <div>
          <h2>{doc.title}</h2>
          <p className="small muted">
            Uploaded, unverified · published {doc.published_on} · {doc.text_pages}/{doc.page_count}{' '}
            pages contain extractable text
          </p>
        </div>
        <a className="btn" href={'/api/v1/pdf-documents/' + id + '/file'}>
          <Download size={14} />
          Download original PDF
        </a>
      </div>
      {doc.truncated && (
        <p className="notice">
          Some page text was truncated to keep extraction bounded. Consult the original PDF.
        </p>
      )}
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <div className="pilot-reader-grid">
        <Panel
          title="Extracted page text"
          sub="Text view, not a faithful rendering of the original page."
        >
          <div className="pilot-panel-body">
            <OriginalPage key={pageNo} id={id} page={pageNo} />
            <div className="pilot-page-controls">
              <button
                className="btn"
                aria-label="Previous PDF page"
                disabled={pageNo <= 1}
                onClick={() => {
                  setPageNo((p) => p - 1);
                  setHighlight('');
                  setExcerpt('');
                }}
              >
                <ChevronLeft size={16} />
              </button>
              <label>
                PDF page
                <select
                  aria-label="PDF page"
                  value={pageNo}
                  onChange={(e) => {
                    setPageNo(Number(e.target.value));
                    setHighlight('');
                    setExcerpt('');
                  }}
                >
                  {doc.pages.map((p) => (
                    <option key={p.page} value={p.page}>
                      {p.page}
                    </option>
                  ))}
                </select>
              </label>
              <span>of {doc.page_count}</span>
              <button
                className="btn"
                aria-label="Next PDF page"
                disabled={pageNo >= doc.page_count}
                onClick={() => {
                  setPageNo((p) => p + 1);
                  setHighlight('');
                  setExcerpt('');
                }}
              >
                <ChevronRight size={16} />
              </button>
            </div>
            {page.text_available ? (
              <pre
                className="pilot-page-text"
                tabIndex={0}
                aria-label={'Extracted text for page ' + pageNo}
              >
                {at >= 0 ? (
                  <>
                    {page.text.slice(0, at)}
                    <mark>{highlight}</mark>
                    {page.text.slice(at + highlight.length)}
                  </>
                ) : (
                  page.text
                )}
              </pre>
            ) : (
              <Empty
                title="No extractable text on this page."
                description="This may be a scan or image. OCR is not enabled; the reader will not invent its contents."
              />
            )}
            {page.truncated && (
              <p className="small muted">Page text is truncated. Check the original.</p>
            )}
          </div>
        </Panel>
        <div>
          <Panel
            title="Find evidence in this PDF"
            sub="Question terms retrieve exact extracted passages. No generated conclusion."
          >
            <form className="pilot-panel-body" onSubmit={ask}>
              <label className="field">
                Question for this PDF
                <input
                  required
                  minLength={2}
                  maxLength={300}
                  value={question}
                  onChange={(e) => {
                    setQuestion(e.target.value);
                    setAnswer(null);
                  }}
                  placeholder="What does it say about operating margins?"
                />
              </label>
              <button className="btn primary" disabled={busy}>
                <Search size={14} />
                Find cited passages
              </button>
            </form>
            {answer && (
              <div className="pilot-panel-body" role="status">
                {answer.status === 'insufficient_evidence' ? (
                  <p>
                    No matching evidence in the extracted pages. Try a specific term or consult the
                    original.
                  </p>
                ) : (
                  answer.citations.map((hit, i) => (
                    <button className="pilot-citation" key={i} onClick={() => choose(hit)}>
                      <BookOpen size={15} />
                      <span>
                        {hit.text}
                        <small>Open and highlight page {hit.page}</small>
                      </span>
                    </button>
                  ))
                )}
                <p className="small muted">{answer.notice}</p>
              </div>
            )}
          </Panel>
          <Panel title="PDF integrity and provenance">
            <div className="pilot-panel-body">
              <p>
                Reporting period {doc.period_end || 'not supplied'}. Extraction and source
                authenticity are separate.
              </p>
              <details>
                <summary>Stored digests</summary>
                <p>Original file SHA-256</p>
                <code className="library-hash">{doc.file_hash}</code>
                <p>Extracted content SHA-256</p>
                <code className="library-hash">{doc.content_hash}</code>
              </details>
              {deleting ? (
                <>
                  <button className="btn" disabled={busy} onClick={remove}>
                    Delete PDF permanently
                  </button>
                  <button className="btn" onClick={() => setDeleting(false)}>
                    Cancel PDF deletion
                  </button>
                </>
              ) : (
                <button className="btn" onClick={() => setDeleting(true)}>
                  <Trash2 size={14} />
                  Delete this PDF
                </button>
              )}
            </div>
          </Panel>
        </div>
      </div>
      <Panel
        title="Review financial table rows"
        sub="Layout detection does not establish column meaning, units or accuracy. Check the original PDF."
      >
        <div className="pilot-panel-body">
          {page.table_rows.length ? (
            <div
              className="table-scroll"
              tabIndex={0}
              role="region"
              aria-label="Extracted financial rows"
            >
              <table>
                <thead>
                  <tr>
                    <th>Detected row · original text</th>
                    <th>Review</th>
                  </tr>
                </thead>
                <tbody>
                  {page.table_rows.map((row, i) => (
                    <tr key={i}>
                      <td>
                        <code>{row.cells.join(' | ')}</code>
                      </td>
                      <td>
                        <button
                          className="btn"
                          onClick={() => {
                            setExcerpt(row.text);
                            setHighlight(row.text);
                            setConfirmed(false);
                          }}
                        >
                          Review this row
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p>
              No aligned numeric rows were detected on this page. You can paste an exact excerpt
              below for manual review.
            </p>
          )}
          <form className="library-form" onSubmit={review}>
            <label className="library-wide">
              Exact source excerpt
              <textarea
                required
                minLength={2}
                maxLength={2000}
                value={excerpt}
                onChange={(e) => {
                  setExcerpt(e.target.value);
                  setConfirmed(false);
                }}
              />
            </label>
            <label>
              Reviewed figure label
              <input
                required
                minLength={2}
                maxLength={100}
                value={label}
                onChange={(e) => setLabel(e.target.value)}
              />
            </label>
            <label>
              Reviewed numeric value
              <input
                required
                type="number"
                step="any"
                value={value}
                onChange={(e) => setValue(e.target.value)}
              />
            </label>
            <label>
              Reviewed unit and currency
              <input
                required
                maxLength={60}
                placeholder="e.g. INR millions"
                value={unit}
                onChange={(e) => setUnit(e.target.value)}
              />
            </label>
            <label>
              Reviewed reporting period end
              <input
                required
                type="date"
                value={period}
                onChange={(e) => setPeriod(e.target.value)}
              />
            </label>
            <label className="library-wide pilot-check">
              <input
                type="checkbox"
                required
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              I checked the original page, figure, unit and reporting period.
            </label>
            <button className="btn primary" disabled={busy || !confirmed}>
              Save reviewed figure
            </button>
          </form>
          <p className="small muted">
            Reviewed figures remain user-confirmed notes. They do not enter market calculations or
            count toward independent indicator validation.
          </p>
          {figures.error && <ErrorState message={figures.error} retry={figures.reload} />}
          <ul>
            {figures.data?.items.map((f) => (
              <li key={f.id}>
                {f.label}: {number(f.value)} {f.unit} · period {f.period_end} · page {f.page} · user
                confirmed, not independently validated
              </li>
            ))}
          </ul>
        </div>
      </Panel>
    </section>
  );
}
