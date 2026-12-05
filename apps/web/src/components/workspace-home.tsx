'use client';
import Link from 'next/link';
import {
  ArrowUpRight,
  ArrowRight,
  Bookmark,
  NotebookPen,
  Bell,
  GitCompareArrows,
  Sparkles,
  Search,
} from 'lucide-react';
import { useAlpha, useQuery, ErrorState } from './shared';
import type { Workspace } from '@/lib/workspace-types';
import type { Briefing } from './pilot-workspace';
import { filingDate, type IssuerFiling } from '@/lib/issuer-filings';

function HomeChanges() {
  const briefing = useQuery<Briefing>('/briefing');
  const groups = new Map<string, { key: string; label: string; detail: string; href: string }[]>();
  const data = briefing.data;
  if (data) {
    function add(
      symbol: string,
      item: { key: string; label: string; detail: string; href: string },
    ) {
      const items = groups.get(symbol) ?? [];
      if (items.length < 2) {
        items.push(item);
        groups.set(symbol, items);
      }
    }
    for (const thesis of data.filing_theses ?? []) {
      if (thesis.status !== 'review' || !thesis.current) continue;
      add(thesis.symbol, {
        key: `filing-follow:${thesis.id}`,
        label: 'Filing thesis to review',
        detail: `New filing for ${filingDate(thesis.current.periodEnd)} met your rule`,
        href: `/reviews/briefing#filing-follow-${encodeURIComponent(thesis.id)}`,
      });
    }
    for (const r of data.research_changes) {
      add(r.symbol, {
        key: `change:${r.after_id}`,
        label: 'Saved analysis changed',
        detail: `${r.changed_observations} evidence changes · ${r.parameter_changes} parameter groups changed`,
        href: `/research-changes?${new URLSearchParams({
          symbol: r.symbol,
          before_id: r.before_id,
          after_id: r.after_id,
        })}`,
      });
    }
    for (const r of data.thesis_checks) {
      if (r.status !== 'review_condition_breached') continue;
      add(r.symbol, {
        key: `condition:${r.id}`,
        label: r.label,
        detail: `${r.metric_name} · condition met as of ${r.as_of}`,
        href: `/reviews/briefing#condition-${encodeURIComponent(r.id)}`,
      });
    }
    for (const n of data.due_notes) {
      add(n.symbol, {
        key: `note:${n.id}`,
        label: n.title,
        detail: `Journal review due ${n.review_on}`,
        href: `/journal?note_id=${encodeURIComponent(n.id)}`,
      });
    }
    for (const a of data.triggered_alerts) {
      add(a.symbol, {
        key: `alert:${a.id}`,
        label: `${a.kind} alert`,
        detail: a.triggered_at
          ? `Triggered on ${a.triggered_at.slice(0, 10)}`
          : 'Previously triggered',
        href: `/reviews/alerts#alert-${encodeURIComponent(a.id)}`,
      });
    }
  }

  return (
    <section className="home-changes" aria-labelledby="home-changes-title">
      <div className="home-changes-heading">
        <div>
          <h2 id="home-changes-title">What changed?</h2>
          <p className="small muted">Updates from your saved research and alerts.</p>
        </div>
        <Link className="text-link" href="/reviews">
          Open inbox <ArrowRight size={14} />
        </Link>
      </div>
      {briefing.loading && <p role="status">Checking your saved research…</p>}
      {briefing.error && <ErrorState message={briefing.error} retry={briefing.reload} />}
      {data && !groups.size && (
        <p className="small muted">
          Save an analysis, set an alert, or add a journal review date to see updates here.
        </p>
      )}
      {!!groups.size && (
        <div className="home-changes-groups">
          {Array.from(groups)
            .slice(0, 4)
            .map(([symbol, items]) => (
              <div className="home-changes-company" key={symbol}>
                <Link
                  className="home-changes-symbol"
                  href={`/stocks/${encodeURIComponent(symbol)}`}
                >
                  {symbol}
                </Link>
                {items.map((item) => (
                  <Link className="home-changes-item" key={item.key} href={item.href}>
                    <span>
                      <strong>{item.label}</strong>
                      <small>{item.detail}</small>
                    </span>
                    <ArrowUpRight size={15} />
                  </Link>
                ))}
              </div>
            ))}
        </div>
      )}
    </section>
  );
}

export default function WorkspaceBrief({ onSearch }: { onSearch: () => void }) {
  const { user, marketMode } = useAlpha();
  const workspace = useQuery<Workspace>(user ? '/workspace' : null);
  const filings = useQuery<{ items: IssuerFiling[] }>('/issuer-filings');
  const data = workspace.data;
  return (
    <section className="investor-brief" aria-label="Your research workspace">
      <div className="investor-welcome">
        <div className="investor-welcome-copy">
          <h2>{user ? `Welcome back, ${user.name.split(' ')[0]}.` : 'Start with a company.'}</h2>
          <p>
            {user
              ? 'Resume a saved analysis or look up another company.'
              : 'Read a stock brief, ask a question, and open the figures behind the answer.'}
          </p>
          {data?.conversations[0] ? (
            <Link
              className="btn investor-primary"
              href={`/research?symbol=${encodeURIComponent(data.conversations[0].symbol)}&conversation=${encodeURIComponent(data.conversations[0].conversation_id)}`}
            >
              <Sparkles size={16} />
              Continue your research
              <ArrowUpRight size={16} />
            </Link>
          ) : (
            <button className="btn investor-primary" onClick={onSearch} disabled={!marketMode}>
              <Search size={16} />
              Find a company
            </button>
          )}
        </div>
        {marketMode === 'demo' && !data?.conversations.length && (
          <div className="investor-examples">
            <span>Try a sample stock</span>
            <div>
              {['TCS', 'HDFCBANK', 'RELIANCE'].map((symbol) => (
                <Link href={`/stocks/${symbol}`} key={symbol}>
                  {symbol}
                  <ArrowUpRight size={13} />
                </Link>
              ))}
            </div>
          </div>
        )}
      </div>
      {workspace.error && <ErrorState message={workspace.error} retry={workspace.reload} />}
      {user && <HomeChanges key={user.id} />}
      <section className="home-changes" aria-labelledby="home-filings-title">
        <div className="home-changes-heading">
          <div>
            <h2 id="home-filings-title">Issuer filings</h2>
            <p className="small muted">Audited annual results and original issuer PDFs</p>
          </div>
          <Link className="text-link" href="/compare/filings">
            Compare filings <ArrowRight size={14} />
          </Link>
        </div>
        {filings.loading && (
          <p className="small muted" role="status">
            Loading issuer filings…
          </p>
        )}
        {filings.error && <ErrorState message={filings.error} retry={filings.reload} />}
        <div className="home-filings-list">
          {filings.data?.items.map(({ symbol, company }) => (
            <Link key={symbol} href={`/stocks/${symbol}#issuer-filings`}>
              <strong>{company}</strong>
              <ArrowUpRight size={14} aria-hidden="true" />
            </Link>
          ))}
        </div>
      </section>
      <div className="workspace-shortcuts">
        {[
          {
            label: 'Watchlist',
            href: '/watchlist',
            count: data?.counts.watchlist,
            icon: Bookmark,
            copy: 'Companies on your radar',
          },
          {
            label: 'Compare stocks',
            href: '/compare',
            icon: GitCompareArrows,
            copy: 'Two to four, side by side',
          },
          {
            label: 'Research journal',
            href: '/journal',
            count: data?.counts.notes,
            icon: NotebookPen,
            copy: 'Your thesis, evidence and risks',
          },
          {
            label: 'Review inbox',
            href: '/reviews',
            count: data?.counts.alerts,
            icon: Bell,
            copy: 'Changes worth checking',
          },
        ].map((item) => (
          <Link href={item.href} key={item.href}>
            <item.icon size={19} />
            <div>
              <strong>
                {item.label}
                {item.count !== undefined && <span>{item.count}</span>}
              </strong>
              <small>{item.copy}</small>
            </div>
            <ArrowUpRight size={15} />
          </Link>
        ))}
      </div>
      {!!data?.conversations.length && (
        <div className="workspace-resume">
          <span className="eyebrow">RECENT RESEARCH</span>
          {data.conversations.slice(0, 3).map((c) => (
            <Link
              key={c.conversation_id}
              href={`/research?symbol=${encodeURIComponent(c.symbol)}&conversation=${encodeURIComponent(c.conversation_id)}`}
            >
              <strong>{c.symbol}</strong>
              <span>{c.last_question}</span>
              <ArrowRight size={14} />
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}
