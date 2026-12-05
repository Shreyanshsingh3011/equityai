'use client';
import { useRef, useState } from 'react';
import Link from 'next/link';
import {
  ShieldCheck,
  ArrowUpRight,
  RefreshCw,
  Download,
  SlidersHorizontal,
  FlaskConical,
  Check,
  ArrowRight,
} from 'lucide-react';
import { api, money, number, percent } from '@/lib/api';
import type {
  PortfolioReview,
  PortfolioLimits,
  SavedScenario,
  StressPreview,
} from '@/lib/review-types';
import ScenarioLibrary from './scenario-library';
import {
  useAlpha,
  useQuery,
  Loading,
  ErrorState,
  PageTitle,
  Panel,
  Stat,
  CompanyMark,
  Empty,
} from './shared';

const fields = [
  { key: 'position_limit_pct', label: 'One company' },
  { key: 'sector_limit_pct', label: 'One sector' },
  { key: 'top_three_limit_pct', label: 'Three largest positions' },
] as const;
type Draft = {
  revision: number;
  position_limit_pct: string;
  sector_limit_pct: string;
  top_three_limit_pct: string;
};
type PinnedScenario = { slot: number; scenario: StressPreview };
const scenarioSlots = [1, 2, 3];

function assumptionKey(scenario: StressPreview) {
  const { market_shock_pct, sector_shocks } = scenario.assumptions;
  return JSON.stringify([market_shock_pct, Object.entries(sector_shocks).sort()]);
}
function draft(limits: PortfolioLimits): Draft {
  return {
    revision: limits.revision,
    position_limit_pct: limits.position_limit_pct?.toString() || '',
    sector_limit_pct: limits.sector_limit_pct?.toString() || '',
    top_three_limit_pct: limits.top_three_limit_pct?.toString() || '',
  };
}
export default function PortfolioReviewPage() {
  const { user } = useAlpha();
  return <PortfolioReviewWorkspace key={user?.id ?? 'guest'} />;
}

function PortfolioReviewWorkspace() {
  const { user, sessionReady, ensureSession, notify, marketMode } = useAlpha();
  const data = useQuery<PortfolioReview>(user ? '/portfolio-review' : null);
  const library = useQuery<{ items: SavedScenario[]; limit: number }>(
    user ? '/portfolio-review/scenarios' : null,
  );
  const marketMoveInput = useRef<HTMLInputElement>(null);
  const [limits, setLimits] = useState<Draft | null>(null),
    [pending, setPending] = useState<'limits' | 'stress' | null>(null),
    [error, setError] = useState('');
  const busy = pending !== null;
  const [move, setMove] = useState('0'),
    [sector, setSector] = useState(''),
    [sectorMove, setSectorMove] = useState('0');
  const [additional, setAdditional] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<StressPreview | null>(null);
  const [pinned, setPinned] = useState<PinnedScenario[]>([]);
  const report = data.data;
  const activePreview =
    report && preview?.portfolio_fingerprint === report.portfolio_fingerprint ? preview : null;
  const currentPins = report
    ? pinned.filter(
        ({ scenario }) => scenario.portfolio_fingerprint === report.portfolio_fingerprint,
      )
    : [];
  const pinsExpired = pinned.length > 0 && currentPins.length === 0;
  const previewPinned =
    activePreview &&
    currentPins.some(({ scenario }) => assumptionKey(scenario) === assumptionKey(activePreview));
  function pinPreview() {
    if (!activePreview || previewPinned) return;
    const slot = scenarioSlots.find((value) => currentPins.every((pin) => pin.slot !== value));
    if (slot === undefined) return;
    setPinned([...currentPins, { slot, scenario: activePreview }]);
  }
  const availableSectors =
    report?.sectors.filter((s) => s.sector !== sector && !(s.sector in additional)) || [];
  const visibleOverrides = report?.sectors.filter((s) => s.sector in additional) || [];
  function loadScenario(item: SavedScenario) {
    if (!report || busy) return;
    const available = report.sectors.flatMap(({ sector: name }) =>
      Object.hasOwn(item.sector_shocks, name)
        ? [[name, String(item.sector_shocks[name])] as const]
        : [],
    );
    const [first, ...rest] = available;
    setMove(String(item.market_shock_pct));
    setSector(first?.[0] ?? '');
    setSectorMove(first?.[1] ?? '0');
    setAdditional(Object.fromEntries(rest));
    setPreview(null);
    setError('');
    marketMoveInput.current?.focus();
    const omitted = Object.keys(item.sector_shocks).length - available.length;
    notify(
      omitted
        ? `Loaded available moves from “${item.name}”. ${omitted} sector overrides have no matching holdings.`
        : `Loaded “${item.name}”. Select Preview scenario to run it.`,
    );
  }
  async function saveLimits(e: React.FormEvent) {
    e.preventDefault();
    if (!report || busy) return;
    setPending('limits');
    setError('');
    try {
      const value = limits || draft(report.limits);
      const numbers = Object.fromEntries(
        fields.map(({ key }) => {
          if (value[key].trim() === '') return [key, null];
          const number = Number(value[key]);
          if (!Number.isFinite(number) || number < 0 || number > 100)
            throw Error('Enter a limit between 0 and 100, or leave it blank.');
          return [key, number];
        }),
      );
      const saved = await api<PortfolioLimits>(
        '/portfolio-review/limits',
        { revision: value.revision, ...numbers },
        'PUT',
      );
      setLimits(draft(saved));
      data.reload();
      notify('Your portfolio limits are saved');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(null);
    }
  }
  async function stress(e: React.FormEvent) {
    e.preventDefault();
    if (!report || busy) return;
    setPending('stress');
    setError('');
    setPreview(null);
    try {
      function parseMove(value: string) {
        const parsed = Number(value);
        if (!value.trim() || !Number.isFinite(parsed) || parsed < -100 || parsed > 500)
          throw Error('Enter a hypothetical move between −100% and +500%.');
        return parsed;
      }
      const sectorShocks = Object.fromEntries(
        visibleOverrides.map(({ sector: name }) => [name, parseMove(additional[name])]),
      );
      if (report.sectors.some((s) => s.sector === sector))
        sectorShocks[sector] = parseMove(sectorMove);
      setPreview(
        await api<StressPreview>('/portfolio-review/stress', {
          portfolio_fingerprint: report.portfolio_fingerprint,
          market_shock_pct: parseMove(move),
          sector_shocks: sectorShocks,
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setPending(null);
    }
  }
  function exportReview() {
    if (!report) return;
    const url = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            {
              review: report,
              scenario: activePreview,
              comparison: currentPins.map(({ slot, scenario }) => ({
                label: `Scenario ${slot}`,
                scenario,
              })),
              exported_at: new Date().toISOString(),
            },
            null,
            2,
          ),
        ],
        { type: 'application/json' },
      ),
    );
    const link = document.createElement('a');
    link.href = url;
    link.download = 'equityai-portfolio-review.json';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  if (!sessionReady) return <Loading />;
  return (
    <div className="portfolio-lab">
      <PageTitle
        eyebrow="PERSPECTIVE BEFORE ACTION"
        title="See the risk in your mix."
        description="Understand your exposure, set your own boundaries, and explore hypothetical moves."
        action={
          <>
            <Link className="btn" href="/portfolio">
              Manage holdings <ArrowUpRight size={14} />
            </Link>
            <button className="btn" onClick={exportReview} disabled={!report}>
              <Download size={14} />
              Export review
            </button>
          </>
        }
      />
      {!user ? (
        <Empty
          title="Your portfolio stays private."
          description="Sign in to review your holdings, or explore the sample workspace."
          action={
            <>
              <Link className="btn primary" href="/account">
                Sign in
              </Link>
              {marketMode === 'demo' && (
                <button
                  className="btn"
                  onClick={async () => {
                    try {
                      await ensureSession();
                    } catch (e) {
                      setError((e as Error).message);
                    }
                  }}
                >
                  Try sample holdings
                </button>
              )}
            </>
          }
        />
      ) : data.loading ? (
        <Loading />
      ) : data.error ? (
        <ErrorState message={data.error} retry={data.reload} />
      ) : (
        report && (
          <>
            <div className="review-source">
              <span className="studio-data-pill">
                {report.data_status === 'simulated' ? 'SAMPLE DATA' : 'INTERNAL DATA'}
              </span>
              <span>Calculation cutoff {report.as_of} · available closing prices</span>
              <button
                className="text-link"
                disabled={busy}
                onClick={() => {
                  setPreview(null);
                  data.reload();
                }}
              >
                <RefreshCw size={13} />
                Refresh review
              </button>
            </div>
            <div className="stats-row four">
              <Stat
                label="Marked portfolio value"
                value={money(report.nav, 0)}
                sub="Your manual transaction ledger"
              />
              <Stat
                label="Largest company"
                value={
                  report.largest_position_pct == null
                    ? '—'
                    : `${number(report.largest_position_pct, 1)}%`
                }
                sub={`${report.holding_count} open positions`}
              />
              <Stat
                label="Three largest positions"
                value={report.top_three_pct == null ? '—' : `${number(report.top_three_pct, 1)}%`}
                sub="Share of the marked portfolio"
              />
              <Stat
                label="Effective equal positions"
                value={number(report.effective_positions, 1)}
                sub="1 / concentration HHI"
              />
            </div>
            {report.breaches.length > 0 && (
              <section className="review-breaches" aria-label="Portfolio limits to review">
                <div>
                  <ShieldCheck size={20} />
                  <h2>{report.breaches.length} concentration checks need a look</h2>
                  <Link href="/reviews">
                    Review centre <ArrowRight size={14} />
                  </Link>
                </div>
                {report.breaches.map((b, i) => (
                  <p key={`${b.kind}:${b.name}:${i}`}>
                    <strong>{b.name}</strong>
                    <span>{number(b.observed_pct, 1)}% exposure</span>
                    <span>Your limit: {number(b.limit_pct, 1)}%</span>
                  </p>
                ))}
              </section>
            )}
            {!report.positions.length ? (
              <Empty
                title="Add holdings to see the whole picture."
                description="Import your transactions or add a manual purchase. This page never places an order."
                action={
                  <Link className="btn primary" href="/portfolio">
                    Add holdings <ArrowUpRight size={14} />
                  </Link>
                }
              />
            ) : (
              <div className="exposure-grid">
                <Panel title="Company exposure" sub="Current value divided by total marked value.">
                  <div className="exposure-list">
                    {report.positions.map((p) => (
                      <Link
                        href={`/research?symbol=${encodeURIComponent(p.symbol)}`}
                        key={p.symbol}
                      >
                        <CompanyMark symbol={p.symbol} />
                        <div>
                          <strong>
                            {p.symbol}
                            <small>{p.name}</small>
                          </strong>
                          <span className="exposure-track">
                            <i style={{ width: `${p.weight_pct}%` }} />
                          </span>
                        </div>
                        <span>
                          <strong>{number(p.weight_pct, 1)}%</strong>
                          <small>{money(p.value, 0)}</small>
                        </span>
                      </Link>
                    ))}
                  </div>
                </Panel>
                <Panel title="Sector exposure" sub="Sector grouping does not measure correlation.">
                  <div className="sector-exposure-list">
                    {report.sectors.map((s) => (
                      <div key={s.sector}>
                        <div>
                          <strong>{s.sector}</strong>
                          <span>{number(s.weight_pct, 1)}%</span>
                        </div>
                        <span className="exposure-track">
                          <i style={{ width: `${s.weight_pct}%` }} />
                        </span>
                      </div>
                    ))}
                  </div>
                  <p className="review-small-note">
                    A higher number of holdings does not guarantee diversification. These measures
                    describe allocation only.
                  </p>
                </Panel>
              </div>
            )}
            <div className="lab-controls">
              <Panel
                title="Your concentration limits"
                sub="Optional settings you choose. Blank fields leave a check off."
                action={<SlidersHorizontal size={18} />}
              >
                <form className="limit-form" onSubmit={saveLimits}>
                  {fields.map(({ key, label }) => (
                    <label className="field" key={key}>
                      {label} · maximum %
                      <input
                        aria-label={`${label} maximum percent`}
                        type="number"
                        min={0}
                        max={100}
                        step="0.1"
                        placeholder="Not set"
                        disabled={busy}
                        value={(limits || draft(report.limits))[key]}
                        onChange={(e) =>
                          setLimits({ ...(limits || draft(report.limits)), [key]: e.target.value })
                        }
                      />
                    </label>
                  ))}
                  <p>
                    No default allocation is recommended. These limits help you review your own
                    decisions.
                  </p>
                  <div>
                    <button className="btn primary" disabled={busy}>
                      <Check size={14} />
                      {pending === 'limits' ? 'Saving…' : 'Save my limits'}
                    </button>
                    <button
                      className="btn"
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setLimits(null);
                        data.reload();
                        setError('');
                      }}
                    >
                      Reload saved limits
                    </button>
                  </div>
                </form>
              </Panel>
              <Panel
                title="What if prices moved?"
                sub="A sensitivity preview with fixed quantities. Your holdings stay unchanged."
                action={<FlaskConical size={19} />}
              >
                <form className="stress-form" onSubmit={stress}>
                  <label className="field">
                    Market move · %
                    <input
                      type="number"
                      aria-label="Hypothetical market move percent"
                      ref={marketMoveInput}
                      min={-100}
                      max={500}
                      step="any"
                      required
                      value={move}
                      disabled={busy}
                      onChange={(e) => {
                        setMove(e.target.value);
                        setPreview(null);
                      }}
                    />
                  </label>
                  <label className="field">
                    Sector override · optional
                    <select
                      aria-label="Scenario sector override"
                      value={report.sectors.some((s) => s.sector === sector) ? sector : ''}
                      disabled={busy}
                      onChange={(e) => {
                        setSector(e.target.value);
                        setPreview(null);
                      }}
                    >
                      <option value="">
                        {visibleOverrides.length
                          ? 'No override in this row'
                          : 'Use the market move for all sectors'}
                      </option>
                      {report.sectors.map((s) => (
                        <option key={s.sector} value={s.sector} disabled={s.sector in additional}>
                          {s.sector}
                        </option>
                      ))}
                    </select>
                  </label>
                  {report.sectors.some((s) => s.sector === sector) && (
                    <label className="field">
                      {sector} move · %
                      <input
                        aria-label="Hypothetical sector move percent"
                        type="number"
                        min={-100}
                        max={500}
                        step="any"
                        required
                        disabled={busy}
                        value={sectorMove}
                        onChange={(e) => {
                          setSectorMove(e.target.value);
                          setPreview(null);
                        }}
                      />
                    </label>
                  )}
                  {visibleOverrides.map(({ sector: name }) => (
                    <div className="stress-extra" key={name}>
                      <label className="field">
                        {name} move · %
                        <input
                          aria-label={name + ' hypothetical move percent'}
                          type="number"
                          min={-100}
                          max={500}
                          step="any"
                          required
                          disabled={busy}
                          value={additional[name]}
                          onChange={(e) => {
                            setAdditional({ ...additional, [name]: e.target.value });
                            setPreview(null);
                          }}
                        />
                      </label>
                      <button
                        className="btn"
                        type="button"
                        disabled={busy}
                        onClick={() => {
                          const next = { ...additional };
                          delete next[name];
                          setAdditional(next);
                          setPreview(null);
                        }}
                      >
                        Remove {name}
                      </button>
                    </div>
                  ))}
                  {sector && availableSectors.length > 0 && (
                    <label className="field">
                      Add a sector override
                      <select
                        aria-label="Add sector override"
                        value=""
                        disabled={busy}
                        onChange={(e) => {
                          if (!e.target.value) return;
                          setAdditional({ ...additional, [e.target.value]: move });
                          setPreview(null);
                        }}
                      >
                        <option value="">Choose another sector</option>
                        {availableSectors.map((s) => (
                          <option key={s.sector} value={s.sector}>
                            {s.sector}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <p>
                    Sectors with overrides use their own move. All other sectors use the market
                    move.
                  </p>
                  <button className="btn primary" disabled={busy || !report.positions.length}>
                    <FlaskConical size={15} />
                    {pending === 'stress' ? 'Preparing preview…' : 'Preview scenario'}
                  </button>
                </form>
              </Panel>
            </div>
            {activePreview && (
              <Panel
                title="Hypothetical scenario"
                sub="Calculated from your selected moves and the unchanged quantities."
                className="stress-results"
                action={
                  <button
                    className="btn"
                    type="button"
                    disabled={!!previewPinned || currentPins.length === scenarioSlots.length}
                    onClick={pinPreview}
                  >
                    {previewPinned
                      ? 'Scenario pinned'
                      : currentPins.length === scenarioSlots.length
                        ? 'Comparison full'
                        : 'Pin for comparison'}
                  </button>
                }
              >
                <div className="stats-row">
                  <Stat
                    label="Current marked value"
                    value={money(activePreview.current_value, 0)}
                  />
                  <Stat
                    label="Hypothetical value"
                    value={money(activePreview.projected_value, 0)}
                  />
                  <Stat
                    label="Hypothetical change"
                    value={money(activePreview.change, 0)}
                    sub={percent(activePreview.change_pct)}
                    positive={activePreview.change >= 0}
                  />
                </div>
                <SectorEffects preview={activePreview} />
                <div
                  className="table-wrap"
                  tabIndex={0}
                  role="region"
                  aria-label="Hypothetical position results"
                >
                  <table>
                    <caption className="sr-only">
                      Hypothetical sensitivity for each held company
                    </caption>
                    <thead>
                      <tr>
                        <th>Company</th>
                        <th>Assumed move</th>
                        <th>Current value</th>
                        <th>Hypothetical value</th>
                        <th>Change</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activePreview.positions.map((p) => (
                        <tr key={p.symbol}>
                          <th scope="row">{p.symbol}</th>
                          <td>{percent(p.shock_pct)}</td>
                          <td>{money(p.value)}</td>
                          <td>{money(p.projected_value)}</td>
                          <td>{money(p.change)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {activePreview.limitations.map((s) => (
                  <p className="review-small-note" key={s}>
                    {s}
                  </p>
                ))}
              </Panel>
            )}
            {pinsExpired && (
              <p className="notice" role="status">
                Holdings or prices changed. Run and pin new scenarios to compare the current
                portfolio.
              </p>
            )}
            {currentPins.length > 0 && (
              <ScenarioComparison
                pins={currentPins}
                onRemove={(slot) => setPinned(currentPins.filter((pin) => pin.slot !== slot))}
              />
            )}
            <ScenarioLibrary
              library={library.data}
              loading={library.loading}
              error={library.error}
              reload={library.reload}
              preview={activePreview}
              sectors={report.sectors.map((item) => item.sector)}
              busy={busy}
              onLoad={loadScenario}
            />
            <details className="review-method">
              <summary>Prices, formulas and source snapshot</summary>
              <p>
                Weight = position value / portfolio value. HHI = sum of squared portfolio weights.
                Effective equal positions = 1 / HHI. Scenario value = sum of each position value ×
                (1 + its assumed move / 100).
              </p>
              <ul>
                {report.positions.map((p) => (
                  <li key={p.symbol}>
                    {p.symbol}: {number(p.quantity, 4)} units × {money(p.price)} · close{' '}
                    {p.price_date}
                  </li>
                ))}
              </ul>
              <p>
                Source version: <code>{report.dataset_version}</code>. Snapshot:{' '}
                <code>{report.portfolio_fingerprint}</code>.
              </p>
              {report.limitations.map((s) => (
                <p key={s}>{s}</p>
              ))}
            </details>
            <p className="workspace-risk">{report.disclaimer}</p>
          </>
        )
      )}
      {error && (
        <p role="alert" className="review-error">
          {error}
        </p>
      )}
    </div>
  );
}

function ScenarioComparison({
  pins,
  onRemove,
}: {
  pins: PinnedScenario[];
  onRemove: (slot: number) => void;
}) {
  const baseline = pins[0];
  const sectors = baseline.scenario.sector_effects;
  const sectorMaps = pins.map(
    ({ scenario }) => new Map(scenario.sector_effects.map((row) => [row.sector, row])),
  );
  const summaryRows = [
    {
      label: 'Market move',
      display: (scenario: StressPreview) => percent(scenario.assumptions.market_shock_pct),
    },
    {
      label: 'Hypothetical value',
      display: (scenario: StressPreview) => money(scenario.projected_value),
    },
    {
      label: 'Change from current',
      display: (scenario: StressPreview) =>
        `${money(scenario.change)} (${percent(scenario.change_pct)})`,
    },
    {
      label: 'Difference from Scenario ' + baseline.slot,
      display: (scenario: StressPreview) =>
        money(scenario.projected_value - baseline.scenario.projected_value),
    },
    {
      label: 'Value with market move alone',
      display: (scenario: StressPreview) => money(scenario.market_only_value),
    },
    {
      label: 'Effect of sector overrides',
      display: (scenario: StressPreview) => money(scenario.override_effect),
    },
  ];
  return (
    <Panel
      title="Compare pinned scenarios"
      sub="Up to three scenarios use the same holdings and price snapshot. Pins are kept while this page is open."
      className="stress-comparison"
    >
      <div
        className="table-wrap"
        tabIndex={0}
        role="region"
        aria-label="Pinned portfolio scenario comparison"
      >
        <table>
          <caption className="sr-only">
            Assumptions, portfolio outcomes and sector contributions by scenario
          </caption>
          <thead>
            <tr>
              <th scope="col">Measure</th>
              {pins.map(({ slot }) => (
                <th scope="col" key={slot}>
                  Scenario {slot}
                  <button
                    className="btn"
                    type="button"
                    aria-label={`Remove scenario ${slot}`}
                    onClick={() => onRemove(slot)}
                  >
                    Remove
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {summaryRows.map(({ label, display }) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                {pins.map(({ slot, scenario }) => (
                  <td key={slot}>{display(scenario)}</td>
                ))}
              </tr>
            ))}
          </tbody>
          <tbody>
            <tr>
              <th scope="colgroup" colSpan={pins.length + 1}>
                Sector moves and contributions
              </th>
            </tr>
            {sectors.map(({ sector }) => (
              <tr key={sector}>
                <th scope="row">{sector}</th>
                {pins.map(({ slot }, i) => {
                  const row = sectorMaps[i].get(sector);
                  return (
                    <td key={slot}>
                      {row && (
                        <>
                          <strong>{money(row.change)}</strong>
                          <span>
                            {percent(row.shock_pct)}{' '}
                            {row.is_override ? 'sector move' : 'market move'}
                          </span>
                        </>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pins.length === 1 && (
        <p className="review-small-note">
          Preview a different set of moves and pin it to compare outcomes.
        </p>
      )}
    </Panel>
  );
}

function SectorEffects({ preview }: { preview: StressPreview }) {
  const largest = Math.max(0, ...preview.sector_effects.map((row) => Math.abs(row.change)));
  return (
    <section className="stress-attribution" aria-label="Sector impact breakdown">
      <header>
        <h3>Sector impact</h3>
        <p>
          Market move alone <strong>{money(preview.market_only_value)}</strong> · Effect of
          overrides <strong>{money(preview.override_effect)}</strong>
        </p>
      </header>
      <ul>
        {[...preview.sector_effects]
          .sort((a, b) => Math.abs(b.change) - Math.abs(a.change))
          .map((row) => (
            <li key={row.sector}>
              <div className="stress-sector-label">
                <strong>{row.sector}</strong>
                <span>
                  {number(row.weight_pct)}% of portfolio · {percent(row.shock_pct)}{' '}
                  {row.is_override ? 'sector move' : 'market move'}
                </span>
              </div>
              <div className="stress-sector-impact">
                <div className="stress-impact-track" aria-hidden="true">
                  <i
                    className={row.change < 0 ? 'loss' : 'gain'}
                    style={{ width: (largest ? (Math.abs(row.change) / largest) * 50 : 0) + '%' }}
                  />
                </div>
                <strong>{money(row.change)}</strong>
              </div>
              {row.is_override && (
                <p>
                  {money(row.override_effect)} from this override compared with the market move.
                </p>
              )}
            </li>
          ))}
      </ul>
    </section>
  );
}
