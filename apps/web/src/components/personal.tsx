'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import {
  ArrowRight,
  ArrowUpRight,
  Plus,
  Bookmark,
  Download,
  Upload,
  Sparkles,
  Play,
  ShieldCheck,
  Info,
  Check,
  LockKeyhole,
  Mail,
  Trash2,
  LogOut,
  FlaskConical,
  FileText,
  Bell,
  ChevronDown,
  Settings,
  ExternalLink,
} from 'lucide-react';
import { api, number, money, percent, downloadCSV } from '@/lib/api';
import { BRAND } from '@/lib/brand';
import type {
  User,
  Stock,
  Portfolio,
  Transaction,
  Report,
  Backtest,
  Alert,
  Entitlements,
} from '@/lib/types';
import {
  useAlpha,
  useLinkedWorkspaceRow,
  useQuery,
  Loading,
  ErrorState,
  PageTitle,
  Panel,
  Stat,
  StockTable,
  SessionPrompt,
  Empty,
  CompanyMark,
} from './shared';
import { LineChart, Sparkline } from './charts';
const ResearchStockChat = dynamic(() => import('./stock-chat'), { loading: Loading });

export function Watchlist() {
  const { user, ensureSession, notify } = useAlpha(),
    data = useQuery<{ items: Stock[] }>(user ? '/watchlists' : null),
    all = useQuery<{ items: Stock[] }>('/instruments'),
    [symbol, setSymbol] = useState('TCS');
  async function add() {
    try {
      await ensureSession();
      await api('/watchlists', { symbol });
      data.reload();
      notify(`${symbol} is in your watchlist`);
    } catch (e) {
      notify((e as Error).message);
    }
  }
  async function remove(id: string) {
    try {
      await api(`/resources/${id}`, undefined, 'DELETE');
      data.reload();
      notify('Removed from watchlist');
    } catch (e) {
      notify((e as Error).message);
    }
  }
  return (
    <>
      <PageTitle
        eyebrow="FOLLOW YOUR CONVICTION"
        title="Your ideas, kept in view."
        description="A focused place to follow companies and return to the evidence."
        action={
          <Link href="/reviews/alerts" className="btn">
            <Bell size={15} />
            Manage alerts
          </Link>
        }
      />
      <Panel
        title="Add a company"
        sub="Your watchlist is private to this account or isolated demo session."
      >
        <div className="inline-form">
          <select
            aria-label="Company to watch"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
          >
            {all.data?.items.map((s) => (
              <option value={s.symbol} key={s.symbol}>
                {s.symbol} · {s.name}
              </option>
            ))}
          </select>
          <button className="btn primary" onClick={add}>
            <Plus size={15} />
            Add to watchlist
          </button>
        </div>
      </Panel>
      {!user ? (
        <SessionPrompt />
      ) : data.error ? (
        <ErrorState message={data.error} retry={data.reload} />
      ) : data.loading ? (
        <Loading />
      ) : (
        <Panel
          title={`Your watchlist · ${data.data?.items.length || 0} companies`}
          action={
            <button
              className="text-link"
              onClick={() =>
                downloadCSV('watchlist.csv', [
                  ['symbol', 'price', 'score', 'data_status'],
                  ...(data.data?.items || []).map((s) => [s.symbol, s.price, s.score, 'simulated']),
                ])
              }
            >
              <Download size={14} />
              Export
            </button>
          }
        >
          <StockTable stocks={data.data?.items || []} watch onRemove={remove} />
        </Panel>
      )}
    </>
  );
}

export function PortfolioPage() {
  const { user, ensureSession, notify } = useAlpha(),
    data = useQuery<Portfolio>(user ? '/portfolios' : null),
    [form, setForm] = useState<Transaction>({
      symbol: 'TCS',
      side: 'BUY',
      date: '2026-11-10',
      quantity: 10,
      price: 3448.6,
      fees: 10,
    }),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const all = useQuery<{ items: Stock[] }>('/instruments');
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await ensureSession();
      await api('/portfolios/transactions', form);
      data.reload();
      notify('Transaction recorded');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function importFile(file: File) {
    setBusy(true);
    setError('');
    try {
      await ensureSession();
      const r = await api<{ imported: number }>('/portfolios/import', {
        content: await file.text(),
      });
      data.reload();
      notify(`${r.imported} transactions imported`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const p = data.data;
  return (
    <>
      <PageTitle
        eyebrow="THE WHOLE PICTURE"
        title="Know what your portfolio holds."
        description="Track transactions, concentration and returns with every assumption visible."
        action={
          <>
            <Link className="btn primary" href="/portfolio-review">
              <ShieldCheck size={15} />
              Review exposure
            </Link>
            <button
              className="btn"
              onClick={() =>
                downloadCSV('portfolio-template.csv', [
                  ['symbol', 'side', 'date', 'quantity', 'price', 'fees'],
                  ['TCS', 'BUY', '2026-11-10', 10, 3448.6, 10],
                ])
              }
            >
              <Download size={15} />
              CSV template
            </button>
            <label className="btn">
              <Upload size={15} />
              Import CSV
              <input
                type="file"
                className="file-input"
                accept=".csv,text/csv"
                disabled={busy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) importFile(f);
                }}
              />
            </label>
          </>
        }
      />
      {!user && <SessionPrompt />}
      {data.error && <ErrorState message={data.error} retry={data.reload} />}
      {p && (
        <>
          <div className="stats-row four">
            <Stat
              label="Portfolio value"
              value={money(p.nav, 0)}
              sub="Valued at synthetic closing prices"
            />
            <Stat
              label="Unrealized P&L"
              value={money(p.unrealized_pnl, 0)}
              sub={percent(p.cost_basis ? (p.unrealized_pnl / p.cost_basis) * 100 : 0)}
              positive={p.unrealized_pnl >= 0}
            />
            <Stat
              label="Money-weighted XIRR"
              value={p.xirr === null ? '—' : `${number(p.xirr)}%`}
              sub="Dated cash flows · annualized"
            />
            <Stat
              label="Time-weighted return"
              value={p.twr === null ? '—' : `${number(p.twr)}%`}
              sub="Trades assumed at session close"
            />
          </div>
          <Panel
            title="Holdings"
            sub={`As of ${p.as_of} · Moving-average cost basis`}
            action={
              <button
                className="text-link"
                onClick={() =>
                  downloadCSV('portfolio.csv', [
                    ['symbol', 'quantity', 'average_cost', 'price', 'value', 'unrealized_pnl'],
                    ...p.positions.map((h) => [
                      h.symbol,
                      h.quantity,
                      h.average_cost,
                      h.price,
                      h.value,
                      h.unrealized_pnl,
                    ]),
                  ])
                }
              >
                <Download size={14} />
                Export
              </button>
            }
          >
            {p.positions.length ? (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Company</th>
                      <th>Quantity</th>
                      <th>Avg. cost</th>
                      <th>Price</th>
                      <th>Current value</th>
                      <th>Unrealized P&L</th>
                      <th>Weight</th>
                    </tr>
                  </thead>
                  <tbody>
                    {p.positions.map((h, i) => (
                      <tr key={h.symbol}>
                        <td>
                          <Link
                            className="company-cell"
                            href={`/stocks/${encodeURIComponent(h.symbol)}`}
                          >
                            <CompanyMark symbol={h.symbol} index={i} />
                            <span>
                              <strong>{h.symbol}</strong>
                              <small>{h.sector}</small>
                            </span>
                          </Link>
                        </td>
                        <td>{number(h.quantity, 4)}</td>
                        <td>{money(h.average_cost)}</td>
                        <td>{money(h.price)}</td>
                        <td>
                          <strong>{money(h.value, 0)}</strong>
                        </td>
                        <td className={h.unrealized_pnl >= 0 ? 'positive' : 'negative'}>
                          {money(h.unrealized_pnl, 0)}
                        </td>
                        <td>{number(h.weight * 100)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty
                title="Start with a transaction"
                description="Record a purchase below or import the CSV template."
              />
            )}
          </Panel>
          <div className="detail-grid">
            <Panel title="Sector allocation" sub="Exposure by current holdings value">
              <div className="allocation-list">
                {Object.entries(p.sector_exposure).map(([s, w], i) => (
                  <div key={s}>
                    <span>
                      <i className={`allocation-dot color-${i % 6}`} />
                      {s}
                    </span>
                    <div>
                      <i style={{ width: `${w * 100}%` }} />
                    </div>
                    <strong>{number(w * 100, 1)}%</strong>
                  </div>
                ))}
              </div>
              <div className="allocation-footer">
                Concentration HHI <strong>{number(p.concentration_hhi, 3)}</strong>
                <small>0 to 1 · higher means more concentrated</small>
              </div>
            </Panel>
            <Panel
              title="Cash and realized performance"
              sub="Completed transactions, fees and cash distributions"
            >
              <div className="key-values">
                <div>
                  <span>Realized P&L</span>
                  <strong>{money(p.realized_pnl)}</strong>
                </div>
                <div>
                  <span>Dividends received</span>
                  <strong>{money(p.dividends)}</strong>
                </div>
                <div>
                  <span>Recorded fees</span>
                  <strong>{money(p.fees)}</strong>
                </div>
                <div>
                  <span>Open position cost</span>
                  <strong>{money(p.cost_basis)}</strong>
                </div>
              </div>
              <p className="notice small">{p.warnings.join(' ')}</p>
            </Panel>
          </div>
        </>
      )}
      <Panel
        title="Record a transaction"
        sub="Manual entries are user-supplied assumptions; they are not broker-confirmed."
      >
        <form onSubmit={submit} className="transaction-form">
          <label className="field">
            Company
            <select
              value={form.symbol}
              onChange={(e) => {
                const s = all.data?.items.find((s) => s.symbol === e.target.value);
                setForm({ ...form, symbol: e.target.value, price: s?.price || 0 });
              }}
            >
              {all.data?.items.map((s) => (
                <option key={s.symbol}>{s.symbol}</option>
              ))}
            </select>
          </label>
          <label className="field">
            Type
            <select value={form.side} onChange={(e) => setForm({ ...form, side: e.target.value })}>
              <option>BUY</option>
              <option>SELL</option>
              <option>DIVIDEND</option>
            </select>
          </label>
          <label className="field">
            Date
            <input
              type="date"
              min="2013-01-01"
              max={new Date().toISOString().slice(0, 10)}
              required
              value={form.date}
              onChange={(e) => setForm({ ...form, date: e.target.value })}
            />
          </label>
          {(['quantity', 'price', 'fees'] as const).map((k) => (
            <label className="field" key={k}>
              {k === 'price' ? 'Price / dividend per share' : k}
              <input
                required
                type="number"
                min={k === 'fees' ? 0 : 0.0001}
                step="any"
                value={form[k]}
                onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })}
              />
            </label>
          ))}
          <button className="btn primary" disabled={busy}>
            <Plus size={15} />
            {busy ? 'Saving…' : 'Record transaction'}
          </button>
        </form>
        {error && (
          <p className="notice error" role="alert">
            {error}
          </p>
        )}
      </Panel>
      {p && (
        <Panel
          title="Transaction ledger"
          sub="Chronological entries · fees included in cost and realized returns"
        >
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Company</th>
                  <th>Type</th>
                  <th>Quantity</th>
                  <th>Price</th>
                  <th>Fees</th>
                </tr>
              </thead>
              <tbody>
                {p.transactions
                  .slice()
                  .reverse()
                  .map((t, i) => (
                    <tr key={i}>
                      <td>{t.date}</td>
                      <td>
                        <strong>{t.symbol}</strong>
                      </td>
                      <td>
                        <span className={`badge ${t.side === 'BUY' ? 'green' : ''}`}>{t.side}</span>
                      </td>
                      <td>{number(t.quantity)}</td>
                      <td>{money(t.price)}</td>
                      <td>{money(t.fees)}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </>
  );
}

export function ResearchPage() {
  const [researchMode, setResearchMode] = useState<'chat' | 'compare'>('chat'),
    [chatSymbol, setChatSymbol] = useState('TCS');
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  const selectedCompany = companies.data?.items.find((company) => company.symbol === chatSymbol);
  useEffect(() => {
    if (
      companies.data?.items.length &&
      !companies.data.items.some((company) => company.symbol === chatSymbol)
    )
      setChatSymbol(companies.data.items[0].symbol);
  }, [companies.data, chatSymbol]);
  const { user: researchUser } = useAlpha();
  const aiStatus = useQuery<{ enabled: boolean; authentication_available: boolean }>(
    researchUser ? '/research/ai/status' : null,
  );
  const [useAi, setUseAi] = useState(false);
  const { ensureSession, notify } = useAlpha(),
    [question, setQuestion] = useState('Explain the fundamentals, valuation and key risks.'),
    [symbols, setSymbols] = useState('TCS'),
    [report, setReport] = useState<Report | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  useEffect(() => {
    const s = new URLSearchParams(window.location.search).get('symbol');
    if (s) {
      setSymbols(s);
      setChatSymbol(s.split(',')[0].trim().toUpperCase());
    }
  }, []);
  async function generate(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      await ensureSession();
      const r = await api<Report>('/reports', {
        use_ai: useAi,
        symbols: symbols
          .split(',')
          .map((s) => s.trim().toUpperCase())
          .filter(Boolean),
        question,
      });
      setReport(r);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="research-workspace studio-workspace">
      <section className="research-hero">
        <div>
          <span className="hero-kicker">
            <Sparkles size={14} /> THE RESEARCH STUDIO
          </span>
          <h1>Conviction starts with clarity.</h1>
          <p>Your company. Every angle. The evidence behind it.</p>
        </div>
        <span className="studio-private">
          <LockKeyhole size={13} /> Your private workspace
        </span>
      </section>
      <div className="research-switch" role="group" aria-label="Research mode">
        <button
          className={researchMode === 'chat' ? 'selected' : ''}
          aria-pressed={researchMode === 'chat'}
          onClick={() => setResearchMode('chat')}
        >
          <Sparkles size={16} /> Stock chat
        </button>
        <button
          className={researchMode === 'compare' ? 'selected' : ''}
          aria-pressed={researchMode === 'compare'}
          onClick={() => setResearchMode('compare')}
        >
          <FileText size={16} /> Compare companies
        </button>
      </div>
      <div hidden={researchMode !== 'chat'} className="studio-chat-view">
        <div className="research-company-picker">
          <div className="studio-company-identity">
            <CompanyMark symbol={chatSymbol} />
            <div>
              <span className="eyebrow">RESEARCHING</span>
              <strong>{selectedCompany?.name || chatSymbol}</strong>
              <small>
                {chatSymbol} · {selectedCompany?.exchange || 'NSE'} ·{' '}
                {selectedCompany?.sector || 'Loading company'}
              </small>
            </div>
          </div>
          <label className="field">
            Choose a company
            <select
              aria-label="Choose a company"
              value={chatSymbol}
              onChange={(e) => {
                setChatSymbol(e.target.value);
                const url = new URL(window.location.href);
                url.searchParams.set('symbol', e.target.value);
                window.history.replaceState(window.history.state, '', url);
              }}
              disabled={!companies.data}
            >
              {!companies.data && <option value={chatSymbol}>{chatSymbol}</option>}
              {companies.data?.items.map((company) => (
                <option key={company.symbol} value={company.symbol}>
                  {company.name} · {company.symbol}
                </option>
              ))}
            </select>
          </label>
          <div className="studio-price">
            <strong>{money(selectedCompany?.price)}</strong>
            <span className={(selectedCompany?.change || 0) >= 0 ? 'positive' : 'negative'}>
              {percent(selectedCompany?.change)} <small>last session</small>
            </span>
          </div>
        </div>
        {companies.error && <ErrorState message={companies.error} />}
        <div className="studio-grid">
          <ResearchStockChat key={chatSymbol} symbol={chatSymbol} />
          <aside className="studio-context" aria-label="Company context">
            <section className="studio-snapshot">
              <div className="studio-section-label">
                <span>COMPANY LENS</span>
                <span className="studio-data-pill">
                  {!selectedCompany
                    ? 'LOADING'
                    : selectedCompany.data_status === 'simulated'
                      ? 'SAMPLE DATA'
                      : 'INTERNAL DATA'}
                </span>
              </div>
              <h2>The numbers at a glance.</h2>
              <p>Context for your conversation.</p>
              <div className="studio-score">
                <span>
                  <strong>{number(selectedCompany?.score, 0)}</strong>
                  <small>/100</small>
                </span>
                <div>
                  <b>Long-term score</b>
                  <small>Relative to available sector peers</small>
                </div>
              </div>
              <div className="studio-score-track" aria-hidden="true">
                <i style={{ width: `${selectedCompany?.score || 0}%` }} />
              </div>
              <dl className="studio-facts">
                <div>
                  <dt>Trailing P/E</dt>
                  <dd>
                    {number(selectedCompany?.pe)}
                    <small> x</small>
                  </dd>
                </div>
                <div>
                  <dt>Return on equity</dt>
                  <dd>
                    {number(selectedCompany?.roe)}
                    <small> %</small>
                  </dd>
                </div>
                <div>
                  <dt>Revenue growth</dt>
                  <dd>{percent(selectedCompany?.revenue_growth)}</dd>
                </div>
                <div>
                  <dt>Available metrics</dt>
                  <dd>
                    {selectedCompany ? number(selectedCompany.coverage * 100, 0) : '—'}
                    <small> %</small>
                  </dd>
                </div>
              </dl>
              <div className="studio-chart">
                <span>RECENT AVAILABLE CLOSES</span>
                <Sparkline values={selectedCompany?.sparkline || []} height={70} stretch />
              </div>
              <p className="studio-period">
                Financial period {selectedCompany?.financial_period || 'unavailable'}
                <br />
                Price cutoff {selectedCompany?.as_of || 'checking'}
              </p>
              <Link href={`/stocks/${encodeURIComponent(chatSymbol)}`} className="studio-inspect">
                Explore company data <ArrowUpRight size={15} />
              </Link>
            </section>
          </aside>
        </div>
      </div>
      <div hidden={researchMode !== 'compare'}>
        <Panel
          title="Set your research question"
          sub="Up to four companies. Separate symbols with commas."
        >
          <form className="research-form" onSubmit={generate}>
            <label className="field">
              Company symbols
              <input
                value={symbols}
                onChange={(e) => setSymbols(e.target.value)}
                placeholder="TCS, INFY"
                required
                maxLength={100}
              />
            </label>
            <label className="field">
              What would you like to explore?
              <textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                maxLength={1000}
                rows={3}
                required
              />
            </label>
            {aiStatus.data?.enabled && researchUser?.role === 'admin' && (
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={useAi}
                  disabled={!aiStatus.data?.enabled || researchUser?.role !== 'admin'}
                  onChange={(e) => setUseAi(e.target.checked)}
                />
                Use the configured model to explain my question{' '}
                {aiStatus.data?.enabled
                  ? '(billable model request)'
                  : '(enable in owner data connections)'}
              </label>
            )}
            <div className="research-form-footer">
              <div className="suggestions">
                {['TCS, INFY', 'HDFCBANK, ICICIBANK', 'SUNPHARMA, CIPLA'].map((s) => (
                  <button
                    type="button"
                    key={s}
                    onClick={() => {
                      setSymbols(s);
                      setQuestion('Compare financial quality, valuation, coverage and risks.');
                    }}
                  >
                    {s.replace(',', ' vs')}
                  </button>
                ))}
              </div>
              <button className="btn primary" disabled={busy}>
                <Sparkles size={15} />
                {busy ? 'Retrieving evidence…' : 'Generate research'}
              </button>
            </div>
          </form>
        </Panel>
        {error && <ErrorState message={error} />} {busy && <Loading />}
        {!report && !busy && (
          <div className="research-principles">
            {[
              [
                DatabaseIcon,
                'Cited observations',
                'Every financial claim comes from a retrieved metric.',
              ],
              [
                ShieldCheck,
                'Visible uncertainty',
                'Missing data and reporting dates are part of the answer.',
              ],
              [
                FileText,
                'Research, with boundaries',
                'No personalized advice, trade calls or profit guarantees.',
              ],
            ].map(([Icon, title, desc]) => {
              const I = Icon as typeof FileText;
              return (
                <div key={String(title)}>
                  <I size={21} />
                  <h3>{String(title)}</h3>
                  <p>{String(desc)}</p>
                </div>
              );
            })}
          </div>
        )}
        {report && (
          <>
            <div className="report-meta">
              <span className="badge">REPORT · {report.report_id.slice(0, 8)}</span>
              <span>As of {report.as_of}</span>
              <span>{report.model_id}</span>
              <span className="badge amber">
                {report.risk_flags.includes('SIMULATED_DATA')
                  ? 'SYNTHETIC DATA'
                  : 'INTERNAL SOURCE DATA'}
              </span>
            </div>
            <p className="notice">{report.limitations}</p>
            {report.ai_error && (
              <p role="alert" className="notice error">
                Model answer unavailable: {report.ai_error}. The structured report below uses the
                deterministic provider.
              </p>
            )}
            {report.grounded_answer && (
              <Panel title="Your research question" sub={report.grounded_answer.model}>
                <p className="small muted">{report.grounded_answer.status.replaceAll('_', ' ')}</p>
                {report.grounded_answer.claims.map((claim, i) => (
                  <div className="prose" key={i}>
                    <p>{claim.text}</p>
                    <ul>
                      {claim.evidence_ids.map((id) => {
                        const row = report.grounded_answer?.evidence.find((v) => v.id === id);
                        return (
                          <li key={id}>
                            {row?.symbol} · {row?.metric}:{' '}
                            <strong>
                              {number(row?.value)} {row?.value == null ? row?.reason : row?.unit}
                            </strong>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                ))}
              </Panel>
            )}
            {report.sections.map((s) => (
              <Panel
                key={s.symbol}
                title={s.title}
                sub={`${s.symbol} · Research score ${number(s.score.score)}/100`}
                action={
                  <Link className="text-link" href={`/stocks/${encodeURIComponent(s.symbol)}`}>
                    Inspect company <ArrowUpRight size={14} />
                  </Link>
                }
              >
                <div className="report-content">
                  <p className="report-summary">{s.summary}</p>
                  <div className="report-columns">
                    {[
                      ['Business overview', s.business],
                      ['Fundamentals & growth', s.fundamentals],
                      ['Valuation', s.valuation],
                      ['Technical context', s.technical],
                      ['Catalysts', s.catalysts],
                      ['Contradictions & corroboration', s.contradictions],
                    ].map(([title, text]) => (
                      <div key={title}>
                        <h3>{title}</h3>
                        <p>{text}</p>
                      </div>
                    ))}
                  </div>
                  <h3>Retrieved observations</h3>
                  <div className="table-wrap">
                    <table>
                      <thead>
                        <tr>
                          <th>Metric</th>
                          <th>Value</th>
                          <th>Availability</th>
                        </tr>
                      </thead>
                      <tbody>
                        {s.observations.map((o) => (
                          <tr key={o.metric_id}>
                            <td>{o.name}</td>
                            <td>
                              <strong>
                                {number(o.value)} {o.value !== null ? o.unit : ''}
                              </strong>
                            </td>
                            <td>{o.value === null ? o.reason : 'Available source observation'}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="report-columns">
                    <div>
                      <h3>Risks and limitations</h3>
                      <ul>
                        {s.risks.map((r) => (
                          <li key={r}>{r}</li>
                        ))}
                      </ul>
                    </div>
                    <div>
                      <h3>Source citations</h3>
                      {report.sources
                        .filter((src) => s.source_ids.includes(src.observation_id))
                        .map((src) => (
                          <a
                            className="source-citation"
                            key={src.observation_id}
                            href={src.url}
                            target="_blank"
                            rel="noreferrer"
                          >
                            <FileText size={16} />
                            <span>
                              {src.source_name}
                              <small>
                                Period {src.period_end} · Published {src.published_at.slice(0, 10)}
                              </small>
                            </span>
                            <ExternalLink size={14} />
                          </a>
                        ))}
                    </div>
                  </div>
                  <details>
                    <summary>{s.missing_data.length} unavailable metrics</summary>
                    <ul className="missing-list">
                      {s.missing_data.map((m) => (
                        <li key={m}>{m}</li>
                      ))}
                    </ul>
                  </details>
                </div>
              </Panel>
            ))}
          </>
        )}
      </div>
    </div>
  );
}
function DatabaseIcon(props: { size?: number }) {
  return <FileText {...props} />;
}

export function BacktestPage() {
  const { ensureSession } = useAlpha(),
    [config, setConfig] = useState({
      symbols: 'TCS, INFY, HCLTECH',
      start: '2024-01-02',
      end: '2026-11-10',
      capital: 1000000,
      lookback: 63,
      rebalance: 'monthly',
      top_n: 2,
      max_exposure: 0.9,
      participation: 0.01,
      fee_bps: 15,
      slippage_bps: 5,
      spread_bps: 3,
    }),
    [result, setResult] = useState<Backtest | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [tab, setTab] = useState('Equity curve');
  async function execute(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await ensureSession();
      setResult(
        await api<Backtest>('/backtests', {
          ...config,
          symbols: config.symbols
            .split(',')
            .map((s) => s.trim().toUpperCase())
            .filter(Boolean),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageTitle
        eyebrow="TEST THE PROCESS"
        title="Explore an idea through time."
        description="Transparent signals, next-session fills and explicit costs. No promises about tomorrow."
        action={<span className="badge amber">SYNTHETIC RESEARCH SIMULATOR</span>}
      />
      <Panel
        title="Momentum research strategy"
        sub="Rank by trailing return at the previous close. Hold the top positive-momentum companies."
      >
        <form onSubmit={execute}>
          <div className="backtest-form">
            <label className="field wide">
              Universe symbols
              <input
                required
                value={config.symbols}
                onChange={(e) => setConfig({ ...config, symbols: e.target.value })}
              />
            </label>
            <label className="field">
              Start date
              <input
                type="date"
                min="2014-01-01"
                max="2026-10-01"
                value={config.start}
                required
                onChange={(e) => setConfig({ ...config, start: e.target.value })}
              />
            </label>
            <label className="field">
              End date
              <input
                type="date"
                max={new Date().toISOString().slice(0, 10)}
                value={config.end}
                required
                onChange={(e) => setConfig({ ...config, end: e.target.value })}
              />
            </label>
            <label className="field">
              Initial capital (INR)
              <input
                type="number"
                min="1000"
                max="1000000000"
                value={config.capital}
                onChange={(e) => setConfig({ ...config, capital: Number(e.target.value) })}
              />
            </label>
            <label className="field">
              Lookback (sessions)
              <input
                type="number"
                min="5"
                max="252"
                value={config.lookback}
                onChange={(e) => setConfig({ ...config, lookback: Number(e.target.value) })}
              />
            </label>
            <label className="field">
              Rebalance
              <select
                value={config.rebalance}
                onChange={(e) => setConfig({ ...config, rebalance: e.target.value })}
              >
                <option value="monthly">Monthly</option>
                <option value="weekly">Weekly</option>
              </select>
            </label>
            <label className="field">
              Maximum holdings
              <input
                type="number"
                min="1"
                max="12"
                value={config.top_n}
                onChange={(e) => setConfig({ ...config, top_n: Number(e.target.value) })}
              />
            </label>
          </div>
          <details className="cost-details">
            <summary>Cost, exposure and capacity assumptions</summary>
            <div className="backtest-form">
              {(
                [
                  ['fee_bps', 'Aggregate fee / tax (bps)'],
                  ['slippage_bps', 'Slippage per side (bps)'],
                  ['spread_bps', 'Full bid/ask spread (bps)'],
                  ['max_exposure', 'Maximum exposure (0–1)'],
                  ['participation', 'Prior-volume participation (0–0.1)'],
                ] as const
              ).map(([k, l]) => (
                <label key={k} className="field">
                  {l}
                  <input
                    type="number"
                    step="any"
                    min="0"
                    max={k === 'max_exposure' ? 1 : k === 'participation' ? 0.1 : 200}
                    value={config[k]}
                    onChange={(e) => setConfig({ ...config, [k]: Number(e.target.value) })}
                  />
                </label>
              ))}
            </div>
          </details>
          <div className="builder-footer">
            <span className="small muted">
              <Info size={14} />
              Fees are assumptions, not a verified statutory levy schedule.
            </span>
            <button className="btn primary" disabled={busy}>
              <Play size={14} />
              {busy ? 'Running simulation…' : 'Run backtest'}
            </button>
          </div>
        </form>
      </Panel>
      {error && <ErrorState message={error} />}
      {busy && <Loading />}
      {!result && !busy && (
        <div className="backtest-empty">
          <FlaskConical size={32} />
          <h2>An idea deserves a fair test.</h2>
          <p>
            The engine timestamps signals, respects warm-up periods, charges costs on both sides,
            and limits fills using prior-session liquidity.
          </p>
          <div>
            <span>
              <Check size={14} />
              Signal before fill
            </span>
            <span>
              <Check size={14} />
              No leverage
            </span>
            <span>
              <Check size={14} />
              Visible assumptions
            </span>
          </div>
        </div>
      )}
      {result && (
        <>
          <div className="stats-row four">
            <Stat
              label="Annualized return (CAGR)"
              value={`${number(result.metrics.cagr)}%`}
              sub="Synthetic simulation only"
            />
            <Stat
              label="Maximum drawdown"
              value={`${number(result.metrics.max_drawdown)}%`}
              sub="Peak to trough"
            />
            <Stat
              label="Sharpe ratio"
              value={number(result.metrics.sharpe)}
              sub="Risk-free assumption: 0%"
            />
            <Stat
              label="Total assumed costs"
              value={money(result.metrics.total_cost || 0, 0)}
              sub={`${result.trades.length} executed fills`}
            />
          </div>
          <Panel
            title="Simulation results"
            sub={`Run ${result.run_id.slice(0, 8)} · No predictive accuracy claim`}
            action={
              <button
                className="text-link"
                onClick={() =>
                  downloadCSV('backtest-trades.csv', [
                    ['symbol', 'signal_date', 'fill_date', 'side', 'quantity', 'price', 'cost'],
                    ...result.trades.map((t) => [
                      t.symbol,
                      t.signal_date,
                      t.fill_date,
                      t.side,
                      t.quantity,
                      t.price,
                      t.cost,
                    ]),
                  ])
                }
              >
                <Download size={14} />
                Export fills
              </button>
            }
          >
            <div className="tabs">
              {['Equity curve', 'Trade list', 'Assumptions', 'Evaluation'].map((t) => (
                <button key={t} className={t === tab ? 'active' : ''} onClick={() => setTab(t)}>
                  {t}
                </button>
              ))}
            </div>
            {tab === 'Equity curve' && (
              <>
                <div className="chart-headline">
                  <strong>{money(result.metrics.final_equity || 0, 0)}</strong>
                  <span className="chart-legend">
                    <i />
                    Strategy
                    <span className="legend-neutral" />
                    Synthetic universe
                  </span>
                </div>
                <LineChart
                  values={result.equity_curve.map((p) => p.equity)}
                  comparison={result.equity_curve.map((p) => p.benchmark)}
                  labels={result.equity_curve.map((p) => p.date)}
                  height={280}
                  currency
                />
                <div className="backtest-metrics">
                  {[
                    'absolute_return',
                    'volatility',
                    'sortino',
                    'turnover',
                    'average_exposure',
                    'benchmark_return',
                  ].map((k) => (
                    <div key={k}>
                      <small>{k.replaceAll('_', ' ')}</small>
                      <strong>{number(result.metrics[k])}</strong>
                    </div>
                  ))}
                </div>
              </>
            )}
            {tab === 'Trade list' && (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Company</th>
                      <th>Signal close</th>
                      <th>Fill open</th>
                      <th>Side</th>
                      <th>Quantity</th>
                      <th>Price</th>
                      <th>Costs</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.trades.map((t, i) => (
                      <tr key={i}>
                        <td>
                          <strong>{t.symbol}</strong>
                        </td>
                        <td>{t.signal_date}</td>
                        <td>{t.fill_date}</td>
                        <td>
                          <span className={`badge ${t.side === 'BUY' ? 'green' : ''}`}>
                            {t.side}
                          </span>
                        </td>
                        <td>{number(t.quantity, 4)}</td>
                        <td>{money(t.price)}</td>
                        <td>{money(t.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {tab === 'Assumptions' && (
              <div className="prose">
                <dl className="assumptions">
                  {Object.entries(result.assumptions).map(([k, v]) => (
                    <div key={k}>
                      <dt>{k.replaceAll('_', ' ')}</dt>
                      <dd>{String(v)}</dd>
                    </div>
                  ))}
                </dl>
                {result.warnings.map((w) => (
                  <p className="notice" key={w}>
                    {w}
                  </p>
                ))}
              </div>
            )}
            {tab === 'Evaluation' && (
              <div className="prose">
                <h3>Execution invariants</h3>
                {Object.entries(result.diagnostics).map(([k, v]) => (
                  <p key={k}>
                    {k.replaceAll('_', ' ')}: <strong>{String(v)}</strong>
                  </p>
                ))}
                <h3>Temporal separation</h3>
                {Object.entries(result.temporal_splits).map(([k, v]) => (
                  <p key={k}>
                    <strong>{k}:</strong> {Array.isArray(v) ? v.join(' to ') : v}
                  </p>
                ))}
                <p>
                  These boundaries do not constitute model fitting, calibration, walk-forward
                  validation or an out-of-sample accuracy study. The data is synthetic.
                </p>
              </div>
            )}
          </Panel>
        </>
      )}
    </>
  );
}

export function AlertsPage({ embedded = false }: { embedded?: boolean }) {
  const { user, ensureSession, notify } = useAlpha(),
    data = useQuery<{ items: Alert[] }>(user ? '/alerts' : null),
    [symbol, setSymbol] = useState('TCS'),
    [op, setOp] = useState('above'),
    [price, setPrice] = useState(3400),
    [kind, setKind] = useState('price'),
    [model, setModel] = useState('long_term'),
    [eventType, setEventType] = useState('any'),
    [busy, setBusy] = useState(false),
    all = useQuery<{ items: Stock[] }>('/instruments');
  useLinkedWorkspaceRow(data.data, 'alert-');
  async function create(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await ensureSession();
      await api('/alerts', {
        symbol,
        op,
        kind,
        model,
        ...(kind === 'price'
          ? { price }
          : kind === 'score'
            ? { score_threshold: price }
            : { event_type: eventType }),
      });
      data.reload();
      notify('Alert created and evaluated against the latest available close');
    } catch (e) {
      notify((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {!embedded && (
        <PageTitle
          eyebrow="KEEP YOUR RESEARCH IN VIEW"
          title="Alerts, on your terms."
          description="In-app price, research-score and company-event alerts. Refreshed when you open this page and when source jobs run."
        />
      )}
      <Panel
        title="Create an alert"
        sub="Alerts stay in your workspace. Source changes pause existing alerts."
      >
        <form className="inline-form" onSubmit={create}>
          <label className="field">
            Alert type
            <select
              value={kind}
              onChange={(e) => {
                setKind(e.target.value);
                setPrice(e.target.value === 'score' ? 70 : 3400);
              }}
            >
              <option value="price">Price</option>
              <option value="score">Research score</option>
              <option value="event">Company event</option>
            </select>
          </label>
          <label className="field">
            Company
            <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
              {all.data?.items.map((s) => (
                <option key={s.symbol}>{s.symbol}</option>
              ))}
            </select>
          </label>
          {kind !== 'event' && (
            <label className="field">
              Condition
              <select value={op} onChange={(e) => setOp(e.target.value)}>
                <option value="above">Above</option>
                <option value="below">Below</option>
              </select>
            </label>
          )}
          {kind !== 'event' && (
            <label className="field">
              {kind === 'score' ? 'Score threshold (0–100)' : 'Threshold (INR)'}
              <input
                type="number"
                min={kind === 'score' ? 0 : 0.01}
                max={kind === 'score' ? 100 : 100000000}
                step=".01"
                value={price}
                onChange={(e) => setPrice(Number(e.target.value))}
              />
            </label>
          )}
          {kind === 'score' && (
            <label className="field">
              Score model
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                <option value="long_term">Long term</option>
                <option value="swing">Swing</option>
              </select>
            </label>
          )}
          {kind === 'event' && (
            <label className="field">
              Event type
              <select value={eventType} onChange={(e) => setEventType(e.target.value)}>
                {['any', 'earnings', 'dividend', 'board_meeting', 'split', 'bonus', 'other'].map(
                  (v) => (
                    <option key={v} value={v}>
                      {v.replaceAll('_', ' ')}
                    </option>
                  ),
                )}
              </select>
            </label>
          )}
          <button className="btn primary" disabled={busy}>
            <Bell size={15} />
            Create alert
          </button>
        </form>
      </Panel>
      {!user ? (
        <SessionPrompt />
      ) : data.error ? (
        <ErrorState message={data.error} />
      ) : (
        <Panel title="Your alerts">
          {data.data?.items.length ? (
            <div className="alert-list">
              {data.data.items.map((a) => (
                <div key={a.id} id={`alert-${a.id}`} className="linked-workspace-row">
                  <span className="alert-icon">
                    <Bell size={18} />
                  </span>
                  <span>
                    <strong>
                      {a.symbol}{' '}
                      {a.kind === 'event'
                        ? `event: ${a.event_type}`
                        : `${a.op} ${a.kind === 'score' ? number(a.score_threshold) + ' score' : money(a.price)}`}
                    </strong>
                    <small>
                      {a.kind === 'event'
                        ? a.event_headline || 'Waiting for a new source event'
                        : a.kind === 'score'
                          ? `Observed score ${number(a.observed_value)}`
                          : `Observed close ${money(a.observed_price)}`}{' '}
                      · {a.evaluation_status || 'In-app only'}
                    </small>
                  </span>
                  <span className={`badge ${a.triggered ? 'green' : ''}`}>
                    {a.triggered ? 'Triggered' : 'Watching'}
                  </span>
                  <button
                    className="icon-btn"
                    aria-label={`Delete ${a.symbol} alert`}
                    onClick={() =>
                      api(`/resources/${a.id}`, undefined, 'DELETE')
                        .then(data.reload)
                        .catch((e) => notify(e.message))
                    }
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <Empty
              title="A quieter way to keep watch"
              description="Add a threshold above to create your first alert."
            />
          )}
        </Panel>
      )}
    </>
  );
}

export function AccountPage() {
  const { user, setUser, ensureSession, notify } = useAlpha(),
    [mode, setMode] = useState('login'),
    [form, setForm] = useState({
      email: '',
      password: '',
      name: '',
      consent: false,
      totp_code: '',
    }),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [deleteConfirm, setDeleteConfirm] = useState(false),
    ent = useQuery<Entitlements>(user ? '/entitlements' : null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      setUser(await api<User>(`/auth/${mode}`, { ...form, name: form.name || 'Researcher' }));
      notify(mode === 'login' ? 'Signed in' : 'Account created');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function logout() {
    try {
      await api('/auth/logout', {});
      setUser(null);
      notify('Signed out');
    } catch (e) {
      notify((e as Error).message);
    }
  }
  async function exportAccount() {
    try {
      const value = await api('/account/export'),
        url = URL.createObjectURL(
          new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }),
        ),
        a = document.createElement('a');
      a.href = url;
      a.download = `${BRAND.slug}-account.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      notify((e as Error).message);
    }
  }
  async function remove() {
    try {
      await api('/account', undefined, 'DELETE');
      setUser(null);
      setDeleteConfirm(false);
      notify('Account and personal records deleted');
    } catch (e) {
      notify((e as Error).message);
    }
  }
  return (
    <>
      <PageTitle
        eyebrow="YOUR WORKSPACE"
        title={user ? 'Your research, your controls.' : 'A place for your research.'}
        description="Manage your account, session, privacy and research usage."
      />
      {!user ? (
        <div className="auth-grid">
          <Panel
            title={mode === 'login' ? 'Welcome back' : 'Create your account'}
            sub="Local authentication · no email provider configured"
          >
            <div className="tabs">
              <button className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>
                Sign in
              </button>
              <button
                className={mode === 'register' ? 'active' : ''}
                onClick={() => setMode('register')}
              >
                Create account
              </button>
            </div>
            <form onSubmit={submit} className="auth-form">
              {mode === 'register' && (
                <label className="field">
                  Name
                  <input
                    autoComplete="name"
                    value={form.name}
                    maxLength={80}
                    required
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                  />
                </label>
              )}
              <label className="field">
                Email
                <input
                  type="email"
                  autoComplete="email"
                  required
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                />
              </label>
              <label className="field">
                Password
                <input
                  type="password"
                  autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                  minLength={12}
                  maxLength={128}
                  required
                  value={form.password}
                  onChange={(e) => setForm({ ...form, password: e.target.value })}
                />
                <small>At least 12 characters</small>
              </label>
              {mode === 'login' && (
                <label className="field">
                  Authenticator or recovery code (if enabled)
                  <input
                    autoComplete="one-time-code"
                    maxLength={64}
                    value={form.totp_code}
                    onChange={(e) => setForm({ ...form, totp_code: e.target.value })}
                  />
                </label>
              )}
              {mode === 'register' && (
                <label className="checkbox">
                  <input
                    type="checkbox"
                    required
                    checked={form.consent}
                    onChange={(e) => setForm({ ...form, consent: e.target.checked })}
                  />
                  I agree to the <Link href="/terms">terms</Link> and{' '}
                  <Link href="/privacy">privacy policy</Link>.
                </label>
              )}
              <button className="btn primary" disabled={busy}>
                {busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}
                <ArrowRight size={15} />
              </button>
              {error && (
                <p role="alert" className="notice error">
                  {error}
                </p>
              )}
            </form>
            <p className="small muted auth-note">
              <Link href="/forgot-password">Forgot password?</Link> ·{' '}
              <Link href="/setup">Owner setup</Link>
            </p>
          </Panel>
          <div className="auth-demo">
            <Sparkles size={30} />
            <h2>
              Explore first.
              <br />
              Decide with context.
            </h2>
            <p>
              Start an isolated demo with a sample portfolio and watchlist. All market observations
              are synthetic.
            </p>
            <button className="btn" onClick={() => ensureSession().catch((e) => notify(e.message))}>
              Start demo workspace
              <ArrowRight size={15} />
            </button>
          </div>
        </div>
      ) : (
        <>
          <div className="detail-grid">
            <Panel
              title="Account details"
              sub={user.demo ? 'Isolated demo account' : 'Local account'}
            >
              <div className="key-values">
                <div>
                  <span>Name</span>
                  <strong>{user.name}</strong>
                </div>
                <div>
                  <span>Email</span>
                  <strong>{user.email}</strong>
                </div>
                <div>
                  <span>Plan</span>
                  <strong>{user.plan}</strong>
                </div>
                <div>
                  <span>Role</span>
                  <strong>{user.role}</strong>
                </div>
                <div>
                  <span>Session</span>
                  <strong>HttpOnly · 7 days</strong>
                </div>
              </div>
              <div className="panel-actions">
                <button className="btn" onClick={logout}>
                  <LogOut size={15} />
                  Sign out
                </button>
                <Link href="/security" className="btn">
                  Account security
                </Link>
                {user.role === 'admin' && (
                  <Link href="/connections" className="btn">
                    Data connections
                  </Link>
                )}
                <Link href="/pricing" className="btn">
                  View plans
                  <ArrowUpRight size={15} />
                </Link>
              </div>
            </Panel>
            <Panel title="Research usage" sub="Daily UTC limits are enforced by the server.">
              <div className="key-values">
                {Object.entries(ent.data?.limits || {}).map(([k, v]) => (
                  <div key={k}>
                    <span>{k}</span>
                    <strong>
                      {ent.data?.usage.find((u) => u.feature === k)?.count || 0} / {v}
                    </strong>
                  </div>
                ))}
              </div>
              <p className="notice">
                Payments are not configured. Demo use never creates a paid subscription.
              </p>
            </Panel>
          </div>
          <Panel
            title="Privacy and account data"
            sub="Export or delete the data owned by this account."
          >
            <div className="privacy-actions">
              <div>
                <h3>Download your account data</h3>
                <p>
                  Includes your watchlists, transactions, research, backtests and usage records.
                </p>
              </div>
              <button className="btn" onClick={exportAccount}>
                <Download size={15} />
                Export JSON
              </button>
            </div>
            <div className="privacy-actions">
              <div>
                <h3>Delete this account</h3>
                <p>
                  Deletes personal workspace records and active sessions. Pseudonymous operational
                  audit records are retained.
                </p>
              </div>
              <button className="btn danger" onClick={() => setDeleteConfirm(true)}>
                <Trash2 size={15} />
                Delete account
              </button>
            </div>
            {deleteConfirm && (
              <div className="confirm-delete" role="alert">
                <p>This permanently deletes this account and its research records.</p>
                <button className="btn danger" onClick={remove}>
                  Delete permanently
                </button>
                <button className="btn" onClick={() => setDeleteConfirm(false)}>
                  Cancel
                </button>
              </div>
            )}
          </Panel>
        </>
      )}
    </>
  );
}

export function PricingPage() {
  const { ensureSession, notify } = useAlpha();
  return (
    <>
      <PageTitle
        eyebrow="ROOM FOR YOUR RESEARCH"
        title="Choose your research horizon."
        description="The local demo is free. Paid plans are an implementation preview; checkout is not enabled."
      />
      <div className="pricing-grid">
        {[
          {
            name: 'Free',
            label: 'A thoughtful starting point',
            price: '₹0',
            features: [
              '270-metric research registry',
              'Stock discovery and screening',
              'Private watchlist and portfolio',
              '10 research reports per day',
              '3 backtests per day',
            ],
          },
          {
            name: 'Pro',
            label: 'A wider lens for active research',
            price: 'Not available',
            features: [
              'Everything in Free',
              '100 research reports per day',
              '30 backtests per day',
              'Usage metering and plan gates',
              'Licensed feeds require separate setup',
            ],
          },
          {
            name: 'Premium',
            label: 'More room to investigate',
            price: 'Not available',
            features: [
              'Everything in Pro',
              '500 research reports per day',
              '100 backtests per day',
              'Advanced workflows planned',
              'No regulated advice included',
            ],
          },
        ].map((p, i) => (
          <section key={p.name} className={`pricing-card ${i === 1 ? 'featured' : ''}`}>
            <span className="eyebrow">{p.name}</span>
            <h2>{p.label}</h2>
            <strong className="plan-price">{p.price}</strong>
            <small>
              {i === 0
                ? 'Local demo · no payment required'
                : 'Commercial launch requires merchant setup'}
            </small>
            <button
              className={`btn ${i === 0 ? 'primary' : ''}`}
              onClick={() =>
                i === 0
                  ? ensureSession()
                      .then(() => notify('Free demo workspace ready'))
                      .catch((e) => notify(e.message))
                  : api('/billing/checkout', {}).catch((e) => notify(e.message))
              }
            >
              {i === 0 ? 'Explore the demo' : 'Checkout unavailable'}
              <ArrowRight size={15} />
            </button>
            <ul>
              {p.features.map((f) => (
                <li key={f}>
                  <Check size={15} />
                  {f}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <p className="notice">
        A subscription to analytics does not include licensed personalized investment advice. Actual
        market-data and research entitlements depend on source agreements and reviewed product
        permissions.
      </p>
    </>
  );
}

export function LegalPage({ kind }: { kind: string }) {
  return (
    <>
      <PageTitle
        eyebrow="WORKSPACE POLICIES"
        title={kind === 'privacy' ? 'Privacy and account data' : 'Terms of the research demo'}
        description="Local alpha policy · requires qualified legal review before commercial release."
      />
      <Panel>
        <div className="prose legal-prose">
          {kind === 'privacy' ? (
            <>
              <h2>Data you provide</h2>
              <p>
                Local accounts store your email, display name, password hash, consent record and
                account-owned research records. Passwords are hashed using scrypt. Session tokens
                are stored as hashes and sent in HttpOnly cookies.
              </p>
              <h2>Your controls</h2>
              <p>
                You can export account data and delete your account from Settings. Deletion removes
                your account records and sessions. Operational audit records are retained under
                pseudonymous actor identifiers. A production retention schedule and grievance
                contact must be configured before launch.
              </p>
              <h2>External services</h2>
              <p>
                No payment provider, external AI provider, broker or email delivery service is
                connected in the default demo. Future connections require disclosed purposes,
                authorization and appropriate source agreements.
              </p>
              <h2>Production review</h2>
              <p>
                Privacy notices, consent, processor agreements, retention, access controls,
                encryption, incident response and applicable Indian data obligations require
                qualified review before public use.
              </p>
            </>
          ) : (
            <>
              <h2>Research purpose</h2>
              <p>
                {BRAND.name} is an equity research alpha. All default market and financial
                observations are synthetic. Scores, reports and backtests demonstrate analytical
                methods and do not establish financial facts about an issuer.
              </p>
              <h2>Investment decisions</h2>
              <p>
                The application provides generic analytics. It does not provide personalized advice,
                buy/sell/hold calls, guaranteed returns or autonomous trade execution. Historical
                simulations do not predict future performance.
              </p>
              <h2>Sources and entitlements</h2>
              <p>
                No NSE/BSE data licence, regulatory approval or broker authorization is implied.
                Real data may only be connected under valid source agreements, with publication
                timestamps, entitlements and provenance preserved.
              </p>
              <h2>Commercial release</h2>
              <p>
                Paid checkout is disabled. Legal, market-data, security, privacy and hosting reviews
                remain release prerequisites. A verified operator contact and grievance channel must
                be configured before commercial publication.
              </p>
            </>
          )}
          <Link className="text-link" href="/account">
            Manage your account <ArrowRight size={15} />
          </Link>
        </div>
      </Panel>
    </>
  );
}
