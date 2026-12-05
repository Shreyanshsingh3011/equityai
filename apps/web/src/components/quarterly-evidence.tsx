'use client';

import { useState } from 'react';
import { ArrowUpRight, ExternalLink } from 'lucide-react';
import { filingDate } from '@/lib/issuer-filings';
import { Panel } from './shared';

type QuarterlySource = { url: string; locator: string };
type Preview = QuarterlySource & { publisher: string; publishedOn: string };
export type QuarterlyEvidence = {
  periodEnd: string;
  reportedOn: string;
  filing: QuarterlySource;
  metrics: {
    kind: 'revenue' | 'profit';
    expectedCr: number;
    reportedCr: number;
    differencePct: number;
    preview: Preview;
  }[];
};

const money = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
const percent = new Intl.NumberFormat('en-IN', {
  style: 'percent',
  maximumFractionDigits: 2,
  signDisplay: 'exceptZero',
});
const labels = {
  revenue: 'Revenue from operations',
  profit: 'Profit attributable to shareholders',
};

export function QuarterSources({ quarter }: { quarter: QuarterlyEvidence }) {
  const previews = new Map<string, { source: Preview; locators: Set<string> }>();
  for (const { preview } of quarter.metrics) {
    const key = preview.url + preview.publishedOn;
    const entry = previews.get(key);
    if (entry) entry.locators.add(preview.locator);
    else previews.set(key, { source: preview, locators: new Set([preview.locator]) });
  }
  return (
    <div className="quarter-evidence-sources">
      {[...previews.values()].map(({ source, locators }) => (
        <div key={source.url + source.publishedOn}>
          <a href={source.url} target="_blank" rel="noopener noreferrer">
            {source.publisher} estimates <ExternalLink size={13} aria-hidden="true" />
          </a>
          <small>
            <time dateTime={source.publishedOn}>{filingDate(source.publishedOn)}</time>
            {' · '}
            {[...locators].join(' · ')}
          </small>
        </div>
      ))}
      <div>
        <a href={quarter.filing.url} target="_blank" rel="noopener noreferrer">
          Issuer results <ExternalLink size={13} aria-hidden="true" />
        </a>
        <small>
          <time dateTime={quarter.reportedOn}>{filingDate(quarter.reportedOn)}</time>
          {' · '}
          {quarter.filing.locator}
        </small>
      </div>
    </div>
  );
}

export default function QuarterlyEvidencePanel({
  quarters,
  openChat,
}: {
  quarters: QuarterlyEvidence[];
  openChat: (question: string) => void;
}) {
  const [period, setPeriod] = useState(quarters[0]?.periodEnd);
  const quarter = quarters.find((row) => row.periodEnd === period) ?? quarters[0];
  if (!quarter) return null;
  const direction = quarter.metrics.map((metric) => Math.sign(metric.differencePct));
  const diverged = direction.includes(1) && direction.includes(-1);
  return (
    <div id="earnings-expectations" className="linked-workspace-row">
      <Panel
        title="Earnings versus expectations"
        sub="Consolidated figures in ₹ crore, compared with broker estimates published before results."
      >
        <div className="pilot-panel-body quarter-evidence">
          <div className="quarter-evidence-period">
            <label className="field">
              Quarter ended
              <select value={quarter.periodEnd} onChange={(event) => setPeriod(event.target.value)}>
                {quarters.map((row) => (
                  <option key={row.periodEnd} value={row.periodEnd}>
                    {filingDate(row.periodEnd)}
                  </option>
                ))}
              </select>
            </label>
            <span className="small muted">
              Reported <time dateTime={quarter.reportedOn}>{filingDate(quarter.reportedOn)}</time>
            </span>
          </div>
          <div className="quarter-evidence-metrics">
            {quarter.metrics.map((metric) => {
              const difference = metric.differencePct;
              const position = difference > 0 ? 'above' : difference < 0 ? 'below' : 'in line';
              return (
                <div className="quarter-evidence-metric" key={metric.kind}>
                  <h3>{labels[metric.kind]}</h3>
                  <dl>
                    <div>
                      <dt>Expected</dt>
                      <dd>₹{money.format(metric.expectedCr)}</dd>
                    </div>
                    <div>
                      <dt>Reported</dt>
                      <dd>₹{money.format(metric.reportedCr)}</dd>
                    </div>
                    <div>
                      <dt>Difference</dt>
                      <dd className={'quarter-difference ' + position.replace(' ', '-')}>
                        {percent.format(difference / 100)} <span>{position}</span>
                      </dd>
                    </div>
                  </dl>
                </div>
              );
            })}
          </div>
          {diverged ? (
            <p className="small muted">
              Revenue and shareholder profit came in on opposite sides of the estimates.
            </p>
          ) : quarter.metrics.length === 1 ? (
            <p className="small muted">
              A comparable shareholder profit estimate is unavailable for this quarter.
            </p>
          ) : null}
          <QuarterSources quarter={quarter} />
          <button
            className="text-link brief-chat-link"
            type="button"
            onClick={() => openChat('Compare earnings with expectations for ' + quarter.periodEnd)}
          >
            Ask about this quarter <ArrowUpRight size={14} aria-hidden="true" />
          </button>
        </div>
      </Panel>
    </div>
  );
}
