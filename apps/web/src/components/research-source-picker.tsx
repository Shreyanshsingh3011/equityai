'use client';
import Link from 'next/link';
import { useQuery } from './shared';
export type CitationInput = {
  document_id: string;
  document_kind: string;
  page: number;
  excerpt: string;
};
type Document = {
  id: string;
  title: string;
  excerpts?: { page: number; text: string }[];
  pages?: { page: number; text: string }[];
};
export default function ResearchSourcePicker({
  symbol,
  value,
  onChange,
}: {
  symbol: string;
  value: CitationInput;
  onChange: (next: CitationInput) => void;
}) {
  const references = useQuery<{ items: Document[] }>(
      '/documents?symbol=' + encodeURIComponent(symbol),
    ),
    pdfs = useQuery<{ items: Document[] }>('/pdf-documents?symbol=' + encodeURIComponent(symbol));
  const pdf = useQuery<Document>(
    value.document_id && value.document_kind === 'pdf_document'
      ? '/pdf-documents/' + encodeURIComponent(value.document_id)
      : null,
  );
  const documents = [
    ...(references.data?.items || []).map((d) => ({ ...d, kind: 'research_document' })),
    ...(pdfs.data?.items || []).map((d) => ({ ...d, kind: 'pdf_document' })),
  ];
  const selected = documents.find((d) => d.id === value.document_id);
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
  return (
    <div className="research-source-picker">
      {(references.error || pdfs.error || pdf.error) && (
        <p role="alert">{references.error || pdfs.error || pdf.error}</p>
      )}
      <label className="field">
        Evidence document
        <select
          aria-label="Evidence document"
          required
          value={value.document_id}
          onChange={(e) => {
            const doc = documents.find((d) => d.id === e.target.value);
            onChange({
              document_id: e.target.value,
              document_kind: doc?.kind || 'research_document',
              page: 1,
              excerpt: '',
            });
          }}
        >
          <option value="">Choose a private source</option>
          {value.document_id && !selected && (
            <option value={value.document_id}>
              {references.loading || pdfs.loading
                ? 'Loading selected source…'
                : 'Selected source unavailable · choose another'}
            </option>
          )}
          {documents.map((d) => (
            <option key={d.id} value={d.id}>
              {d.title}
            </option>
          ))}
        </select>
      </label>
      {value.document_id && !selected && !references.loading && !pdfs.loading && (
        <p className="notice">
          The selected source is unavailable in this company library. Choose an available source
          before saving.
        </p>
      )}
      <div className="earnings-actions">
        <Link className="text-link" href={'/documents?symbol=' + encodeURIComponent(symbol)}>
          Add a source reference ↗
        </Link>
        <Link className="text-link" href={'/pdf-reader?symbol=' + encodeURIComponent(symbol)}>
          Upload a PDF ↗
        </Link>
      </div>
      {excerpts && excerpts.length > 0 && (
        <details>
          <summary>Choose an exact excerpt</summary>
          <div className="earnings-excerpts">
            {excerpts.map((p, i) => (
              <button
                type="button"
                key={i}
                onClick={() => onChange({ ...value, page: p.page, excerpt: p.text })}
              >
                Page {p.page} · {p.text}
              </button>
            ))}
          </div>
        </details>
      )}
      <label className="field">
        Evidence page
        <input
          required
          type="number"
          min={1}
          max={10000}
          value={value.page}
          onChange={(e) => onChange({ ...value, page: Number(e.target.value) })}
        />
      </label>
      <label className="field">
        Exact evidence excerpt
        <textarea
          aria-label="Exact evidence excerpt"
          required
          minLength={2}
          maxLength={2000}
          value={value.excerpt}
          onChange={(e) => onChange({ ...value, excerpt: e.target.value })}
        />
      </label>
    </div>
  );
}
