'use client';
import { createContext, useContext, useEffect, useState } from 'react';
import { api, number } from '@/lib/api';
import type { User, Stock } from '@/lib/types';
import Link from 'next/link';
import { ArrowUpRight, ArrowDownRight, ArrowRight, RefreshCw, Search, Plus } from 'lucide-react';
import { Sparkline } from './charts';

export const AlphaContext = createContext<{
  user: User | null;
  ensureSession: () => Promise<User>;
  notify: (s: string) => void;
  setUser: (u: User | null) => void;
  marketMode?: string;
  sessionReady: boolean;
}>({
  user: null,
  ensureSession: async () => {
    throw Error('Session unavailable');
  },
  notify: () => {},
  setUser: () => {},
  sessionReady: false,
});
export const useAlpha = () => useContext(AlphaContext);

export function useLinkedWorkspaceRow(data: unknown, prefix: string) {
  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (data && id.startsWith(prefix)) document.getElementById(id)?.scrollIntoView();
  }, [data, prefix]);
}

export function useQuery<T>(path: string | null) {
  const { user, marketMode, sessionReady } = useAlpha();
  const marketQuery =
    !!path &&
    (path.startsWith('/instruments') ||
      path.startsWith('/market/') ||
      path === '/stock-chat/parameters' ||
      path === '/registry');
  // Public fixture observations remain stable when a guest starts a demo.
  // Internal observations wait for the session and remain account scoped.
  const ready = !marketQuery || (!!marketMode && (marketMode === 'demo' || sessionReady));
  const scope =
    path === '/issuer-filings' ||
    path === '/issuer-filings/calendar' ||
    path?.startsWith('/issuer-filings/compare/') ||
    path?.startsWith('/issuer-filings/quarterly/') ||
    (marketQuery && marketMode === 'demo')
      ? 'public'
      : user?.id || 'guest';
  const key = `${scope}:${path || ''}`;
  const [state, setState] = useState<{
    key: string;
    data: T | null;
    error: string;
    loading: boolean;
  }>({ key, data: null, error: '', loading: !!path });
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    if (!path) {
      setState({ key, data: null, error: '', loading: false });
      return;
    }
    if (!ready) {
      setState({ key, data: null, error: '', loading: true });
      return;
    }
    setState({ key, data: null, error: '', loading: true });
    api<T>(path)
      .then((v) => {
        if (active) setState({ key, data: v, error: '', loading: false });
      })
      .catch((e) => {
        if (active) setState({ key, data: null, error: e.message, loading: false });
      });
    return () => {
      active = false;
    };
  }, [path, key, ready, revision]);
  const current = state.key === key;
  return {
    data: current ? state.data : null,
    error: current ? state.error : '',
    loading: !!path && (!ready || !current || state.loading),
    reload: () => setRevision((v) => v + 1),
    setData: (data: T | null) => setState({ key, data, error: '', loading: false }),
  };
}
export function Loading() {
  return (
    <div role="status" className="loading">
      <span className="loading-dot" />
      Preparing your research workspace…
    </div>
  );
}
export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div role="alert" className="empty error">
      <strong>We couldn’t load this view</strong>
      <p>{message}</p>
      {retry && (
        <button className="btn" onClick={retry}>
          <RefreshCw size={15} />
          Try again
        </button>
      )}
    </div>
  );
}
export function Empty({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="empty">
      <div className="empty-icon">
        <Search size={24} />
      </div>
      <h3>{title}</h3>
      <p>{description}</p>
      {action}
    </div>
  );
}
export function PageTitle({
  eyebrow,
  title,
  description,
  action,
}: {
  eyebrow?: string;
  title: string;
  description: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="page-heading">
      <div>
        {eyebrow && <span className="eyebrow">{eyebrow}</span>}
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {action && <div className="heading-actions">{action}</div>}
    </div>
  );
}
export function Panel({
  title,
  sub,
  action,
  children,
  className = '',
}: {
  title?: string;
  sub?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={`panel ${className}`}>
      {title && (
        <div className="panel-head">
          <div>
            <h2>{title}</h2>
            {sub && <p>{sub}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}
export function Stat({
  label,
  value,
  sub,
  positive,
  icon,
}: {
  label: string;
  value: string;
  sub?: string;
  positive?: boolean;
  icon?: React.ReactNode;
}) {
  return (
    <div className="stat">
      <div className="stat-label">
        {label}
        {icon}
      </div>
      <div className="stat-value">{value}</div>
      {sub && (
        <div
          className={
            positive === undefined
              ? 'stat-sub'
              : positive
                ? 'stat-sub positive'
                : 'stat-sub negative'
          }
        >
          {positive !== undefined &&
            (positive ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />)}
          {sub}
        </div>
      )}
    </div>
  );
}
export function Change({ value }: { value: number | null | undefined }) {
  if (value == null || !Number.isFinite(value)) return <span className="muted">—</span>;
  return (
    <span className={`change ${value >= 0 ? 'positive' : 'negative'}`}>
      {value >= 0 ? <ArrowUpRight size={13} /> : <ArrowDownRight size={13} />}{' '}
      {number(Math.abs(value))}%
    </span>
  );
}
export function CompanyMark({ symbol, index = 0 }: { symbol: string; index?: number }) {
  return (
    <span className={`company-mark mark-${index % 6}`}>
      {symbol.replaceAll('&', '').slice(0, 2)}
    </span>
  );
}
export function StockTable({
  stocks,
  watch = false,
  onRemove,
}: {
  stocks: Stock[];
  watch?: boolean;
  onRemove?: (id: string) => void;
}) {
  const { ensureSession, notify } = useAlpha();
  async function add(symbol: string) {
    try {
      await ensureSession();
      await api('/watchlists', { symbol });
      notify(`${symbol} added to your watchlist`);
    } catch (e) {
      notify((e as Error).message);
    }
  }
  if (!stocks.length)
    return (
      <Empty
        title="No stocks to show"
        description="Try a different search or adjust your research filters."
      />
    );
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Company</th>
            <th>Price</th>
            <th>1D change</th>
            <th className="hide-small">30-session trend</th>
            <th>
              Research score{' '}
              <span
                className="info-mark"
                title="Research score from sector-relative factors. Synthetic data."
              >
                i
              </span>
            </th>
            <th className="hide-small">Coverage</th>
            <th aria-label="Actions" />
          </tr>
        </thead>
        <tbody>
          {stocks.map((s, i) => (
            <tr key={s.symbol}>
              <td>
                <Link className="company-cell" href={`/stocks/${encodeURIComponent(s.symbol)}`}>
                  <CompanyMark symbol={s.symbol} index={i} />
                  <span>
                    <strong>{s.symbol}</strong>
                    <small>{s.name}</small>
                  </span>
                </Link>
              </td>
              <td className="tabular">₹{number(s.price)}</td>
              <td>
                <Change value={s.change} />
              </td>
              <td className="hide-small">
                <Sparkline
                  values={s.sparkline}
                  color={s.sparkline.at(-1)! >= s.sparkline[0] ? 'var(--teal)' : 'var(--red)'}
                />
              </td>
              <td>
                <span className={`score-pill ${(s.score || 0) >= 60 ? 'good' : ''}`}>
                  <span />
                  {s.score === null ? '—' : Math.round(s.score)}
                  <small>/100</small>
                </span>
              </td>
              <td className="hide-small">
                <span className="coverage-bar">
                  <span style={{ width: `${s.coverage * 100}%` }} />
                </span>
                <small>{Math.round(s.coverage * 100)}%</small>
              </td>
              <td>
                <button
                  className="icon-btn"
                  aria-label={watch ? `Remove ${s.symbol}` : `Watch ${s.symbol}`}
                  onClick={() => (watch && s.id && onRemove ? onRemove(s.id) : add(s.symbol))}
                >
                  {watch ? <span>×</span> : <Plus size={16} />}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
export function SessionPrompt() {
  const { ensureSession, notify } = useAlpha();
  return (
    <Empty
      title="Make room for your research"
      description="Start a private demo session to save watchlists, portfolios and research. No signup required."
      action={
        <button
          className="btn primary"
          onClick={() => ensureSession().catch((e) => notify(e.message))}
        >
          Start demo session <ArrowRight size={16} />
        </button>
      }
    />
  );
}
