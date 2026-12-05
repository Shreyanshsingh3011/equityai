'use client';

import { useState } from 'react';
import Link from 'next/link';
import { CalendarDays, ExternalLink } from 'lucide-react';
import { filingDate } from '@/lib/issuer-filings';
import { CompanyMark, Empty, ErrorState, Loading, Panel, useAlpha, useQuery } from './shared';

type CalendarEntry = {
  symbol: string;
  company: string;
  status: 'confirmed' | 'tentative' | 'window' | 'pending' | 'review_due';
  scheduledOn: string | null;
  windowLabel: string | null;
  sourceUrl: string;
  sourceLabel: string;
};

type Calendar = {
  periodEnd: string;
  checkedOn: string;
  items: CalendarEntry[];
};

const states: Record<CalendarEntry['status'], string> = {
  confirmed: 'Confirmed',
  tentative: 'Tentative date',
  window: 'Issuer window',
  pending: 'Date pending',
  review_due: 'Source recheck due',
};

export default function ResultsCalendar() {
  const { user, sessionReady } = useAlpha();
  const calendar = useQuery<Calendar>('/issuer-filings/calendar');
  const followed = useQuery<{ symbols: string[] }>(
    user ? '/issuer-filings/calendar/followed' : null,
  );
  const [choice, setChoice] = useState<'all' | 'mine' | null>(null);
  const choosingDefault = choice === null && (!sessionReady || followed.loading);
  const scope = choice ?? (followed.data?.symbols.length ? 'mine' : 'all');
  const data = calendar.data;
  const entries = data?.items.filter(
    (item) => scope === 'all' || followed.data?.symbols.includes(item.symbol),
  );

  return (
    <Panel
      title="Upcoming results"
      sub={data ? `Reporting period ending ${filingDate(data.periodEnd)} · India time` : undefined}
      action={<CalendarDays size={20} aria-hidden="true" />}
    >
      <div className="results-calendar">
        <div className="results-calendar-filters" aria-label="Results calendar filters">
          <button className="btn" aria-pressed={scope === 'all'} onClick={() => setChoice('all')}>
            All pilot companies
          </button>
          <button className="btn" aria-pressed={scope === 'mine'} onClick={() => setChoice('mine')}>
            My companies
          </button>
        </div>
        {calendar.error ? (
          <ErrorState message={calendar.error} retry={calendar.reload} />
        ) : !data ||
          choosingDefault ||
          (scope === 'mine' && (!sessionReady || followed.loading)) ? (
          <Loading />
        ) : scope === 'mine' && !user ? (
          <Empty
            title="See your followed companies"
            description="Sign in to filter dates by your watchlist and followed filing theses."
            action={
              <Link className="btn primary" href="/account">
                Sign in
              </Link>
            }
          />
        ) : scope === 'mine' && followed.error ? (
          <ErrorState message={followed.error} retry={followed.reload} />
        ) : !entries?.length ? (
          <Empty
            title="No pilot companies followed yet"
            description="Add a pilot company to your watchlist or follow a filing thesis, then return here."
            action={
              <button className="btn" onClick={() => setChoice('all')}>
                See all pilot companies
              </button>
            }
          />
        ) : (
          <>
            <p className="small muted results-calendar-checked">
              Issuer sources checked on{' '}
              <time dateTime={data.checkedOn}>{filingDate(data.checkedOn)}</time>.
              {scope === 'mine' && ' Showing your watchlist and followed filing theses.'}
            </p>
            <div className="results-calendar-list">
              {entries.map((item) => (
                <article
                  className="results-calendar-row"
                  key={item.symbol}
                  aria-label={item.symbol}
                >
                  <div className="results-calendar-company">
                    <CompanyMark symbol={item.symbol} />
                    <div>
                      <Link href={`/stocks/${encodeURIComponent(item.symbol)}`}>
                        <strong>{item.company}</strong>
                      </Link>
                      <small>{item.symbol}</small>
                    </div>
                  </div>
                  <div className="results-calendar-date">
                    <span
                      className={`badge ${item.status === 'confirmed' ? 'green' : item.status === 'review_due' ? 'amber' : ''}`}
                    >
                      {states[item.status]}
                    </span>
                    {item.scheduledOn ? (
                      <strong>
                        {item.status === 'review_due' && 'Last listed · '}
                        <time dateTime={item.scheduledOn}>{filingDate(item.scheduledOn)}</time>
                      </strong>
                    ) : item.windowLabel ? (
                      <strong>{item.windowLabel}</strong>
                    ) : (
                      <span className="small muted">Check issuer updates for a date</span>
                    )}
                  </div>
                  <a
                    className="text-link"
                    href={item.sourceUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {item.sourceLabel} <ExternalLink size={13} aria-hidden="true" />
                  </a>
                </article>
              ))}
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}
