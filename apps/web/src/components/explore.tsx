'use client';
import { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import type { QuarterlyEvidence } from './quarterly-evidence';
const StockChat = dynamic(() => import('./stock-chat'));
const StockBrief = dynamic(() => import('./stock-brief'));
const EarningsWorkspace = dynamic(() => import('./earnings-workspace'));
const QuarterlyEvidencePanel = dynamic(() => import('./quarterly-evidence'));
import {
  ArrowUpRight,
  ArrowRight,
  ChevronRight,
  ChevronDown,
  Download,
  Plus,
  Search,
  SlidersHorizontal,
  Bookmark,
  Check,
  Database,
  ShieldCheck,
  Sparkles,
  TrendingUp,
  Layers3,
  Activity,
  Info,
  ExternalLink,
  Filter,
  X,
} from 'lucide-react';
import { api, number, money, percent, downloadCSV } from '@/lib/api';
import { BRAND } from '@/lib/brand';
import type {
  Stock,
  Bar,
  Metric,
  MetricSpec,
  Score,
  Rule,
  Screen,
  Source,
  Quality,
} from '@/lib/types';
import {
  useAlpha,
  useQuery,
  Loading,
  ErrorState,
  PageTitle,
  Panel,
  Stat,
  Change,
  StockTable,
  CompanyMark,
  Empty,
} from './shared';
import { LineChart, Sparkline, ScoreRing } from './charts';
import { OrderBlockDetails, orderBlockLevels, type OrderBlocks } from './order-blocks';
import WorkspaceBrief from './workspace-home';

type Market = {
  index: { value: number; change: number; values: number[] };
  dates: string[];
  sectors: { name: string; symbols: string[]; value: number; change: number; values: number[] }[];
  breadth: { advancing: number; declining: number; total: number };
  benchmark_name: string;
  as_of: string;
  data_status: string;
};

export function Overview({ onSearch }: { onSearch: () => void }) {
  const { user, ensureSession, notify, marketMode, sessionReady } = useAlpha();
  return (
    <>
      <PageTitle
        title="A clearer view of the market."
        description="Find a company, check the evidence, and keep track of your research."
        action={
          <Link href="/screener" className="btn">
            <SlidersHorizontal size={15} />
            Open screener
          </Link>
        }
      />
      <WorkspaceBrief onSearch={onSearch} />
      {!user && sessionReady && marketMode === 'demo' && (
        <button
          className="demo-start"
          onClick={() =>
            ensureSession()
              .then(() => notify('Your isolated demo workspace is ready'))
              .catch((e) => notify(e.message))
          }
        >
          <ShieldCheck size={18} />
          <span>
            <strong>Start a private demo session</strong>
            <small>Save research, create alerts and keep notes</small>
          </span>
          <ArrowRight size={15} />
        </button>
      )}
    </>
  );
}

export function MarketSnapshot() {
  const stocks = useQuery<{ items: Stock[] }>('/instruments');
  const market = useQuery<Market>('/market/overview');
  return (
    <>
      <PageTitle
        title="Market snapshot"
        description="Explore the active dataset’s sector baskets, price movers and research scores."
      />
      {stocks.error || market.error ? (
        <ErrorState
          message={stocks.error || market.error}
          retry={() => {
            stocks.reload();
            market.reload();
          }}
        />
      ) : stocks.data && market.data ? (
        <MarketOverview all={stocks.data.items} market={market.data} />
      ) : (
        <Loading />
      )}
    </>
  );
}

function MarketOverview({ all, market: m }: { all: Stock[]; market: Market }) {
  const { user } = useAlpha();
  const [range, setRange] = useState('1Y'),
    [tab, setTab] = useState('Top scores');
  const watch = useQuery<{ items: Stock[] }>(user ? '/watchlists' : null);
  const ranked = [...all].sort((a, b) =>
      tab === 'Top scores'
        ? (b.score || 0) - (a.score || 0)
        : tab === 'Price movers'
          ? b.change - a.change
          : b.coverage - a.coverage,
    ),
    count = range === '1M' ? 22 : range === '3M' ? 64 : range === '6M' ? 127 : 253;
  const avgCoverage = all.length ? all.reduce((a, s) => a + s.coverage, 0) / all.length : 0;
  const windowStart = m.index.values.at(-count) ?? m.index.values[0];
  const windowEnd = m.index.values.at(-1);
  const windowChange =
    windowStart > 0 && windowEnd != null ? (windowEnd / windowStart - 1) * 100 : null;
  return (
    <>
      <div className="market-strip">
        {m.sectors.slice(0, 4).map((s) => (
          <div className="market-card" key={s.name}>
            <div>
              <span>
                {s.name}
                <small>{m.data_status === 'simulated' ? 'SAMPLE BASKET' : 'INTERNAL BASKET'}</small>
              </span>
              <ArrowUpRight size={14} />
            </div>
            <section>
              <strong>{number(s.value)}</strong>
              <Change value={s.change} />
            </section>
            <Sparkline
              values={s.values.slice(-32)}
              color={s.change >= 0 ? 'var(--teal)' : 'var(--red)'}
            />
          </div>
        ))}
      </div>
      <div className="dashboard-grid">
        <div className="dashboard-main">
          <Panel
            className="performance-panel"
            title="The research universe"
            sub={m.benchmark_name}
            action={
              <div className="segment">
                {['1M', '3M', '6M', '1Y'].map((r) => (
                  <button
                    key={r}
                    onClick={() => setRange(r)}
                    className={range === r ? 'selected' : ''}
                  >
                    {r}
                  </button>
                ))}
              </div>
            }
          >
            <div className="chart-headline">
              <strong>{number(m.index.value)}</strong>
              <Change value={windowChange} />
              <small>over the selected {range.toLowerCase()} window</small>
              <div className="chart-legend">
                <i />
                Research universe
                <span className="legend-neutral" />
                Base 100
              </div>
            </div>
            <LineChart
              values={m.index.values.slice(-count)}
              labels={m.dates.slice(-count)}
              comparison={Array(Math.min(count, m.dates.length)).fill(100)}
              height={225}
            />
            <div className="chart-footer">
              <span>
                <Info size={13} />
                Illustrative performance. Not an investable benchmark.
              </span>
              <Link href="/backtest">
                Explore backtesting <ArrowRight size={13} />
              </Link>
            </div>
          </Panel>
          <div className="stats-row">
            <Stat
              label="Research universe"
              value={`${all.length} stocks`}
              sub={`${new Set(all.map((stock) => stock.sector)).size} sectors · NSE identifiers`}
              icon={<Layers3 size={16} />}
            />
            <Stat
              label="Defined parameters"
              value="270"
              sub="210 formulas · 60 source-dependent"
              icon={<Activity size={16} />}
            />
            <Stat
              label="Average data coverage"
              value={`${number(avgCoverage * 100, 1)}%`}
              sub="Unavailable inputs remain visible"
              icon={<Database size={16} />}
            />
          </div>
          <Panel
            title="Put your next idea under the lens"
            sub="Explore companies through a transparent, sector-aware research model."
            action={
              <Link className="text-link" href="/screener">
                View screener <ArrowUpRight size={14} />
              </Link>
            }
          >
            <div className="table-toolbar">
              <div className="tabs compact">
                {['Top scores', 'Price movers', 'Best coverage'].map((t) => (
                  <button className={tab === t ? 'active' : ''} key={t} onClick={() => setTab(t)}>
                    {t}
                  </button>
                ))}
              </div>
              <span className="muted small">Long-term model · v1.0</span>
            </div>
            <StockTable stocks={ranked.slice(0, 5)} />
          </Panel>
        </div>
        <div className="dashboard-side">
          <Panel
            title="Your watchlist"
            action={
              <Link className="icon-btn" aria-label="Open watchlist" href="/watchlist">
                <ArrowUpRight size={17} />
              </Link>
            }
          >
            <div className="watch-mini">
              {(watch.data?.items || all.slice(0, 4)).slice(0, 4).map((s, i) => (
                <Link href={`/stocks/${encodeURIComponent(s.symbol)}`} key={s.symbol}>
                  <CompanyMark symbol={s.symbol} index={i} />
                  <span>
                    <strong>{s.symbol}</strong>
                    <small>₹{number(s.price)}</small>
                  </span>
                  <Change value={s.change} />
                </Link>
              ))}
            </div>
            <Link href="/watchlist" className="watch-add">
              <Plus size={14} />
              {user ? 'Manage your watchlist' : 'Create a private watchlist'}
            </Link>
          </Panel>
          <section className="insight-card">
            <div className="insight-label">
              <Sparkles size={15} />
              THE RESEARCH NOTE<span>01</span>
            </div>
            <h2>
              A score is the start.
              <br />
              The evidence is the edge.
            </h2>
            <p>See which factors matter, where the data stops, and what’s behind every number.</p>
            <Link href="/research">
              Ask the research analyst <ArrowUpRight size={16} />
            </Link>
            <div className="insight-art" aria-hidden="true">
              <span />
              <span />
              <span />
              <span />
              <span />
              <span />
            </div>
          </section>
          <Panel
            title="Sector pulse"
            sub="Daily change · available company baskets"
            action={<Activity size={16} className="muted" />}
          >
            <div className="sector-grid">
              {m.sectors.map((s) => (
                <Link
                  key={s.name}
                  href={`/screener?sector=${encodeURIComponent(s.name)}`}
                  className={s.change >= 0 ? 'sector-up' : 'sector-down'}
                >
                  <strong>{s.name}</strong>
                  <span>{percent(s.change)}</span>
                </Link>
              ))}
            </div>
            <div className="breadth">
              <span>
                <i className="status-dot" />
                {m.breadth.advancing} advancing
              </span>
              <span>
                <i className="status-dot red" />
                {m.breadth.declining} declining
              </span>
            </div>
          </Panel>
        </div>
      </div>
    </>
  );
}

type ChartPatterns = {
  status: 'ready' | 'insufficient_history' | 'adjusted_history_required';
  source_mode: string;
  tags: {
    kind: string;
    label: string;
    status: 'forming' | 'confirmed' | 'failed';
    as_of: string;
    direction: -1 | 0 | 1;
    level: number;
    opposite_level: number;
  }[];
};

function DailyChartTags({ patterns }: { patterns: ChartPatterns }) {
  if (patterns.status === 'adjusted_history_required') {
    return <p className="muted">Daily chart tags need verified corporate-action-adjusted prices.</p>;
  }
  if (patterns.status === 'insufficient_history') {
    return <p className="muted">Daily chart tags need 65 price sessions.</p>;
  }
  const source = patterns.source_mode === 'demo' ? ' · Demo prices' : '';
  return (
    <section aria-label="Daily chart tags">
      <h3>Daily chart tags{source}</h3>
      {patterns.tags.length === 0 ? (
        <p className="muted">No tracked pattern detected at the latest close.</p>
      ) : (
        <ul>
          {patterns.tags.map((tag) => (
            <li key={tag.kind}>
              <strong>{tag.label}</strong>
              {' · '}{tag.status === 'failed' ? 'Reversed' : tag.status === 'confirmed' ? 'Confirmed' : 'Forming'}
              {tag.direction === 1 ? ' · Bullish' : tag.direction === -1 ? ' · Bearish' : ''}
              <div className="muted">
                {tag.as_of} · Reference level {money(tag.level)} · Opposite boundary {money(tag.opposite_level)}
              </div>
            </li>
          ))}
        </ul>
      )}
      <small className="muted">Signals are subject to market risk.</small>
    </section>
  );
}

function IssuerResearchFallback({ symbol, quoteError }: { symbol: string; quoteError: string }) {
  const [question, setQuestion] = useState('');
  const quarterly = useQuery<{ quarters: QuarterlyEvidence[] }>(
    '/issuer-filings/quarterly/' + encodeURIComponent(symbol),
  );
  if (quarterly.loading) return <Loading />;
  if (!quarterly.data?.quarters.length) return <ErrorState message={quoteError} />;
  return (
    <div className="pilot-stock-brief">
      <Link href="/screener" className="back-link">
        ← All companies
      </Link>
      <PageTitle
        title={symbol + ' issuer research'}
        description="Market observations are unavailable in this workspace. Reviewed quarterly evidence is available below."
      />
      <QuarterlyEvidencePanel quarters={quarterly.data.quarters} openChat={setQuestion} />
      {question ? <StockChat symbol={symbol} draft={question} /> : null}
    </div>
  );
}

export function StockDetail({ symbol, showZones = false }: { symbol: string; showZones?: boolean }) {
  const stock = useQuery<Stock>(`/instruments/${encodeURIComponent(symbol)}`),
    [tab, setTab] = useState(showZones ? 'Overview' : 'Brief'),
    [orderBlocksVisible, setOrderBlocksVisible] = useState(showZones),
    [chatOpened, setChatOpened] = useState(false),
    [chatDraft, setChatDraft] = useState(''),
    [range, setRange] = useState(252),
    [model, setModel] = useState('long_term');
  const bars = useQuery<{ items: Bar[]; chart_patterns?: ChartPatterns; order_blocks?: OrderBlocks }>(
      tab === 'Overview'
        ? `/instruments/${encodeURIComponent(symbol)}/ohlcv?sessions=${range}`
        : null,
    ),
    metrics = useQuery<{ items: Metric[]; coverage: number }>(
      tab === 'All metrics' ? `/instruments/${encodeURIComponent(symbol)}/metrics` : null,
    ),
    scores = useQuery<Score>(
      tab === 'Overview'
        ? `/instruments/${encodeURIComponent(symbol)}/scores?model=${model}`
        : null,
    ),
    sources = useQuery<{ items: Source[] }>(
      tab === 'Sources' ? `/instruments/${encodeURIComponent(symbol)}/provenance` : null,
    ),
    financials = useQuery<{ items: Record<string, number | string>[] }>(
      tab === 'Financials' ? `/instruments/${encodeURIComponent(symbol)}/fundamentals` : null,
    ),
    all = useQuery<{ items: Stock[] }>(tab === 'Peers' ? `/instruments` : null);
  const zoneSnapshot = bars.data?.order_blocks;
  const { ensureSession, notify } = useAlpha();
  if (stock.error) {
    return <IssuerResearchFallback key={symbol} symbol={symbol} quoteError={stock.error} />;
  }
  if (!stock.data) return <Loading />;
  const s = stock.data,
    sc = scores.data;
  return (
    <>
      <Link href="/screener" className="back-link">
        ← All companies
      </Link>
      <div className="stock-heading">
        <CompanyMark symbol={symbol} />
        <div>
          <div className="eyebrow">
            {s.exchange} · {s.sector} ·{' '}
            {s.data_status === 'simulated' ? 'SYNTHETIC' : 'INTERNAL SOURCE DATA'}
          </div>
          <h1>{s.name}</h1>
          <span className="muted">
            {s.symbol} <span className="dot-sep">·</span> {s.isin}
          </span>
        </div>
        <div className="stock-price">
          <strong>{money(s.price)}</strong>
          <Change value={s.change} />
          <small>
            {s.price_as_of ? `Available close · ${s.price_as_of}` : 'Latest available session'}
          </small>
        </div>
        <button
          className="btn"
          onClick={async () => {
            try {
              await ensureSession();
              await api('/watchlists', { symbol });
              notify(`${symbol} added to watchlist`);
            } catch (e) {
              notify((e as Error).message);
            }
          }}
        >
          <Bookmark size={15} />
          Watch
        </button>
        <button
          className="btn primary"
          onClick={() => {
            setChatOpened(true);
            setTab('Analysis chat');
          }}
        >
          <Sparkles size={15} />
          Ask about this stock
        </button>
      </div>
      <div className="tabs page-tabs">
        {['Brief', 'Results', 'Analysis chat', 'Financials', 'Sources'].map((t) => (
          <button
            key={t}
            onClick={() => {
              setTab(t);
              if (t === 'Brief') setChatDraft('');
              if (t === 'Analysis chat') setChatOpened(true);
            }}
            className={tab === t ? 'active' : ''}
          >
            {t}
            {t === 'All metrics' && <small>270</small>}
          </button>
        ))}
        <details className="pilot-advanced-tabs">
          <summary>Advanced details</summary>
          <div>
            {['Overview', 'All metrics', 'Peers'].map((t) => (
              <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
                {t}
              </button>
            ))}
          </div>
        </details>
      </div>
      {tab === 'Brief' && (
        <StockBrief
          key={symbol}
          symbol={symbol}
          openChat={(question) => {
            setChatDraft(question);
            setChatOpened(true);
            setTab('Analysis chat');
          }}
        />
      )}
      {tab === 'Results' && <EarningsWorkspace key={symbol} symbol={symbol} />}
      {chatOpened && (
        <div hidden={tab !== 'Analysis chat'}>
          <StockChat key={symbol} symbol={symbol} draft={chatDraft} />
        </div>
      )}
      {tab === 'Overview' && (
        <>
          <div className="stats-row four">
            <Stat
              label="Market capitalization"
              value={`₹${number(s.market_cap == null ? null : s.market_cap / 10, 0)} Cr`}
              sub="Available price × reported shares"
            />
            <Stat
              label="Trailing reported P/E"
              value={`${number(s.pe)}x`}
              sub={`Fiscal period ${s.financial_period}`}
            />
            <Stat
              label="Return on equity"
              value={`${number(s.roe)}%`}
              sub="Average equity denominator"
            />
            <Stat
              label="Revenue growth YoY"
              value={percent(s.revenue_growth)}
              sub="Latest reported annual period"
            />
          </div>
          <div className="detail-grid">
            <Panel
              title="Price history"
              sub={
                s.data_status === 'simulated'
                  ? 'Synthetic daily OHLCV · total-return consistent fixture'
                  : 'Upstox daily OHLCV · corporate action adjustments unverified'
              }
              action={
                <div className="segment">
                  {[
                    [22, '1M'],
                    [63, '3M'],
                    [126, '6M'],
                    [252, '1Y'],
                    [756, '3Y'],
                  ].map(([n, l]) => (
                    <button
                      key={n}
                      className={range === n ? 'selected' : ''}
                      onClick={() => setRange(Number(n))}
                    >
                      {l}
                    </button>
                  ))}
                </div>
              }
            >
              {bars.error ? (
                <ErrorState message={bars.error} />
              ) : bars.data ? (
                <>
                  {zoneSnapshot && (
                    <button className="btn" aria-pressed={orderBlocksVisible}
                      onClick={() => setOrderBlocksVisible((visible) => !visible)}>
                      {orderBlocksVisible ? 'Hide order blocks' : 'Show order blocks'}
                    </button>
                  )}
                  <LineChart
                    values={bars.data.items.map((b) => b.close)}
                    labels={bars.data.items.map((b) => b.date)}
                    height={285}
                    currency
                    candles={orderBlocksVisible ? bars.data.items : undefined}
                    zones={orderBlocksVisible ? zoneSnapshot?.zones.filter((zone) => zone.status !== 'invalidated') : undefined}
                    levels={orderBlocksVisible && zoneSnapshot ? orderBlockLevels(zoneSnapshot.levels) : undefined}
                  />
                  {orderBlocksVisible && zoneSnapshot && <OrderBlockDetails snapshot={zoneSnapshot} />}
                  {bars.data.chart_patterns && <DailyChartTags patterns={bars.data.chart_patterns} />}
                </>
              ) : (
                <Loading />
              )}
            </Panel>
            <Panel title="Research score" sub="Sector-relative · coverage-adjusted">
              <div className="score-summary">
                <ScoreRing score={sc?.score ?? null} size={96} />
                <div>
                  <strong>{sc?.score === null ? 'Unavailable' : 'Research score'}</strong>
                  <small>{sc?.model_version || 'Calculating…'}</small>
                  <span>{number((sc?.coverage || 0) * 100, 0)}% factor coverage</span>
                </div>
              </div>
              <label className="field score-model">
                Research horizon
                <select value={model} onChange={(e) => setModel(e.target.value)}>
                  <option value="long_term">Long-term fundamentals</option>
                  <option value="swing">Swing research</option>
                </select>
              </label>
              {sc?.reason && (
                <p className="notice">{sc.reason.replaceAll('_', ' ').toLowerCase()}</p>
              )}
              <div className="factor-list">
                {Object.entries(sc?.components || {}).map(([k, c]) => (
                  <div key={k}>
                    <span>{k}</span>
                    <div>
                      <i style={{ width: `${c.score || 0}%` }} />
                    </div>
                    <strong>{number(c.score, 0)}</strong>
                  </div>
                ))}
              </div>
              <span className="small muted score-foot">
                Not a buy, sell or hold recommendation.
              </span>
            </Panel>
          </div>
          <div className="detail-grid">
            <Panel
              title="Why this score?"
              sub="Exact weighted contribution to the total, after missing-data reweighting"
            >
              <div className="contribution-grid">
                {Object.entries(sc?.components || {}).map(([k, c]) => (
                  <div key={k}>
                    <span>{k}</span>
                    <strong>
                      {number(c.contribution)} <small>points</small>
                    </strong>
                    <small>
                      {number(c.effective_weight * 100, 1)}% effective weight ·{' '}
                      {number(c.coverage * 100, 0)}% inputs
                    </small>
                  </div>
                ))}
              </div>
            </Panel>
            <Panel title="Know the limits" sub="Data quality is part of the research">
              <div className="note-list">
                <p>
                  <Database size={16} />
                  <span>
                    <strong>{Math.round(s.coverage * 270)} of 270 metrics available</strong>Missing
                    licensed or disclosed inputs are excluded from scores.
                  </span>
                </p>
                <p>
                  <Info size={16} />
                  <span>
                    <strong>Financials through {s.financial_period}</strong>Price and
                    financial-statement dates are different.
                  </span>
                </p>
                <p>
                  <ShieldCheck size={16} />
                  <span>
                    <strong>Available sector peers</strong>Scores describe relative factors and
                    coverage, not investment merit.
                  </span>
                </p>
              </div>
            </Panel>
          </div>
        </>
      )}
      {tab === 'All metrics' &&
        (metrics.error ? (
          <ErrorState message={metrics.error} />
        ) : !metrics.data ? (
          <Loading />
        ) : (
          <MetricBrowser values={metrics.data.items} />
        ))}
      {tab === 'Financials' && (
        <Panel
          title="Annual financial statements"
          sub="Consolidated · INR millions · every period has an explicit publication timestamp"
        >
          {financials.error ? (
            <ErrorState message={financials.error} />
          ) : financials.data ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Fiscal year</th>
                    {['revenue', 'net_income', 'ebitda', 'cfo', 'fcf', 'equity', 'debt'].map(
                      (k) => (
                        <th key={k}>{k.replaceAll('_', ' ')}</th>
                      ),
                    )}
                    <th>Published</th>
                  </tr>
                </thead>
                <tbody>
                  {financials.data.items
                    .slice(-8)
                    .reverse()
                    .map((f) => (
                      <tr key={f.year}>
                        <td>
                          <strong>FY {f.year}</strong>
                        </td>
                        {['revenue', 'net_income', 'ebitda', 'cfo', 'fcf', 'equity', 'debt'].map(
                          (k) => (
                            <td key={k}>{number(Number(f[k]), 0)}</td>
                          ),
                        )}
                        <td>{String(f.published_at).slice(0, 10)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Loading />
          )}
        </Panel>
      )}
      {tab === 'Peers' && (
        <Panel
          title="Industry peers"
          sub="Point-in-time demo membership · comparisons use the same published cutoff"
        >
          {all.error ? (
            <ErrorState message={all.error} />
          ) : !all.data ? (
            <Loading />
          ) : (
            <StockTable stocks={all.data.items.filter((x) => x.sector === s.sector)} />
          )}
        </Panel>
      )}
      {tab === 'Sources' && (
        <Panel
          title="Observation provenance"
          sub="Source dates, entitlement and quality flags belong to each observation. Original publication dates may be unavailable."
        >
          {sources.error ? (
            <ErrorState message={sources.error} />
          ) : !sources.data ? (
            <Loading />
          ) : (
            <SourceList sources={sources.data.items} />
          )}
        </Panel>
      )}
    </>
  );
}

function SourceList({ sources }: { sources: Source[] }) {
  return (
    <div className="source-list">
      {sources.map((s) => (
        <div key={s.observation_id}>
          <div>
            <Database size={18} />
            <strong>{s.source_name}</strong>
            <span className="badge amber">SIMULATED</span>
          </div>
          <dl>
            <dt>Period</dt>
            <dd>{s.period_end}</dd>
            <dt>Published</dt>
            <dd>{s.published_at}</dd>
            <dt>Entitlement</dt>
            <dd>{s.licence_tag}</dd>
            <dt>Raw reference</dt>
            <dd className="mono">{s.raw_source_ref}</dd>
            <dt>Unit</dt>
            <dd>{s.unit}</dd>
          </dl>
        </div>
      ))}
    </div>
  );
}

const defaultRule: Rule = { mode: 'and', rules: [{ metric: '03-01', op: 'gt', value: 0 }] };
const presets: { name: string; rule: Rule }[] = [
  { name: 'All available companies', rule: defaultRule },
  {
    name: 'Quality compounders',
    rule: {
      mode: 'and',
      rules: [
        { metric: '01-01', op: 'gte', value: 12 },
        { metric: '02-03', op: 'gte', value: 8 },
      ],
    },
  },
  {
    name: 'Value & cash generation',
    rule: {
      mode: 'and',
      rules: [
        { metric: '03-01', op: 'lte', value: 40 },
        { metric: '01-29', op: 'gte', value: 1 },
      ],
    },
  },
  {
    name: 'Momentum lens',
    rule: {
      mode: 'and',
      rules: [
        { metric: '05-13', op: 'eq', value: 1 },
        { metric: '05-31', op: 'gt', value: 0 },
      ],
    },
  },
];
function RuleEditor({
  rule,
  onChange,
  registry,
  depth = 0,
}: {
  rule: Rule;
  onChange: (r: Rule) => void;
  registry: MetricSpec[];
  depth?: number;
}) {
  if (rule.mode)
    return (
      <div className={`rule-group depth-${depth}`}>
        <div className="rule-group-head">
          <span>Match</span>
          <select
            aria-label={`Group operator level ${depth}`}
            value={rule.mode}
            onChange={(e) => onChange({ ...rule, mode: e.target.value as 'and' | 'or' })}
          >
            <option value="and">ALL (AND)</option>
            <option value="or">ANY (OR)</option>
          </select>
          <span>of these conditions</span>
        </div>
        <div className="rule-children">
          {rule.rules?.map((r, i) => (
            <div key={i} className="rule-child">
              <RuleEditor
                rule={r}
                registry={registry}
                depth={depth + 1}
                onChange={(next) =>
                  onChange({ ...rule, rules: rule.rules!.map((v, j) => (i === j ? next : v)) })
                }
              />
              <button
                aria-label={`Remove condition ${i + 1}`}
                className="icon-btn"
                disabled={rule.rules!.length === 1}
                onClick={() => onChange({ ...rule, rules: rule.rules!.filter((_, j) => j !== i) })}
              >
                <X size={14} />
              </button>
            </div>
          ))}
        </div>
        <div className="rule-add">
          <button
            className="text-link"
            onClick={() =>
              onChange({
                ...rule,
                rules: [...(rule.rules || []), { metric: '01-01', op: 'gte', value: 10 }],
              })
            }
          >
            <Plus size={14} />
            Add condition
          </button>
          {depth < 2 && (
            <button
              className="text-link muted"
              onClick={() =>
                onChange({
                  ...rule,
                  rules: [
                    ...(rule.rules || []),
                    { mode: 'or', rules: [{ metric: '02-01', op: 'gte', value: 10 }] },
                  ],
                })
              }
            >
              <Plus size={14} />
              Add group
            </button>
          )}
        </div>
      </div>
    );
  return (
    <div className="rule-row">
      <select
        aria-label="Metric"
        value={rule.metric}
        onChange={(e) => onChange({ ...rule, metric: e.target.value })}
      >
        {registry.map((m) => (
          <option key={m.id} value={m.id}>
            {m.id} · {m.name}
          </option>
        ))}
      </select>
      <select
        aria-label="Comparison operator"
        value={rule.op}
        onChange={(e) => onChange({ ...rule, op: e.target.value })}
      >
        {[
          ['gt', '>'],
          ['gte', '≥'],
          ['lt', '<'],
          ['lte', '≤'],
          ['eq', '='],
          ['between', 'Between'],
          ['percentile_gte', 'Percentile ≥'],
          ['percentile_lte', 'Percentile ≤'],
        ].map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
      <input
        type="number"
        aria-label="Threshold"
        value={rule.value}
        onChange={(e) => onChange({ ...rule, value: Number(e.target.value) })}
      />
      {rule.op === 'between' && (
        <input
          aria-label="Upper threshold"
          type="number"
          value={rule.upper ?? rule.value}
          onChange={(e) => onChange({ ...rule, upper: Number(e.target.value) })}
        />
      )}
    </div>
  );
}

type ScreenResults = {
  items: Stock[];
  as_of: string;
  data_status: string;
};

function describeScreenRule(rule: Rule, registry: MetricSpec[]) {
  if (rule.mode)
    return `${rule.mode === 'and' ? 'All' : 'Any'} of ${rule.rules?.length ?? 0} conditions`;
  const metric = registry.find((item) => item.id === rule.metric);
  const operators: Record<string, string> = {
    gt: '>',
    gte: '≥',
    lt: '<',
    lte: '≤',
    eq: '=',
    percentile_gte: 'percentile ≥',
    percentile_lte: 'percentile ≤',
  };
  const operator = rule.op ?? 'gte';
  const expression =
    operator === 'between'
      ? `${rule.value} to ${rule.upper}`
      : `${operators[operator] ?? operator} ${rule.value}`;
  return `${metric?.name || rule.metric} ${expression}${metric?.unit && !operator.startsWith('percentile') ? ` ${metric.unit}` : ''}`;
}

export function Screener() {
  const { marketMode, sessionReady, user } = useAlpha();
  if (marketMode === 'unavailable')
    return <ErrorState message="Market data is temporarily unavailable." />;
  if (!marketMode || (marketMode !== 'demo' && !sessionReady)) return <Loading />;
  return <ScreenBuilder key={marketMode === 'demo' ? 'sample' : user?.id || 'guest'} />;
}

function ScreenBuilder() {
  const registry = useQuery<{ items: MetricSpec[] }>('/registry'),
    { user, ensureSession, notify } = useAlpha(),
    [rule, setRule] = useState<Rule>(defaultRule),
    [sector, setSector] = useState(''),
    [name, setName] = useState('My research screen'),
    [results, setResults] = useState<(ScreenResults & { filters: string }) | null>(null),
    [busy, setBusy] = useState(true),
    [error, setError] = useState('');
  const saved = useQuery<{ items: Screen[] }>(user ? '/screens' : null);
  const items = results?.items ?? [];
  const criteriaChanged = !!results && results.filters !== JSON.stringify([rule, sector]);
  const execute = useCallback(async (rule: Rule, sector: string) => {
    setBusy(true);
    setError('');
    setResults(null);
    try {
      const r = await api<ScreenResults>('/screens/run', { rule, sector });
      setResults({ ...r, filters: JSON.stringify([rule, sector]) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, []);
  useEffect(() => {
    const initialSector = new URLSearchParams(window.location.search).get('sector') || '';
    setSector(initialSector);
    void execute(defaultRule, initialSector);
  }, [execute]);
  async function save() {
    try {
      await ensureSession();
      await api('/screens', { name, sector, rule });
      notify('Research screen saved');
      saved.reload();
    } catch (e) {
      notify((e as Error).message);
    }
  }
  return (
    <>
      <PageTitle
        title="Find businesses worth a closer look."
        description="Start with a preset or choose your own filters. Run the screen to see which companies match."
        action={
          <button
            className="btn"
            disabled={busy || criteriaChanged || !items.length}
            onClick={() =>
              downloadCSV(`${BRAND.slug}-screen.csv`, [
                [
                  'symbol',
                  'company',
                  'price_INR',
                  'score',
                  'coverage',
                  'data_status',
                  'data_cutoff',
                ],
                ...items.map((s) => [
                  s.symbol,
                  s.name,
                  s.price,
                  s.score,
                  s.coverage,
                  s.data_status,
                  results?.as_of,
                ]),
              ])
            }
          >
            <Download size={15} />
            Export results
          </button>
        }
      />
      <section className="screen-presets" aria-labelledby="screen-presets-title">
        <h2 id="screen-presets-title">Start with a preset</h2>
        <div className="presets">
          {presets.map((p) => (
            <button
              key={p.name}
              aria-pressed={name === p.name && JSON.stringify(rule) === JSON.stringify(p.rule)}
              onClick={() => {
                setRule(structuredClone(p.rule));
                setName(p.name);
              }}
            >
              <Sparkles size={14} />
              {p.name}
            </button>
          ))}
          {saved.data?.items.map((s) => (
            <button
              key={s.id}
              onClick={() => {
                setRule(s.rule);
                setName(s.name);
                setSector(s.sector);
              }}
            >
              <Bookmark size={13} />
              {s.name}
            </button>
          ))}
        </div>
      </section>
      <Panel
        title="Screen filters"
        sub="Companies with missing or inapplicable values are excluded by the affected filter."
      >
        <div className="screener-builder">
          <div className="screen-meta">
            <label className="field">
              Screen name
              <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} />
            </label>
            <label className="field">
              Sector
              <select value={sector} onChange={(e) => setSector(e.target.value)}>
                <option value="">All sectors</option>
                {[
                  'Information Technology',
                  'Energy',
                  'Banking',
                  'Healthcare',
                  'Consumer Staples',
                  'Industrials',
                  'Automobiles',
                  'Metals',
                ].map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
          </div>
          {registry.data && (
            <div className="screen-rule-preview" aria-label="Current screen conditions">
              {rule.mode && (
                <span className="muted">{rule.mode === 'and' ? 'Match all' : 'Match any'}</span>
              )}
              {(rule.rules ?? [rule]).map((item, index) => (
                <span className="badge" key={index}>
                  {describeScreenRule(item, registry.data!.items)}
                </span>
              ))}
            </div>
          )}
          <details className="screen-rule-editor">
            <summary>Edit filters and nested rules</summary>
            {registry.data ? (
              <RuleEditor rule={rule} registry={registry.data.items} onChange={setRule} />
            ) : registry.error ? (
              <ErrorState message={registry.error} retry={registry.reload} />
            ) : (
              <Loading />
            )}
          </details>
          <div className="builder-footer">
            <span className="small muted">
              <Info size={13} />
              Percentiles use ascending raw values within sector peers.
            </span>
            <div>
              <button className="btn" onClick={save}>
                <Bookmark size={14} />
                Save screen
              </button>
              <button
                className="btn primary"
                disabled={busy}
                onClick={() => void execute(rule, sector)}
              >
                <SlidersHorizontal size={14} />
                {busy ? 'Screening…' : 'Run screen'}
              </button>
            </div>
          </div>
        </div>
      </Panel>
      {error && <ErrorState message={error} retry={() => void execute(rule, sector)} />}
      {busy && (
        <p role="status" className="notice">
          Checking which companies match…
        </p>
      )}
      {results && (
        <Panel
          title={`${items.length} ${items.length === 1 ? 'company matches' : 'companies match'}`}
          sub={
            results.data_status === 'simulated'
              ? 'Sample data · long-term scores'
              : 'Internal source · long-term scores'
          }
          action={<span className="badge">Data cutoff {results.as_of}</span>}
        >
          {criteriaChanged && (
            <p role="status" className="notice">
              Filters changed. Run the screen to update these results.
            </p>
          )}
          {items.length ? (
            <StockTable stocks={items} />
          ) : (
            <Empty
              title="No matches"
              description="Try widening a threshold or selecting all sectors."
            />
          )}
        </Panel>
      )}
    </>
  );
}

export function MetricBrowser({ values }: { values?: Metric[] }) {
  const registry = useQuery<{ items: MetricSpec[]; categories: Record<string, number> }>(
      '/registry',
    ),
    [q, setQ] = useState(''),
    [category, setCategory] = useState(''),
    [status, setStatus] = useState('all'),
    [open, setOpen] = useState('');
  const mapped = new Map(values?.map((v) => [v.id, v]));
  const list =
    registry.data?.items.filter(
      (m) =>
        (!category || m.category === category) &&
        (m.name + ' ' + m.id + ' ' + m.formula).toLowerCase().includes(q.toLowerCase()) &&
        (status === 'all' ||
          (status === 'implemented'
            ? m.implementation_status === 'implemented'
            : m.implementation_status === 'source_blocked')),
    ) || [];
  return (
    <Panel
      title="The complete parameter registry"
      sub="Versioned formulas, explicit reporting horizons, and honest missingness."
    >
      <div className="metric-filters">
        <div className="input-icon">
          <Search size={16} />
          <input
            placeholder="Search 270 metrics…"
            aria-label="Search metrics"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <select
          aria-label="Metric category"
          value={category}
          onChange={(e) => setCategory(e.target.value)}
        >
          <option value="">All categories</option>
          {Object.entries(registry.data?.categories || {}).map(([c, n]) => (
            <option key={c} value={c}>
              {c} ({n})
            </option>
          ))}
        </select>
        <select
          aria-label="Implementation status"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="all">All statuses</option>
          <option value="implemented">Implemented formulas</option>
          <option value="blocked">Source required</option>
        </select>
        <span className="small muted">{list.length} parameters</span>
      </div>
      {registry.loading ? (
        <Loading />
      ) : registry.error ? (
        <ErrorState message={registry.error} />
      ) : (
        <div className="metric-list">
          {list.map((m) => {
            const v = mapped.get(m.id);
            return (
              <div key={m.id} className={`metric-item ${open === m.id ? 'expanded' : ''}`}>
                <button
                  className="metric-item-main"
                  onClick={() => setOpen(open === m.id ? '' : m.id)}
                  aria-expanded={open === m.id}
                >
                  <span className="metric-id">{m.id}</span>
                  <span>
                    <strong>{m.name}</strong>
                    <small>{m.category}</small>
                  </span>
                  <span className="metric-value">
                    {values ? (
                      v?.value === null || v?.value === undefined ? (
                        <small className="muted">
                          {v?.validity_status === 'not_applicable'
                            ? 'Not applicable'
                            : 'Unavailable'}
                        </small>
                      ) : (
                        <>
                          {number(v.value)} <small>{v.unit}</small>
                        </>
                      )
                    ) : (
                      <span
                        className={`badge ${m.implementation_status === 'implemented' ? 'green' : 'amber'}`}
                      >
                        {m.implementation_status === 'implemented'
                          ? 'IMPLEMENTED'
                          : 'SOURCE REQUIRED'}
                      </span>
                    )}
                  </span>
                  <ChevronDown size={15} />
                </button>
                {open === m.id && (
                  <div className="metric-spec">
                    <p className="formula">{m.formula}</p>
                    <p>{m.economic_rationale}</p>
                    <dl>
                      <dt>Inputs</dt>
                      <dd>{m.inputs.join(', ')}</dd>
                      <dt>Horizon</dt>
                      <dd>{m.horizon}</dd>
                      <dt>Direction</dt>
                      <dd>{m.direction}</dd>
                      <dt>Version</dt>
                      <dd>{m.version}</dd>
                      <dt>Publication rule</dt>
                      <dd>{m.lag_policy}</dd>
                      {v?.reason && (
                        <>
                          <dt>Unavailable reason</dt>
                          <dd className="mono">{v.reason}</dd>
                        </>
                      )}
                    </dl>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

export function Metrics() {
  return (
    <>
      <PageTitle
        eyebrow="TRANSPARENCY IS THE FOUNDATION"
        title="Every parameter. Every formula."
        description="270 definitions across 10 research dimensions. Inspect the method behind the number."
        action={
          <a href="/api/v1/registry" target="_blank" rel="noreferrer" className="btn">
            <ExternalLink size={15} />
            Registry API
          </a>
        }
      />
      <div className="stats-row">
        <Stat label="Unique definitions" value="270" sub="Exact catalog counts preserved" />
        <Stat label="Implemented formulas" value="210" sub="Calculated when valid inputs exist" />
        <Stat
          label="Source-dependent definitions"
          value="60"
          sub="Return null until required inputs exist"
        />
      </div>
      <MetricBrowser />
    </>
  );
}

export function DataSources() {
  const quality = useQuery<Quality>('/admin/quality'),
    { user, ensureSession, notify } = useAlpha(),
    [result, setResult] = useState(''),
    [busy, setBusy] = useState(false);
  async function validate(file: File) {
    setBusy(true);
    try {
      await ensureSession();
      const r = await api<{ rows: number; notice: string }>('/import/ohlcv/validate', {
        content: await file.text(),
      });
      setResult(`${r.rows} rows passed OHLCV validation. ${r.notice}`);
    } catch (e) {
      setResult((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const q = quality.data;
  return (
    <>
      <PageTitle
        eyebrow="KNOW WHAT YOU ARE LOOKING AT"
        title="Good research starts with its sources."
        description="Track coverage, publication dates, adapter health and data entitlements."
        action={
          <a className="btn" href="/api/docs" target="_blank" rel="noreferrer">
            <ExternalLink size={15} />
            API documentation
          </a>
        }
      />
      {quality.error ? (
        <ErrorState message={quality.error} />
      ) : !q ? (
        <Loading />
      ) : (
        <>
          <div className="stats-row four">
            <Stat
              label="Dataset mode"
              value={q.data_status === 'simulated' ? 'Synthetic' : 'Upstox · internal'}
              sub={q.dataset}
            />
            <Stat
              label="Instrument coverage"
              value={`${q.symbols} stocks`}
              sub="Companies available in the active source"
            />
            <Stat
              label="Formula coverage"
              value={`${q.implemented_formulas} / 270`}
              sub={`${q.source_blocked} require additional sources`}
            />
            <Stat
              label="Price cutoff"
              value={q.as_of}
              sub={
                q.data_status === 'simulated'
                  ? 'Calendar: synthetic weekdays'
                  : 'Provider-reported sessions'
              }
            />
          </div>
          <div className="detail-grid">
            <Panel
              title="Source adapters"
              sub="Source activation is controlled by the owner account."
            >
              <div className="adapter-list">
                {q.adapters.map((a) => (
                  <div key={a.name}>
                    <span className="adapter-icon">
                      <Database size={20} />
                    </span>
                    <span>
                      <strong>{a.name.replaceAll('_', ' ')}</strong>
                      <small>{a.mode || 'Requires licensed credentials and integration'}</small>
                    </span>
                    <span className={`badge ${a.status === 'healthy' ? 'green' : 'amber'}`}>
                      {a.status.replaceAll('_', ' ')}
                    </span>
                  </div>
                ))}
              </div>
            </Panel>
            <Panel title="Release gates" sub="Operational permissions are explicit.">
              <div className="gates">
                {Object.entries(q.gates).map(([k, v]) => (
                  <div key={k}>
                    <span>{k.replaceAll('_', ' ')}</span>
                    <span className={`badge ${v ? 'green' : 'amber'}`}>
                      {v ? 'Configured' : 'Not configured'}
                    </span>
                  </div>
                ))}
              </div>
            </Panel>
          </div>
          <Panel
            title="Metric availability by company"
            sub="Formula validity and sector applicability are checked independently."
          >
            <div className="coverage-grid">
              {Object.entries(q.coverage_by_symbol).map(([s, c]) => (
                <Link key={s} href={`/stocks/${encodeURIComponent(s)}`}>
                  <strong>{s}</strong>
                  <div className="coverage-track">
                    <i style={{ width: `${c * 100}%` }} />
                  </div>
                  <span>{number(c * 100, 1)}%</span>
                </Link>
              ))}
            </div>
          </Panel>
          <div className="detail-grid">
            <Panel
              title="Validate an OHLCV file"
              sub="Check data quality before integrating a new source."
            >
              <div className="import-box">
                <Database size={26} />
                <h3>{busy ? 'Validating…' : 'Bring a CSV into view'}</h3>
                <p>
                  Required columns: date, open, high, low, close, volume, published_at. Publication
                  timestamps must include a timezone.
                </p>
                <label className="btn">
                  Choose CSV
                  <input
                    type="file"
                    accept=".csv,text/csv"
                    className="file-input"
                    disabled={busy}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) validate(f);
                    }}
                  />
                </label>
                {result && (
                  <p role="status" className="notice">
                    {result}
                  </p>
                )}
              </div>
            </Panel>
            <Panel title="Provenance and reconciliation" sub="What the demo can establish">
              <div className="prose">
                <p>
                  Every source record carries an instrument ID, effective period, publication and
                  retrieval timestamps, currency, unit, source reference, entitlement tag and
                  quality flags.
                </p>
                <p>
                  The fixture has no duplicate price dates or unmatched symbols. It cannot establish
                  reconciliation against exchange or audited filings because an independent source
                  is not connected.
                </p>
                <p>
                  CSV validation checks schema, dates, duplicate rows, finite positive values and
                  OHLC consistency. Validated uploads do not silently replace the research universe.
                </p>
                <Link className="text-link" href="/stocks/TCS">
                  Inspect an observation <ArrowRight size={14} />
                </Link>
              </div>
            </Panel>
          </div>
          {user?.role === 'admin' && <AdminAudit />}
        </>
      )}
    </>
  );
}
function AdminAudit() {
  const audit = useQuery<{
    items: { id: string; action: string; created_at: string; user_id: string }[];
  }>('/admin/audit');
  return (
    <Panel title="Immutable operational audit" sub="Visible to administrators only.">
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Timestamp UTC</th>
              <th>Action</th>
              <th>Actor ID</th>
            </tr>
          </thead>
          <tbody>
            {audit.data?.items.map((a) => (
              <tr key={a.id}>
                <td>{a.created_at}</td>
                <td>{a.action}</td>
                <td className="mono">{a.user_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
