import Link from 'next/link';
import { Bell, Trash2 } from 'lucide-react';
import { percent } from '@/lib/api';
import {
  filingDate,
  filingRupees,
  filingURL,
  type FilingSnapshot,
  type FilingThesis,
} from '@/lib/issuer-filings';
import { Panel } from './shared';

const statusLabels: Record<FilingThesis['status'], string> = {
  waiting_for_update: 'Waiting for a later filing',
  review: 'Condition met · review',
  updated_no_match: 'Later filing · condition unmet',
  insufficient_data: 'Growth comparison unavailable',
  unavailable: 'Comparable filing unavailable',
};

function FilingBasis({
  snapshot,
  title,
  incomeLabel,
  precision,
}: {
  snapshot: FilingSnapshot;
  title: string;
  incomeLabel: string;
  precision: number;
}) {
  const format = filingRupees(precision);
  return (
    <div className="issuer-filing-figure">
      <strong>{title}</strong>
      <small>Year ended {filingDate(snapshot.periodEnd)}</small>
      <span>
        {incomeLabel} ₹{format.format(snapshot.source.figures.income.current)} cr ·{' '}
        {percent(snapshot.incomeGrowth)} YoY
      </span>
      <span>
        Profit ₹{format.format(snapshot.source.figures.profit.current)} cr ·{' '}
        {percent(snapshot.profitGrowth)} YoY
      </span>
      <a
        className="text-link"
        href={filingURL(snapshot.source)}
        target="_blank"
        rel="noopener noreferrer"
      >
        {title} PDF · page {snapshot.source.page}
      </a>
    </div>
  );
}

export default function FilingThesisList({
  theses,
  busy,
  remove,
}: {
  theses: FilingThesis[];
  busy: boolean;
  remove: (id: string) => void;
}) {
  return (
    <Panel
      title="Followed filing theses"
      sub="Checks compare later reviewed filings with the version you followed."
    >
      <div className="pilot-panel-body issuer-follow-list">
        {!theses.length && (
          <p className="small muted">
            Open a{' '}
            <Link className="text-link" href="/#home-filings-title">
              company filing
            </Link>{' '}
            to follow a thesis.
          </p>
        )}
        {theses.map((thesis) => (
          <article
            className="issuer-answer linked-workspace-row"
            id={`filing-follow-${thesis.id}`}
            key={thesis.id}
          >
            <div className="issuer-follow-heading">
              <div>
                <h3>
                  <Link href={`/stocks/${encodeURIComponent(thesis.symbol)}#issuer-filings`}>
                    {thesis.symbol}
                  </Link>
                  {' · '}
                  {thesis.label}
                  {thesis.threshold === null ? '' : ` · ${thesis.threshold}%`}
                </h3>
                <span className={`badge ${thesis.status === 'review' ? 'amber' : ''}`}>
                  <Bell size={13} aria-hidden="true" /> {statusLabels[thesis.status]}
                </span>
              </div>
              <button
                className="btn"
                disabled={busy}
                type="button"
                onClick={() => remove(thesis.id)}
                aria-label={`Unfollow ${thesis.symbol} filing thesis`}
              >
                <Trash2 size={14} aria-hidden="true" /> Unfollow
              </button>
            </div>
            <div className="issuer-filing-figures">
              <FilingBasis
                snapshot={thesis.baseline}
                title="Saved baseline"
                incomeLabel={thesis.incomeLabel}
                precision={thesis.precision}
              />
              {thesis.current &&
                thesis.status !== 'unavailable' &&
                thesis.current.version !== thesis.baseline.version && (
                  <FilingBasis
                    snapshot={thesis.current}
                    title="Later filing"
                    incomeLabel={thesis.incomeLabel}
                    precision={thesis.precision}
                  />
                )}
            </div>
          </article>
        ))}
      </div>
    </Panel>
  );
}
