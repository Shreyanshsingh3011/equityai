'use client';
import { useEffect, useRef, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import {
  LayoutDashboard,
  SlidersHorizontal,
  Bookmark,
  BriefcaseBusiness,
  Sparkles,
  FlaskConical,
  LibraryBig,
  BookOpen,
  Database,
  ChevronDown,
  Search,
  Bell,
  Sun,
  Moon,
  ArrowUpRight,
  Command,
  ShieldCheck,
  Menu,
  X,
  ArrowRight,
  Settings,
  CircleHelp,
  GitCompareArrows,
  NotebookPen,
  Activity,
} from 'lucide-react';
import { api } from '@/lib/api';
import { BRAND } from '@/lib/brand';
import type { User, Stock } from '@/lib/types';
import { AlphaContext, Loading, CompanyMark, useQuery } from './shared';
const Overview = dynamic(() => import('./explore').then((m) => m.Overview), { loading: Loading });
const MarketSnapshot = dynamic(() => import('./explore').then((m) => m.MarketSnapshot), {
  loading: Loading,
});
const StockDetail = dynamic(() => import('./explore').then((m) => m.StockDetail), {
  loading: Loading,
});
const OrderBlockBoard = dynamic(() => import('./order-blocks'), { loading: Loading });
const Screener = dynamic(() => import('./explore').then((m) => m.Screener), { loading: Loading });
const Metrics = dynamic(() => import('./explore').then((m) => m.Metrics), { loading: Loading });
const DataSources = dynamic(() => import('./explore').then((m) => m.DataSources), {
  loading: Loading,
});
const Watchlist = dynamic(() => import('./personal').then((m) => m.Watchlist), {
  loading: Loading,
});
const PortfolioPage = dynamic(() => import('./personal').then((m) => m.PortfolioPage), {
  loading: Loading,
});
const ResearchPage = dynamic(() => import('./personal').then((m) => m.ResearchPage), {
  loading: Loading,
});
const BacktestPage = dynamic(() => import('./personal').then((m) => m.BacktestPage), {
  loading: Loading,
});
const AccountPage = dynamic(() => import('./personal').then((m) => m.AccountPage), {
  loading: Loading,
});
const PricingPage = dynamic(() => import('./personal').then((m) => m.PricingPage), {
  loading: Loading,
});
const AlertsPage = dynamic(() => import('./personal').then((m) => m.AlertsPage), {
  loading: Loading,
});
const LegalPage = dynamic(() => import('./personal').then((m) => m.LegalPage), {
  loading: Loading,
});

const SetupPage = dynamic(() => import('./operations').then((m) => m.SetupPage), {
  loading: Loading,
});
const ConnectionsPage = dynamic(() => import('./operations').then((m) => m.ConnectionsPage), {
  loading: Loading,
});
const SecurityPage = dynamic(() => import('./operations').then((m) => m.SecurityPage), {
  loading: Loading,
});
const AccountActionPage = dynamic(() => import('./operations').then((m) => m.AccountActionPage), {
  loading: Loading,
});
const EventsPage = dynamic(() => import('./operations').then((m) => m.EventsPage), {
  loading: Loading,
});
const HistoryPage = dynamic(() => import('./operations').then((m) => m.HistoryPage), {
  loading: Loading,
});
const ReleasePage = dynamic(() => import('./release'), { loading: Loading });
const ComparisonPage = dynamic(() => import('./comparison'), { loading: Loading });
const FilingComparisonPage = dynamic(() => import('./filing-comparison'), { loading: Loading });
const JournalPage = dynamic(() => import('./journal'), { loading: Loading });
const PortfolioReviewPage = dynamic(() => import('./portfolio-review'), { loading: Loading });
const ReviewCentrePage = dynamic(() => import('./review-centre'), { loading: Loading });
const ReviewInbox = dynamic(() => import('./review-inbox'), { loading: Loading });
const ResultsCalendar = dynamic(() => import('./results-calendar'), { loading: Loading });
const DocumentRoom = dynamic(() => import('./research-library'), { loading: Loading });
const ResearchChangesPage = dynamic(
  () => import('./research-library').then((m) => m.ResearchChangesPage),
  { loading: Loading },
);
const PdfReaderPage = dynamic(() => import('./pdf-reader'), { loading: Loading });
const EarningsPage = dynamic(() => import('./earnings-workspace'), { loading: Loading });
const OperatingDashboard = dynamic(() => import('./operating-dashboard'), { loading: Loading });
const CommitmentsPage = dynamic(() => import('./management-commitments'), { loading: Loading });
const ValuationPage = dynamic(() => import('./valuation-lab'), { loading: Loading });
const ResearchBoards = dynamic(() => import('./research-boards'), { loading: Loading });
const PersonalBriefing = dynamic(() => import('./pilot-workspace'), { loading: Loading });
const PilotFeedback = dynamic(() => import('./pilot-workspace').then((m) => m.PilotFeedback), {
  loading: Loading,
});
const PilotOperations = dynamic(() => import('./pilot-workspace').then((m) => m.PilotOperations), {
  loading: Loading,
});

const nav = [
  { label: 'Home', href: '/', icon: LayoutDashboard },
  { label: 'Discover', href: '/screener', icon: SlidersHorizontal },
  { label: 'Research', href: '/research', icon: Sparkles },
  { label: 'Portfolio', href: '/portfolio', icon: BriefcaseBusiness },
];
const tools = [
  { label: 'Earnings workspace', href: '/earnings', icon: BookOpen },
  { label: 'Operating dashboards', href: '/operating-dashboard', icon: Activity },
  { label: 'Management statements', href: '/commitments', icon: NotebookPen },
  { label: 'Valuation lab', href: '/valuation-lab', icon: FlaskConical },
  { label: 'Research grids', href: '/research-grids', icon: GitCompareArrows },
  { label: 'Moat notebook', href: '/moat-notebook', icon: ShieldCheck },
  { label: 'PDF evidence reader', href: '/pdf-reader', icon: BookOpen },
  { label: 'Watchlist', href: '/watchlist', icon: Bookmark },
  { label: 'Document room', href: '/documents', icon: LibraryBig },
  { label: 'Compare saved analyses', href: '/research-changes', icon: GitCompareArrows },
  { label: 'Portfolio review', href: '/portfolio-review', icon: ShieldCheck },
  { label: 'What changed?', href: '/reviews', icon: Bell },
  { label: 'Market snapshot', href: '/market', icon: Activity },
  { label: 'Order blocks', href: '/order-blocks', icon: Activity },
  { label: 'Compare stocks', href: '/compare', icon: GitCompareArrows },
  { label: 'Research journal', href: '/journal', icon: NotebookPen },
  { label: 'Backtesting', href: '/backtest', icon: FlaskConical },
  { label: 'Metric library', href: '/metrics', icon: LibraryBig, badge: '270' },
  { label: 'Data & sources', href: '/data', icon: Database },
  { label: 'Score history', href: '/history', icon: LibraryBig },
  { label: 'Pilot feedback', href: '/feedback', icon: CircleHelp },
  { label: 'Pilot operations', href: '/pilot-operations', icon: ShieldCheck },
];

export default function AlphaApp() {
  const path = usePathname(),
    router = useRouter();
  const health = useQuery<{
    market_mode: string;
    data_status: string;
    cutoff: string;
    setup_required: boolean;
    owner_setup_available: boolean;
  }>('/health');
  const [user, setUser] = useState<User | null>(null),
    [sessionReady, setSessionReady] = useState(false),
    [toast, setToast] = useState(''),
    [searchOpen, setSearchOpen] = useState(false),
    [query, setQuery] = useState(''),
    [searchResponse, setSearchResponse] = useState<{
      key: string;
      items: Stock[];
      error?: string;
    } | null>(null),
    [searchRetry, setSearchRetry] = useState(0),
    [mobile, setMobile] = useState(false),
    [dark, setDark] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null),
    searchTrigger = useRef<HTMLButtonElement>(null),
    sessionLookup = useRef<Promise<User | null> | null>(null),
    sessionPromise = useRef<Promise<User> | null>(null);
  function notify(message: string) {
    setToast(message);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setToast(''), 4500);
  }
  function closeSearch() {
    setSearchOpen(false);
    searchTrigger.current?.focus();
  }
  useEffect(() => {
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(() => {});
  }, []);
  useEffect(() => {
    sessionLookup.current = api<User>('/auth/me')
      .then((account) => {
        setUser(account);
        return account;
      })
      .catch(() => null)
      .finally(() => setSessionReady(true));
    const theme = localStorage.getItem('alpha-theme') === 'dark';
    setDark(theme);
    document.documentElement.dataset.theme = theme ? 'dark' : 'light';
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, []);
  async function ensureSession() {
    if (user) return user;
    // A user can click a page action before the initial cookie lookup finishes.
    // Reuse that lookup instead of redirecting or creating a second demo account.
    if (!sessionReady && sessionLookup.current) {
      const account = await sessionLookup.current;
      if (account) return account;
    }
    const mode =
      health.data?.market_mode || (await api<{ market_mode: string }>('/health')).market_mode;
    if (mode !== 'demo') {
      router.push('/account');
      throw Error('Sign in to your owner account to use internal market data');
    }
    if (!sessionPromise.current) {
      sessionPromise.current = api<User>('/auth/demo', {})
        .then((u) => {
          setUser(u);
          return u;
        })
        .finally(() => {
          sessionPromise.current = null;
        });
    }
    return sessionPromise.current;
  }
  useEffect(() => {
    const fn = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        if (searchOpen) closeSearch();
        else setSearchOpen(true);
      }
      if (e.key === 'Escape') {
        if (searchOpen) closeSearch();
        setMobile(false);
      }
    };
    window.addEventListener('keydown', fn);
    return () => window.removeEventListener('keydown', fn);
  }, [searchOpen]);
  const marketMode = health.data?.market_mode || (health.error ? 'unavailable' : undefined);
  const searchReady = marketMode === 'demo' || (marketMode === 'upstox_internal' && sessionReady);
  const searchTerm = query.trim();
  const searchKey = JSON.stringify([searchTerm, marketMode, user?.id, searchRetry]);
  const searchResult = searchResponse?.key === searchKey ? searchResponse : null;
  useEffect(() => {
    if (!searchOpen || !searchReady) return;
    let active = true;
    const t = setTimeout(
      () =>
        api<{ items: Stock[] }>(`/instruments?q=${encodeURIComponent(searchTerm)}&limit=8`)
          .then((r) => {
            if (!active) return;
            const exact = r.items.find((item) => item.symbol === searchTerm.toUpperCase());
            setSearchResponse({
              key: searchKey,
              items: exact ? [exact, ...r.items.filter((item) => item !== exact)] : r.items,
            });
          })
          .catch((e) => {
            if (active) setSearchResponse({ key: searchKey, items: [], error: e.message });
          }),
      150,
    );
    return () => {
      active = false;
      clearTimeout(t);
    };
  }, [searchTerm, searchOpen, searchKey, searchReady]);
  function toggleTheme() {
    const next = !dark;
    setDark(next);
    document.documentElement.dataset.theme = next ? 'dark' : 'light';
    localStorage.setItem('alpha-theme', next ? 'dark' : 'light');
  }
  let title = [...nav, ...tools].find((n) => n.href === path)?.label || 'Workspace';
  if (path.startsWith('/stocks/')) title = 'Stock research';
  if (path.startsWith('/compare/filings')) title = 'Compare issuer filings';
  if (path.startsWith('/reviews/')) title = 'What changed?';
  const render = () => {
    if (path === '/setup') return <SetupPage />;
    if (path === '/connections') return <ConnectionsPage />;
    if (path === '/events') return <EventsPage />;
    if (path === '/security') return <SecurityPage />;
    if (path === '/history') return <HistoryPage />;
    if (path === '/release') return <ReleasePage />;
    if (['/forgot-password', '/reset-password', '/verify-email'].includes(path))
      return <AccountActionPage kind={path.slice(1)} />;
    if (path === '/') return <Overview onSearch={() => setSearchOpen(true)} />;
    if (path === '/market') return <MarketSnapshot />;
    if (path === '/order-blocks') return <OrderBlockBoard />;
    if (path === '/screener') return <Screener />;
    if (path === '/watchlist') return <Watchlist />;
    if (path === '/portfolio') return <PortfolioPage />;
    if (path === '/research') return <ResearchPage />;
    if (path === '/compare') return <ComparisonPage />;
    if (path === '/compare/filings' || path === '/compare/filings/it')
      return <FilingComparisonPage group="it" />;
    if (path === '/compare/filings/banks') return <FilingComparisonPage group="banks" />;
    if (path === '/journal') return <JournalPage />;
    if (path === '/portfolio-review') return <PortfolioReviewPage />;
    if (['/reviews', '/reviews/briefing', '/reviews/results', '/reviews/alerts'].includes(path))
      return (
        <ReviewInbox path={path}>
          {path === '/reviews/alerts' ? (
            <AlertsPage embedded />
          ) : path === '/reviews/results' ? (
            <ResultsCalendar />
          ) : path === '/reviews/briefing' ? (
            <PersonalBriefing embedded />
          ) : (
            <ReviewCentrePage embedded />
          )}
        </ReviewInbox>
      );
    if (path === '/documents') return <DocumentRoom />;
    if (path === '/pdf-reader') return <PdfReaderPage />;
    if (path === '/earnings') return <EarningsPage />;
    if (path === '/operating-dashboard') return <OperatingDashboard />;
    if (path === '/commitments') return <CommitmentsPage />;
    if (path === '/valuation-lab') return <ValuationPage />;
    if (path === '/research-grids') return <ResearchBoards />;
    if (path === '/moat-notebook') return <ResearchBoards template="moat" />;
    if (path === '/briefing') return <PersonalBriefing />;
    if (path === '/feedback') return <PilotFeedback />;
    if (path === '/pilot-operations') return <PilotOperations />;
    if (path === '/research-changes') return <ResearchChangesPage />;
    if (path === '/backtest') return <BacktestPage />;
    if (path === '/metrics') return <Metrics />;
    if (path === '/data') return <DataSources />;
    if (path === '/account') return <AccountPage />;
    if (path === '/pricing') return <PricingPage />;
    if (path === '/alerts') return <AlertsPage />;
    if (path === '/terms' || path === '/privacy') return <LegalPage kind={path.slice(1)} />;
    const stockPath = /^\/stocks\/([^/]+)(\/order-blocks)?$/.exec(path);
    if (stockPath) {
      try {
        const symbol = decodeURIComponent(stockPath[1]).toUpperCase();
        return <StockDetail key={path} symbol={symbol} showZones={!!stockPath[2]} />;
      } catch {
        // Invalid path encodings fall through to the missing-page state.
      }
    }
    return (
      <div className="empty">
        <h1>Page not found</h1>
        <Link className="btn" href="/">
          Return to overview
        </Link>
      </div>
    );
  };
  const navList = (items: typeof nav) =>
    items.map((item) => (
      <Link
        key={item.href}
        href={item.href}
        onClick={() => setMobile(false)}
        className={`nav-item ${path === item.href ? 'active' : ''}`}
      >
        <item.icon size={18} />
        <span>{item.label}</span>
        {'badge' in item && <small>{String(item.badge)}</small>}
        {path === item.href && <i />}
      </Link>
    ));
  return (
    <AlphaContext.Provider
      value={{
        user,
        ensureSession,
        notify,
        setUser,
        marketMode,
        sessionReady,
      }}
    >
      <div className="app-shell">
        <a className="skip-link" href="#main">
          Skip to content
        </a>
        {mobile && (
          <button
            className="sidebar-overlay"
            aria-label="Close menu"
            onClick={() => setMobile(false)}
          />
        )}
        <aside className={`sidebar ${mobile ? 'open' : ''}`}>
          <Link href="/" className="brand">
            <img src="/icon.svg" width="36" height="36" alt="" />
            <span>
              {BRAND.name}
              <span className="brand-subtitle">{BRAND.subtitle}</span>
            </span>
          </Link>
          <button className="workspace-selector" onClick={() => router.push('/account')}>
            <span className="workspace-avatar">{user?.name[0] || 'E'}</span>
            <span>
              {user?.name || 'Your workspace'}
              <small>Personal research space</small>
            </span>
            <ChevronDown size={13} />
          </button>
          <p className="nav-label">WORKSPACE</p>
          <nav aria-label="Workspace">{navList(nav)}</nav>
          <details
            className="nav-more"
            open={tools.some((item) => item.href === path) || path.startsWith('/reviews/')}
          >
            <summary>
              More tools <ChevronDown size={14} />
            </summary>
            <nav aria-label="Research tools">
              <p className="nav-group">Research workspace</p>
              {navList(
                tools.filter((item) =>
                  [
                    '/earnings',
                    '/operating-dashboard',
                    '/commitments',
                    '/research-grids',
                    '/moat-notebook',
                    '/pdf-reader',
                    '/documents',
                    '/research-changes',
                    '/compare',
                    '/journal',
                    '/feedback',
                  ].includes(item.href),
                ),
              )}
              <p className="nav-group">Portfolio workspace</p>
              {navList(tools.filter((item) => ['/watchlist', '/reviews'].includes(item.href)))}
              <p className="nav-group">Advanced tools</p>
              {navList(
                tools.filter(
                  (item) =>
                    [
                      '/market',
                      '/order-blocks',
                      '/backtest',
                      '/valuation-lab',
                      '/portfolio-review',
                      '/metrics',
                      '/data',
                      '/history',
                      '/pilot-operations',
                    ].includes(item.href) &&
                    (item.href !== '/pilot-operations' || user?.role === 'admin'),
                ),
              )}
            </nav>
          </details>
          <div className="sidebar-bottom">
            <Link className="nav-item" href="/account">
              <Settings size={17} />
              <span>Settings & account</span>
            </Link>
            <Link className="nav-item" href="/data">
              <CircleHelp size={17} />
              <span>Help & data status</span>
              <ArrowUpRight size={14} />
            </Link>
            <div className="sidebar-footer">
              <span className="status-dot" />
              Research only <span>v0.1</span>
            </div>
          </div>
        </aside>
        <div className="main-shell">
          <header className="topbar">
            <div className="breadcrumb">
              <button
                className="icon-btn mobile-menu"
                aria-label="Open navigation"
                onClick={() => setMobile(true)}
              >
                <Menu size={20} />
              </button>
              <strong>{title}</strong>
            </div>
            <div className="topbar-actions">
              <button
                ref={searchTrigger}
                className="search-trigger"
                disabled={!marketMode}
                aria-label="Search stocks and companies"
                onClick={() => setSearchOpen(true)}
              >
                <Search size={15} />
                <span>Search stocks, companies…</span>
                <kbd>
                  <Command size={10} /> K
                </kbd>
              </button>
              <button
                className="icon-btn"
                aria-label={dark ? 'Use light mode' : 'Use dark mode'}
                onClick={toggleTheme}
              >
                {dark ? <Sun size={18} /> : <Moon size={18} />}
              </button>
              <Link
                href="/reviews"
                className="icon-btn notification"
                aria-label="What changed? inbox"
              >
                <Bell size={18} />
              </Link>
              <button
                className="profile-btn"
                aria-label="Account"
                onClick={() => router.push('/account')}
              >
                {user?.name[0] || 'R'}
              </button>
            </div>
          </header>
          <main id="main">
            <div className="demo-ribbon">
              <span>
                <span className="demo-tag">
                  {health.data?.market_mode === 'upstox_internal'
                    ? 'UPSTOX · INTERNAL'
                    : 'DEMO WORKSPACE'}
                </span>
                <span className="ribbon-text">
                  {health.data?.market_mode === 'upstox_internal'
                    ? 'Owner-only research using imported Upstox data. Check source dates and coverage.'
                    : 'Sample data for exploring the platform.'}
                </span>
              </span>
              <Link href="/data">
                Data transparency <ArrowUpRight size={13} />
              </Link>
            </div>
            {render()}
            <footer className="main-footer">
              <span>
                <ShieldCheck size={13} />
                Investments in securities are subject to market risk.
              </span>
              <div>
                <span>
                  {health.data?.market_mode === 'demo' ? 'Demo' : 'Internal research'} · as of{' '}
                  {health.data?.cutoff || 'checking'}
                </span>
                <Link href="/terms">Terms</Link>
                <Link href="/privacy">Privacy</Link>
              </div>
            </footer>
          </main>
        </div>
        <nav className="mobile-quick-nav" aria-label="Quick navigation">
          {nav.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              onClick={() => setMobile(false)}
              aria-label={item.label}
              aria-current={path === item.href ? 'page' : undefined}
              className={path === item.href ? 'active' : ''}
            >
              <item.icon size={20} />
              <span>{item.href === '/screener' ? 'Stocks' : item.label}</span>
            </Link>
          ))}
        </nav>
        {toast && (
          <div role="status" className="toast">
            <ShieldCheck size={17} />
            {toast}
            <button aria-label="Dismiss message" onClick={() => setToast('')}>
              <X size={15} />
            </button>
          </div>
        )}
        {searchOpen && (
          <div className="modal-backdrop" onClick={closeSearch}>
            <div
              className="search-modal"
              role="dialog"
              aria-modal="true"
              aria-label="Search stocks"
              onClick={(e) => e.stopPropagation()}
              onKeyDown={(e) => {
                const links = Array.from(
                  e.currentTarget.querySelectorAll<HTMLAnchorElement>('.search-results a'),
                );
                const selected = links.indexOf(document.activeElement as HTMLAnchorElement);
                if (e.key === 'ArrowDown' && links.length) {
                  e.preventDefault();
                  links[Math.min(selected + 1, links.length - 1)].focus();
                  return;
                }
                if (e.key === 'ArrowUp' && selected >= 0) {
                  e.preventDefault();
                  const target = links[selected - 1] ?? e.currentTarget.querySelector('input');
                  target?.focus();
                  return;
                }
                if (e.key !== 'Tab') return;
                const items =
                  e.currentTarget.querySelectorAll<HTMLElement>('input, button, a[href]');
                const first = items[0],
                  last = items[items.length - 1];
                if (e.shiftKey && document.activeElement === first) {
                  e.preventDefault();
                  last?.focus();
                } else if (!e.shiftKey && document.activeElement === last) {
                  e.preventDefault();
                  first?.focus();
                }
              }}
            >
              <div className="search-modal-input">
                <Search size={21} />
                <input
                  autoFocus
                  aria-label="Search by company, symbol or ISIN"
                  placeholder="Search by company, symbol or ISIN"
                  maxLength={100}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    const first = searchResult?.items[0];
                    if (e.key === 'Enter' && !e.nativeEvent.isComposing && first) {
                      closeSearch();
                      router.push(`/stocks/${encodeURIComponent(first.symbol)}`);
                    }
                  }}
                />
                <button className="icon-btn" aria-label="Close search" onClick={closeSearch}>
                  <X size={18} />
                </button>
              </div>
              <div className="search-results">
                <p className="eyebrow">{searchTerm ? 'SEARCH RESULTS' : 'BROWSE COMPANIES'}</p>
                {marketMode === 'unavailable' || searchResult?.error ? (
                  <div className="search-message">
                    <p role="alert">
                      {searchResult?.error || 'Market data is temporarily unavailable.'}
                    </p>
                    {marketMode !== 'unavailable' && (
                      <button className="btn" onClick={() => setSearchRetry((value) => value + 1)}>
                        Try again
                      </button>
                    )}
                  </div>
                ) : !searchResult ? (
                  <p role="status" className="search-message">
                    Searching companies…
                  </p>
                ) : searchResult.items.length ? (
                  searchResult.items.map((s, i) => (
                    <Link
                      key={s.symbol}
                      href={`/stocks/${encodeURIComponent(s.symbol)}`}
                      onClick={closeSearch}
                    >
                      <CompanyMark symbol={s.symbol} index={i} />
                      <span>
                        <strong>{s.symbol}</strong>
                        <small>
                          {s.name} · {s.exchange}
                        </small>
                      </span>
                      <ArrowRight size={16} />
                    </Link>
                  ))
                ) : (
                  <p role="status" className="search-message">
                    No matches. Try a company name or stock symbol.
                  </p>
                )}
              </div>
              <div className="search-hint">↑ ↓ Browse results · Enter to open · Esc to close</div>
            </div>
          </div>
        )}
      </div>
    </AlphaContext.Provider>
  );
}
