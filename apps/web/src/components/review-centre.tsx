'use client';
import Link from 'next/link';
import {
  Bell,
  NotebookPen,
  ShieldCheck,
  ArrowUpRight,
  RefreshCw,
  CalendarDays,
  Check,
} from 'lucide-react';
import type { ReviewCentre } from '@/lib/review-types';
import { number } from '@/lib/api';
import { useAlpha, useQuery, Loading, PageTitle, Panel, Empty, ErrorState } from './shared';

export default function ReviewCentrePage({ embedded = false }: { embedded?: boolean }) {
  const { user, sessionReady } = useAlpha();
  const query = useQuery<ReviewCentre>(user ? '/review-centre' : null);
  if (!sessionReady) return <Loading />;
  const data = query.data;
  const refresh = (
    <button className="btn" disabled={!user || query.loading} onClick={query.reload}>
      <RefreshCw size={14} />
      Refresh checks
    </button>
  );
  return (
    <div className="review-centre">
      {embedded ? (
        <div className="inbox-actions">{refresh}</div>
      ) : (
        <PageTitle
          eyebrow="A LITTLE FOLLOW-THROUGH"
          title="Keep your thinking current."
          description="Return to due research, check your portfolio boundaries, and revisit triggered alerts."
          action={refresh}
        />
      )}
      {!user ? (
        <Empty
          title="Your reviews are personal."
          description="Sign in to see your research dates, portfolio limits and saved alerts."
          action={
            <Link className="btn primary" href="/account">
              Sign in
            </Link>
          }
        />
      ) : query.error ? (
        <ErrorState message={query.error} retry={query.reload} />
      ) : query.loading ? (
        <Loading />
      ) : (
        data && (
          <>
            <div className="review-centre-banner">
              <CalendarDays size={22} />
              <div>
                <strong>A review is a question worth revisiting.</strong>
                <p>{data.notice}</p>
              </div>
              <span>{data.today} · India</span>
            </div>
            <div className="review-counts">
              <div>
                <NotebookPen size={19} />
                <strong>{data.due_notes.length}</strong>
                <span>Research notes due</span>
              </div>
              <div>
                <ShieldCheck size={19} />
                <strong>{data.portfolio_available ? data.portfolio_breaches.length : '—'}</strong>
                <span>Your portfolio limits to review</span>
              </div>
              <div>
                <Bell size={19} />
                <strong>{data.triggered_alerts.length}</strong>
                <span>Previously triggered alerts</span>
              </div>
            </div>
            <Panel
              title="Research to revisit"
              sub="Your review dates use the India calendar, independently of the market-data cutoff."
              action={
                <Link className="text-link" href="/journal">
                  Open journal <ArrowUpRight size={13} />
                </Link>
              }
            >
              {data.due_notes.length ? (
                <div className="review-task-list">
                  {data.due_notes.map((note) => (
                    <Link key={note.id} href={`/journal?note_id=${encodeURIComponent(note.id)}`}>
                      <span className="review-task-icon">
                        <NotebookPen size={18} />
                      </span>
                      <div>
                        <strong>{note.title}</strong>
                        <small>
                          {note.symbol} · review date {note.review_on}
                        </small>
                      </div>
                      <span className="review-due-label">
                        {note.overdue_days ? `${note.overdue_days} days overdue` : 'Due today'}
                      </span>
                      <ArrowUpRight size={15} />
                    </Link>
                  ))}
                </div>
              ) : (
                <div className="review-quiet">
                  <Check size={18} />
                  <p>
                    No active research notes are due. You can set the next review date in your
                    journal.
                  </p>
                </div>
              )}
            </Panel>
            <Panel
              title="Your portfolio boundaries"
              sub="Checks use only the limits you chose, not a suggested allocation."
              action={
                <Link className="text-link" href="/portfolio-review">
                  Portfolio review <ArrowUpRight size={13} />
                </Link>
              }
            >
              {data.portfolio_error ? (
                <div className="review-quiet">
                  <ShieldCheck size={18} />
                  <p>{data.portfolio_error.message}</p>
                </div>
              ) : data.portfolio_breaches.length ? (
                <div className="review-task-list">
                  {data.portfolio_breaches.map((b, i) => (
                    <Link href="/portfolio-review" key={`${b.name}:${i}`}>
                      <span className="review-task-icon">
                        <ShieldCheck size={18} />
                      </span>
                      <div>
                        <strong>{b.name}</strong>
                        <small>
                          {number(b.observed_pct, 1)}% exposure · your limit{' '}
                          {number(b.limit_pct, 1)}%
                        </small>
                      </div>
                      <span>Review limit</span>
                      <ArrowUpRight size={15} />
                    </Link>
                  ))}
                </div>
              ) : (
                <div className="review-quiet">
                  <ShieldCheck size={18} />
                  <p>
                    No configured limits are exceeded, or no limits are set. This does not establish
                    that a portfolio is low risk.
                  </p>
                </div>
              )}
            </Panel>
            <Panel
              title="Previously triggered alerts"
              sub="Stored trigger history. This view does not reevaluate or clear alerts."
              action={
                <Link className="text-link" href="/reviews/alerts">
                  Manage alerts <ArrowUpRight size={13} />
                </Link>
              }
            >
              {data.triggered_alerts.length ? (
                <div className="review-task-list">
                  {data.triggered_alerts.map((alert) => (
                    <Link
                      key={alert.id}
                      href={`/reviews/alerts#alert-${encodeURIComponent(alert.id)}`}
                    >
                      <span className="review-task-icon">
                        <Bell size={18} />
                      </span>
                      <div>
                        <strong>
                          {alert.symbol} ·{' '}
                          {alert.kind === 'event'
                            ? 'company event'
                            : alert.kind === 'score'
                              ? 'research score'
                              : 'price'}{' '}
                          alert
                        </strong>
                        <small>
                          {alert.headline || 'A saved alert met its condition.'} ·{' '}
                          {alert.data_status === 'simulated'
                            ? 'Sample data'
                            : 'Stored source observations'}
                        </small>
                      </div>
                      <ArrowUpRight size={15} />
                    </Link>
                  ))}
                </div>
              ) : (
                <div className="review-quiet">
                  <Bell size={18} />
                  <p>
                    No saved alerts have triggered. You can create price, score or company-event
                    alerts.
                  </p>
                </div>
              )}
            </Panel>
            <p className="workspace-risk">{data.disclaimer}</p>
          </>
        )
      )}
    </div>
  );
}
