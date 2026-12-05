'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { api, number } from '@/lib/api';
import { Panel, PageTitle, Stat, useAlpha, useQuery, ErrorState } from './shared';
type Receipt = {
  id: string;
  symbol: string;
  metric_id: string;
  observed_value: number;
  reference_value: number;
  reference_unit: string;
  passed: boolean;
  source_eligible: boolean;
  withdrawn: boolean;
  source_url: string;
  source_locator: string;
  recorded_at: string;
};
type Readiness = {
  compared_indicators: number;
  required_indicators: number;
  source_comparisons_complete: boolean;
  production_ready: boolean;
  engine_fingerprint: string;
  categories: { category: string; required: number; compared_indicators: number }[];
  services: Record<string, boolean>;
  market: { mode: string };
  records: Receipt[];
  remaining: string[];
  note: string;
};
type Candidate = {
  id: string;
  name: string;
  value: number | null;
  unit: string;
  reference_period: string | null;
  reason: string | null;
  horizon: string;
  validity_status: string;
};
type Preview = { dataset_version: string; as_of: string; market_mode: string; items: Candidate[] };

export default function ReleasePage() {
  const { user } = useAlpha(),
    ready = useQuery<Readiness>(user?.role === 'admin' ? '/admin/release' : null),
    stocks = useQuery<{ items: { symbol: string }[] }>(
      user?.role === 'admin' ? '/instruments?limit=100' : null,
    );
  const [symbol, setSymbol] = useState('TCS'),
    [metricId, setMetricId] = useState('01-01'),
    [value, setValue] = useState(''),
    [period, setPeriod] = useState(''),
    [sourceName, setSourceName] = useState(''),
    [sourceUrl, setSourceUrl] = useState(''),
    [locator, setLocator] = useState(''),
    [notes, setNotes] = useState(''),
    [attested, setAttested] = useState(false),
    [message, setMessage] = useState(''),
    [busy, setBusy] = useState(false),
    [withdrawId, setWithdrawId] = useState(''),
    [reason, setReason] = useState('');
  const preview = useQuery<Preview>(
    user?.role === 'admin'
      ? `/admin/validation/candidates?symbol=${encodeURIComponent(symbol)}`
      : null,
  );
  const selected = preview.data?.items.find((m) => m.id === metricId);
  useEffect(() => {
    setValue('');
    setAttested(false);
  }, [symbol, metricId, preview.data?.dataset_version]);
  useEffect(() => {
    if (stocks.data?.items.length && !stocks.data.items.some((row) => row.symbol === symbol))
      setSymbol(stocks.data.items[0].symbol);
  }, [stocks.data, symbol]);
  useEffect(() => {
    setPeriod(selected?.reference_period || '');
  }, [selected?.reference_period, preview.data?.dataset_version]);
  async function compare(e: React.FormEvent) {
    e.preventDefault();
    if (!selected || !preview.data) return;
    setBusy(true);
    setMessage('');
    try {
      const result = await api<{ passed: boolean; counts_towards_source_target: boolean }>(
        '/admin/validation',
        {
          symbol,
          metric_id: metricId,
          dataset_version: preview.data.dataset_version,
          as_of: preview.data.as_of,
          reference_value: Number(value),
          reference_unit: selected.unit,
          reference_period: period,
          source_name: sourceName,
          source_url: sourceUrl,
          source_locator: locator,
          review_notes: notes,
          independently_sourced: attested,
        },
      );
      setMessage(
        result.passed
          ? result.counts_towards_source_target
            ? 'Source comparison passed and was recorded.'
            : 'Practice comparison passed. Demo observations do not count toward source targets.'
          : 'Comparison failed. The observed/reference difference is outside the stated tolerance.',
      );
      ready.reload();
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (user?.role !== 'admin')
    return (
      <>
        <PageTitle
          title="Release checks"
          description="Sign in as owner to review source comparisons and service readiness."
        />
        <Link className="btn" href="/account">
          Sign in
        </Link>
      </>
    );
  return (
    <>
      <PageTitle
        eyebrow="EVIDENCE BEFORE RELEASE"
        title="Check the research against its sources."
        description="Compare observations with independent references and track the MVP category targets."
        action={
          <button
            className="btn"
            onClick={() => {
              ready.reload();
              preview.reload();
            }}
          >
            Refresh checks
          </button>
        }
      />
      {ready.error && <ErrorState message={ready.error} retry={ready.reload} />}
      <div className="stats-row four">
        <Stat
          label="Source-compared indicators"
          value={String(ready.data?.compared_indicators ?? 0)}
          sub="Distinct metrics from eligible source comparisons"
        />
        <Stat label="MVP target" value="130" sub="Category quotas must also be met" />
        <Stat
          label="Current source"
          value={ready.data?.market.mode === 'upstox_internal' ? 'Upstox · internal' : 'Demo'}
          sub="Demo comparisons never count"
        />
        <Stat
          label="Release state"
          value="Internal"
          sub="Operational and commercial review still required"
        />
      </div>
      <Panel
        title="Service readiness"
        sub="Configured services and completed comparisons are separate checks."
      >
        <div className="gates">
          {Object.entries(ready.data?.services || {}).map(([key, ok]) => (
            <div key={key}>
              <span>{key.replaceAll('_', ' ')}</span>
              <span className={`badge ${ok ? 'green' : 'amber'}`}>
                {ok ? 'Configured' : 'Needs setup'}
              </span>
            </div>
          ))}
        </div>
        <p className="notice">{ready.data?.note}</p>
        <p>
          <Link className="text-link" href="/connections">
            Manage source and model connections
          </Link>{' '}
          ·{' '}
          <Link className="text-link" href="/security">
            Account security
          </Link>
        </p>
      </Panel>
      <Panel title="Indicator targets by category">
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Category</th>
                <th>Source-compared</th>
                <th>Required</th>
              </tr>
            </thead>
            <tbody>
              {ready.data?.categories.map((row) => (
                <tr key={row.category}>
                  <td>{row.category}</td>
                  <td>{row.compared_indicators}</td>
                  <td>{row.required}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <Panel
        title="Record a reference comparison"
        sub="Use a filing, exchange record or another independent reference. Convert the reference into the observation’s exact unit before submitting."
      >
        {preview.error && <ErrorState message={preview.error} />}
        <form className="auth-form" onSubmit={compare}>
          <label className="field">
            Company
            <select value={symbol} onChange={(e) => setSymbol(e.target.value)}>
              {stocks.data?.items.map((row) => (
                <option key={row.symbol}>{row.symbol}</option>
              ))}
            </select>
          </label>
          <label className="field">
            Indicator
            <select value={metricId} onChange={(e) => setMetricId(e.target.value)}>
              {preview.data?.items.map((m) => (
                <option key={m.id} value={m.id} disabled={m.value === null}>
                  {m.id} · {m.name}
                  {m.value === null ? ' · unavailable' : ''}
                </option>
              ))}
            </select>
          </label>
          <p className="notice">
            Observed:{' '}
            <strong>
              {number(selected?.value, 8)} {selected?.unit}
            </strong>
            <br />
            Basis: {selected?.horizon || 'Loading'}
            <br />
            Reporting period/session: {selected?.reference_period || 'Unavailable'}
          </p>
          <label className="field">
            Reference value ({selected?.unit || 'matching observation unit'})
            <input
              type="number"
              step="any"
              required
              value={value}
              onChange={(e) => setValue(e.target.value)}
            />
          </label>
          <label className="field">
            Reference period or session
            <input
              type="date"
              required
              value={period}
              onChange={(e) => setPeriod(e.target.value)}
            />
          </label>
          <label className="field">
            Independent source name
            <input
              required
              minLength={2}
              maxLength={120}
              value={sourceName}
              onChange={(e) => setSourceName(e.target.value)}
            />
          </label>
          <label className="field">
            HTTPS reference URL
            <input
              type="url"
              required
              pattern="https://.*"
              maxLength={2000}
              value={sourceUrl}
              onChange={(e) => setSourceUrl(e.target.value)}
            />
          </label>
          <label className="field">
            Page, statement or source locator
            <input
              required
              minLength={3}
              maxLength={300}
              value={locator}
              onChange={(e) => setLocator(e.target.value)}
            />
          </label>
          <label className="field">
            Review notes
            <textarea
              maxLength={2000}
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </label>
          <p className="small muted">
            Default tolerance: the larger of 0.005 absolute units or 0.01% of the reference. Source
            versions, observations and comparison receipts are retained.
          </p>
          <label className="checkbox">
            <input
              required
              type="checkbox"
              checked={attested}
              onChange={(e) => setAttested(e.target.checked)}
            />
            I independently sourced the reference and checked its unit, period and calculation
            basis.
          </label>
          <button className="btn primary" disabled={busy || selected?.value == null || !period}>
            {busy ? 'Comparing…' : 'Record comparison'}
          </button>
          {message && (
            <p role="status" className="notice">
              {message}
            </p>
          )}
        </form>
      </Panel>
      <Panel
        title="Comparison receipts"
        sub="Corrections are appended. Withdrawn receipts remain visible in the record."
      >
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Company / indicator</th>
                <th>Observed / reference</th>
                <th>Result</th>
                <th>Source</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {ready.data?.records.map((row) => (
                <tr key={row.id}>
                  <td>
                    {row.symbol} · {row.metric_id}
                  </td>
                  <td>
                    {number(row.observed_value, 8)} / {number(row.reference_value, 8)}{' '}
                    {row.reference_unit}
                  </td>
                  <td>
                    {row.withdrawn
                      ? 'Withdrawn'
                      : row.passed
                        ? row.source_eligible
                          ? 'Source comparison passed'
                          : 'Practice passed'
                        : 'Failed'}
                  </td>
                  <td>
                    <a className="text-link" href={row.source_url} target="_blank" rel="noreferrer">
                      {row.source_locator}
                    </a>
                  </td>
                  <td>
                    {!row.withdrawn && (
                      <button
                        className="btn"
                        onClick={() => {
                          setWithdrawId(row.id);
                          setReason('');
                        }}
                      >
                        Withdraw receipt
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {withdrawId && (
          <form
            className="auth-form"
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              try {
                await api(`/admin/validation/${withdrawId}/withdraw`, { reason });
                setWithdrawId('');
                ready.reload();
                setMessage(
                  'Receipt withdrawn. A fresh comparison is required before this indicator can count again.',
                );
              } catch (e) {
                setMessage((e as Error).message);
              } finally {
                setBusy(false);
              }
            }}
          >
            <label className="field">
              Reason for withdrawal
              <input
                required
                minLength={5}
                maxLength={500}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
            <div className="panel-actions">
              <button className="btn danger" disabled={busy}>
                Confirm withdrawal
              </button>
              <button type="button" className="btn" onClick={() => setWithdrawId('')}>
                Cancel
              </button>
            </div>
          </form>
        )}
      </Panel>
    </>
  );
}
