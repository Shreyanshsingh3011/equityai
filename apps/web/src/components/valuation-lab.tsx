'use client';
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { Calculator, Download, FlaskConical, Save } from 'lucide-react';
import { api, number } from '@/lib/api';
import type { Stock } from '@/lib/types';
import { useAlpha, useQuery, PageTitle, Panel, Loading, Empty, ErrorState } from './shared';
type Inputs = {
  symbol: string;
  title: string;
  valuation_on: string;
  currency: string;
  annual_fcfe_millions: string;
  diluted_shares_millions: string;
  growth_pct: string;
  cost_of_equity_pct: string;
  terminal_growth_pct: string;
  years: number;
  reference_price: string | null;
  basis_note: string;
  acknowledged: boolean;
};
type Result = {
  policy_version: string;
  assumptions: Inputs;
  base: {
    equity_value_millions: string;
    value_per_share: string;
    terminal_share_pct: string;
    schedule: { year: number; equity_cash_flow_millions: string; present_value_millions: string }[];
  };
  sensitivity: {
    cost_of_equity_pct: string;
    cells: { growth_pct: string; value_per_share: string | null; reason: string | null }[];
  }[];
  reverse_dcf: {
    status: string;
    implied_growth_pct?: string;
    matched_value_per_share?: string;
    absolute_price_residual?: string;
    reason?: string;
    notice?: string;
  };
  formula: string;
  units: string;
  limitations: string[];
  methodology_sources: string[];
  notice: string;
  disclaimer: string;
  evidence_hash: string;
};
type Model = { id: string; title: string; created_at: string; result: Result };
const pretty = (v: string | number | undefined, d = 2) =>
  v === undefined ? '—' : number(Number(v), d);
const blank: Omit<Inputs, 'symbol'> = {
  title: '',
  valuation_on: '',
  currency: 'INR',
  annual_fcfe_millions: '',
  diluted_shares_millions: '',
  growth_pct: '',
  cost_of_equity_pct: '',
  terminal_growth_pct: '',
  years: 5,
  reference_price: null,
  basis_note: '',
  acknowledged: false,
};
export default function ValuationLab() {
  const { user, sessionReady, ensureSession } = useAlpha();
  const [symbol, setSymbol] = useState('TCS'),
    [error, setError] = useState('');
  const companies = useQuery<{ items: Stock[] }>('/instruments?limit=100');
  useEffect(() => {
    const s = new URLSearchParams(window.location.search).get('symbol');
    if (s) setSymbol(s);
  }, []);
  if (!sessionReady) return <Loading />;
  return (
    <div className="global-research">
      <PageTitle
        eyebrow="MAKE THE ASSUMPTIONS VISIBLE"
        title="What would this valuation require?"
        description="Explore an equity cash-flow model, inspect sensitivity and solve the growth implied by a price you enter."
      />
      <label className="field earnings-company">
        Research company
        <select
          aria-label="Research company"
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
        >
          {companies.data?.items.map((s) => (
            <option key={s.symbol} value={s.symbol}>
              {s.symbol} · {s.name}
            </option>
          ))}
        </select>
      </label>
      {!user ? (
        <Empty
          title="Your valuation assumptions stay private."
          description="Sign in to calculate scenarios and save your own model snapshots. No live quote or analyst forecast is supplied."
          action={
            <>
              <Link className="btn primary" href="/account">
                Sign in
              </Link>
              <button
                className="btn"
                onClick={() => ensureSession().catch((e) => setError(e.message))}
              >
                Try a private workspace
              </button>
            </>
          }
        />
      ) : (
        <PrivateValuation key={user.id + ':' + symbol} symbol={symbol} />
      )}{' '}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
function PrivateValuation({ symbol }: { symbol: string }) {
  const { notify } = useAlpha(),
    saved = useQuery<{ items: Model[] }>(
      '/valuation-lab/models?symbol=' + encodeURIComponent(symbol),
    );
  const [form, setForm] = useState<Inputs>({ ...blank, symbol }),
    [result, setResult] = useState<Result | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [requestId, setRequestId] = useState(() => crypto.randomUUID()),
    [compare, setCompare] = useState(''),
    [remove, setRemove] = useState('');
  const inputsRevision = useRef(0);
  function update<K extends keyof Inputs>(key: K, value: Inputs[K]) {
    inputsRevision.current++;
    setForm((v) => ({ ...v, [key]: value }));
    setResult(null);
    setError('');
    setRequestId(crypto.randomUUID());
  }
  async function action(work: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  function load(value: Inputs) {
    inputsRevision.current++;
    setForm({ ...value, symbol });
    setResult(null);
    setRequestId(crypto.randomUUID());
    setError('');
  }
  const comparison = saved.data?.items.find((v) => v.id === compare);
  return (
    <>
      <div className="pilot-hero">
        <div>
          <span className="eyebrow">ASSUMPTIONS, NOT A FORECAST</span>
          <h2>A range of outcomes. An explicit model.</h2>
          <p>
            Cash flows to equity are discounted at your cost of equity. Every input is supplied by
            you. We never substitute operating cash flow for equity cash flow or fetch a market
            price.
          </p>
        </div>
        <Calculator size={36} aria-hidden="true" />
      </div>
      <p className="notice">
        Positive starting free cash flow to equity only. This simplified model assumes constant
        financing and share count. It is unsuitable without a defensible cash-flow basis. Shared
        stock scores and holdings stay separate.
      </p>
      {error && (
        <p role="alert" className="notice">
          {error}
        </p>
      )}
      <Panel
        title="Your model assumptions"
        sub="Cash flow in currency millions; diluted shares in millions. The result is in currency per share."
      >
        <form
          className="earnings-body"
          onSubmit={(e) => {
            e.preventDefault();
            action(async () => {
              const revision = inputsRevision.current;
              try {
                const calculated = await api<Result>('/valuation-lab/calculate', form);
                if (revision === inputsRevision.current) setResult(calculated);
              } catch (error) {
                if (revision === inputsRevision.current) throw error;
              }
            });
          }}
        >
          <div className="earnings-actions">
            <Link className="text-link" href={'/earnings?symbol=' + encodeURIComponent(symbol)}>
              Inspect reviewed financial evidence ↗
            </Link>
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() =>
                load({
                  symbol,
                  title: 'Illustrative equity scenario',
                  valuation_on: new Intl.DateTimeFormat('en-CA', {
                    timeZone: 'Asia/Kolkata',
                    year: 'numeric',
                    month: '2-digit',
                    day: '2-digit',
                  }).format(new Date()),
                  currency: 'INR',
                  annual_fcfe_millions: '100',
                  diluted_shares_millions: '20',
                  growth_pct: '8',
                  cost_of_equity_pct: '12',
                  terminal_growth_pct: '3',
                  years: 5,
                  reference_price: '70',
                  basis_note:
                    'Invented exercise inputs only. These are not reported company figures or a stock-price forecast.',
                  acknowledged: false,
                })
              }
            >
              <FlaskConical size={14} />
              Load illustrative inputs
            </button>
          </div>
          <div className="earnings-form-grid">
            <label className="field">
              Model name
              <input
                required
                minLength={3}
                maxLength={100}
                value={form.title}
                onChange={(e) => update('title', e.target.value)}
              />
            </label>
            <label className="field">
              Valuation date
              <input
                required
                type="date"
                value={form.valuation_on}
                onChange={(e) => update('valuation_on', e.target.value)}
              />
            </label>
            <label className="field">
              Model currency
              <select
                aria-label="Model currency"
                value={form.currency}
                onChange={(e) => update('currency', e.target.value)}
              >
                <option>INR</option>
                <option>USD</option>
              </select>
            </label>
            <label className="field">
              Annual free cash flow to equity · millions
              <input
                required
                inputMode="decimal"
                value={form.annual_fcfe_millions}
                onChange={(e) => update('annual_fcfe_millions', e.target.value)}
                placeholder="Cash available to equity, not CFO"
              />
            </label>
            <label className="field">
              Diluted shares · millions
              <input
                required
                inputMode="decimal"
                value={form.diluted_shares_millions}
                onChange={(e) => update('diluted_shares_millions', e.target.value)}
              />
            </label>
            <label className="field">
              Forecast growth · % per year
              <input
                required
                inputMode="decimal"
                value={form.growth_pct}
                onChange={(e) => update('growth_pct', e.target.value)}
              />
            </label>
            <label className="field">
              Cost of equity · % per year
              <input
                required
                inputMode="decimal"
                value={form.cost_of_equity_pct}
                onChange={(e) => update('cost_of_equity_pct', e.target.value)}
              />
            </label>
            <label className="field">
              Terminal growth · % per year
              <input
                required
                inputMode="decimal"
                value={form.terminal_growth_pct}
                onChange={(e) => update('terminal_growth_pct', e.target.value)}
              />
            </label>
            <label className="field">
              Forecast horizon
              <select
                aria-label="Forecast horizon"
                value={form.years}
                onChange={(e) => update('years', Number(e.target.value))}
              >
                <option value={5}>5 years</option>
                <option value={10}>10 years</option>
              </select>
            </label>
            <label className="field">
              Optional reference price · per share
              <input
                inputMode="decimal"
                value={form.reference_price || ''}
                onChange={(e) => update('reference_price', e.target.value || null)}
                placeholder="User-entered, not a live quote"
              />
            </label>
          </div>
          <label className="field">
            Basis for your assumptions
            <textarea
              required
              minLength={12}
              maxLength={1500}
              value={form.basis_note}
              onChange={(e) => update('basis_note', e.target.value)}
              placeholder="Describe the FCFE definition, period, financing assumptions, share count and basis for the rates."
            />
          </label>
          <label className="earnings-confirm">
            <input
              required
              type="checkbox"
              checked={form.acknowledged}
              onChange={(e) => update('acknowledged', e.target.checked)}
            />
            I understand these are my assumptions. FCFE is not operating cash flow, and the discount
            rate is cost of equity.
          </label>
          <div className="earnings-actions">
            <button className="btn primary" disabled={busy || !form.acknowledged}>
              Calculate equity scenario
            </button>
            <span className="small muted">Editing any assumption clears the previous result.</span>
          </div>
        </form>
      </Panel>
      {result && (
        <>
          <div className="global-model-summary">
            <div>
              <span>Modelled value per share</span>
              <strong>
                {result.assumptions.currency} {pretty(result.base.value_per_share)}
              </strong>
              <small>Hypothetical equity value</small>
            </div>
            <div>
              <span>Value from terminal period</span>
              <strong>{pretty(result.base.terminal_share_pct)}%</strong>
              <small>Inspect sensitivity to distant assumptions</small>
            </div>
            <div>
              <span>Implied annual FCFE growth</span>
              <strong>
                {result.reverse_dcf.status === 'solved'
                  ? pretty(result.reverse_dcf.implied_growth_pct, 3) + '%'
                  : 'Unavailable'}
              </strong>
              <small>
                {result.reverse_dcf.status === 'solved'
                  ? 'Other assumptions held fixed'
                  : result.reverse_dcf.status === 'not_requested'
                    ? 'Enter a reference price to solve'
                    : 'Outside the supported model range'}
              </small>
            </div>
          </div>
          <Panel
            title="How sensitive is the result?"
            sub="Each cell changes forecast growth and cost of equity. Terminal growth and all other assumptions are held fixed."
          >
            <div
              className="table-wrap"
              role="region"
              aria-label="Scrollable valuation sensitivity"
              tabIndex={0}
            >
              <table>
                <caption className="sr-only">Model value per share sensitivity</caption>
                <thead>
                  <tr>
                    <th scope="col">Cost of equity</th>
                    {result.sensitivity[0].cells.map((c) => (
                      <th key={c.growth_pct} scope="col">
                        Growth {pretty(c.growth_pct)}%
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.sensitivity.map((row) => (
                    <tr key={row.cost_of_equity_pct}>
                      <th scope="row">{pretty(row.cost_of_equity_pct)}%</th>
                      {row.cells.map((c) => (
                        <td key={c.growth_pct} title={c.reason || undefined}>
                          {c.value_per_share ? pretty(c.value_per_share) : 'Unavailable'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="earnings-body">
              <p className="small muted">
                Unavailable cells violate model bounds or the minimum discount-rate/terminal-growth
                spread.
              </p>
              {result.reverse_dcf.reason && <p>{result.reverse_dcf.reason}</p>}
              {result.reverse_dcf.notice && <p>{result.reverse_dcf.notice}</p>}
              <details>
                <summary>Formula, cash-flow schedule and limitations</summary>
                <p className="global-formula">{result.formula}</p>
                <div
                  className="table-wrap"
                  role="region"
                  aria-label="Scrollable equity cash-flow schedule"
                  tabIndex={0}
                >
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Year</th>
                        <th scope="col">FCFE · millions</th>
                        <th scope="col">Present value · millions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {result.base.schedule.map((row) => (
                        <tr key={row.year}>
                          <th scope="row">{row.year}</th>
                          <td>{pretty(row.equity_cash_flow_millions)}</td>
                          <td>{pretty(row.present_value_millions)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <ul>
                  {result.limitations.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
                {result.methodology_sources.map((url) => (
                  <p key={url}>
                    <a href={url} target="_blank" rel="noopener noreferrer">
                      NYU valuation methodology ↗
                    </a>
                  </p>
                ))}
                <p className="small muted">Receipt {result.evidence_hash}</p>
              </details>
              <div className="earnings-actions">
                <button
                  className="btn primary"
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      await api('/valuation-lab/models', { ...form, request_id: requestId });
                      saved.reload();
                      notify('Private model snapshot saved. No market-data or portfolio change.');
                    })
                  }
                >
                  <Save size={14} />
                  Save model snapshot
                </button>
                <button
                  className="btn"
                  onClick={() => {
                    const blob = new Blob([JSON.stringify(result, null, 2)], {
                        type: 'application/json',
                      }),
                      url = URL.createObjectURL(blob),
                      a = document.createElement('a');
                    a.href = url;
                    a.download = 'equityai-valuation-' + symbol + '.json';
                    a.click();
                    URL.revokeObjectURL(url);
                  }}
                >
                  <Download size={14} />
                  Download assumptions & result
                </button>
              </div>
            </div>
          </Panel>
          <p className="stock-chat-risk">{result.disclaimer}</p>
        </>
      )}
      <Panel
        title="Your saved model snapshots"
        sub="Immutable personal assumptions, not a record of investment returns. Up to 20 models across your account."
      >
        <div className="earnings-body">
          {saved.error ? (
            <ErrorState message={saved.error} retry={saved.reload} />
          ) : saved.loading ? (
            <Loading />
          ) : !saved.data?.items.length ? (
            <p className="muted">
              No saved models yet. Calculate a scenario, inspect the assumptions and save a
              snapshot.
            </p>
          ) : (
            <>
              <label className="field">
                Compare with a saved model
                <select
                  aria-label="Compare with a saved model"
                  value={compare}
                  onChange={(e) => setCompare(e.target.value)}
                >
                  <option value="">Choose a model</option>
                  {saved.data.items.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.title} · {m.result.assumptions.valuation_on}
                    </option>
                  ))}
                </select>
              </label>
              {comparison &&
                result &&
                (comparison.result.assumptions.currency !== result.assumptions.currency ? (
                  <p className="notice">
                    Choose models in the same currency; no exchange-rate conversion is performed.
                  </p>
                ) : (
                  <div
                    className="table-wrap"
                    role="region"
                    aria-label="Scrollable model assumptions comparison"
                    tabIndex={0}
                  >
                    <table>
                      <thead>
                        <tr>
                          <th scope="col">Assumption</th>
                          <th scope="col">Current scenario</th>
                          <th scope="col">{comparison.title}</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[
                          ['Valuation date', 'valuation_on'],
                          ['Starting FCFE · millions', 'annual_fcfe_millions'],
                          ['Shares · millions', 'diluted_shares_millions'],
                          ['Growth · %', 'growth_pct'],
                          ['Cost of equity · %', 'cost_of_equity_pct'],
                          ['Terminal growth · %', 'terminal_growth_pct'],
                          ['Horizon · years', 'years'],
                        ].map(([label, key]) => (
                          <tr key={key}>
                            <th scope="row">{label}</th>
                            <td>{String(result.assumptions[key as keyof Inputs])}</td>
                            <td>{String(comparison.result.assumptions[key as keyof Inputs])}</td>
                          </tr>
                        ))}
                        <tr>
                          <th scope="row">Model value per share</th>
                          <td>{pretty(result.base.value_per_share)}</td>
                          <td>{pretty(comparison.result.base.value_per_share)}</td>
                        </tr>
                      </tbody>
                    </table>
                    <p className="small muted">
                      Differences reflect assumptions and model dates, not observed investment
                      performance.
                    </p>
                  </div>
                ))}
              {saved.data.items.map((m) => (
                <div className="global-saved-model" key={m.id}>
                  <div>
                    <h3>{m.title}</h3>
                    <p className="small muted">
                      {m.result.assumptions.valuation_on} · {m.result.assumptions.currency}{' '}
                      {pretty(m.result.base.value_per_share)} per share · hypothetical
                    </p>
                  </div>
                  <div className="earnings-actions">
                    <button className="btn" onClick={() => load(m.result.assumptions)}>
                      Load assumptions
                    </button>
                    <button
                      className="btn"
                      disabled={busy}
                      onClick={() => {
                        if (remove !== m.id) setRemove(m.id);
                        else
                          action(async () => {
                            await api(
                              '/valuation-lab/models/' + encodeURIComponent(m.id),
                              undefined,
                              'DELETE',
                            );
                            setRemove('');
                            saved.reload();
                          });
                      }}
                    >
                      {remove === m.id ? 'Confirm model removal' : 'Remove model'}
                    </button>
                  </div>
                </div>
              ))}
            </>
          )}
        </div>
      </Panel>
      <p className="small muted">
        All inputs are personal assumptions. No paid AI or data service is used. No company-specific
        financial accuracy or suitability is established.
      </p>
      <p className="stock-chat-risk">
        Investments in securities are subject to market risk. You may lose capital.
      </p>
    </>
  );
}
