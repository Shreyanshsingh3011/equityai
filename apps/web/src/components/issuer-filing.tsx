import { useState } from 'react';
import Link from 'next/link';
import { Bell, ExternalLink, GitCompareArrows, MessageSquare } from 'lucide-react';
import { filingDate, filingRupees, filingURL, type IssuerFiling } from '@/lib/issuer-filings';
import { AskIssuerFiling, FollowIssuerFiling } from './issuer-filing-actions';
import { Panel } from './shared';

export default function IssuerFilingPanel({ filing }: { filing: IssuerFiling }) {
  const [action, setAction] = useState<'ask' | 'follow' | null>(null);
  const corrections = filing.corrections;
  const source = corrections.at(-1) ?? filing.original;
  const rupees = filingRupees(filing.precision);
  const figures = [
    { label: filing.incomeLabel, values: source.figures.income },
    { label: 'Profit attributable to shareholders', values: source.figures.profit },
  ];
  return (
    <div id="issuer-filings" className="linked-workspace-row">
      <Panel
        title="Issuer filings"
        sub={`Audited consolidated results · Years ended ${filingDate(filing.periodEnd)} and ${filingDate(filing.priorPeriodEnd)}`}
        action={<span className="badge green">ISSUER REPORTED</span>}
      >
        <div className="pilot-panel-body issuer-filing">
          <div className="issuer-filing-figures">
            {figures.map(({ label, values }) => (
              <div className="issuer-filing-figure" key={label}>
                <h3>{label}</h3>
                <small>Year ended {filingDate(filing.periodEnd)}</small>
                <strong>₹{rupees.format(values.current)} cr</strong>
                <small>
                  {filingDate(filing.priorPeriodEnd)} · ₹{rupees.format(values.prior)} cr
                </small>
              </div>
            ))}
          </div>
          <div className="issuer-filing-source">
            <a className="btn" href={filingURL(source)} target="_blank" rel="noopener noreferrer">
              Open original PDF · page {source.page} <ExternalLink size={14} aria-hidden="true" />
            </a>
            <p className="small muted">
              {source.title} · {filingDate(source.publishedOn)}
            </p>
          </div>
          <div className="issuer-actions">
            <button
              className="btn primary"
              type="button"
              aria-expanded={action === 'ask'}
              aria-controls="issuer-filing-actions"
              onClick={() => setAction(action === 'ask' ? null : 'ask')}
            >
              <MessageSquare size={15} aria-hidden="true" /> Ask this filing
            </button>
            <button
              className="btn"
              type="button"
              aria-expanded={action === 'follow'}
              aria-controls="issuer-filing-actions"
              onClick={() => setAction(action === 'follow' ? null : 'follow')}
            >
              <Bell size={15} aria-hidden="true" /> Follow a thesis
            </button>
            {filing.peerGroup && (
              <Link className="btn" href={`/compare/filings/${filing.peerGroup}`}>
                <GitCompareArrows size={15} aria-hidden="true" /> Compare with peer
              </Link>
            )}
          </div>
          <div id="issuer-filing-actions" hidden={!action}>
            <div hidden={action !== 'ask'}>
              <AskIssuerFiling filing={filing} />
            </div>
            <div hidden={action !== 'follow'}>
              <FollowIssuerFiling filing={filing} />
            </div>
          </div>
          <details>
            <summary>Filing history</summary>
            {corrections.length > 0 ? (
              <ul>
                {[filing.original, ...corrections].map((version, i) => (
                  <li key={`${version.publishedOn}:${version.pdf}`}>
                    <a href={filingURL(version)} target="_blank" rel="noopener noreferrer">
                      {filingDate(version.publishedOn)} ·{' '}
                      {i === 0 ? 'Original filing' : 'Correction'}
                    </a>
                    {'reason' in version && <p>{String(version.reason)}</p>}
                    <p>
                      {filing.incomeLabel} ₹{rupees.format(version.figures.income.current)} cr ·
                      profit ₹{rupees.format(version.figures.profit.current)} cr for the year ended{' '}
                      {filingDate(filing.periodEnd)}.
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <p>No later correction is linked for these figures in the pilot.</p>
            )}
          </details>
          <p className="small muted">
            Filing questions use the issuer figures above. Stock scores and Analysis chat use the
            active market dataset.
          </p>
        </div>
      </Panel>
    </div>
  );
}
