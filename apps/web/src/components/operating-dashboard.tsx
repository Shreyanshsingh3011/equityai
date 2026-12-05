'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Plus, Download, Activity, RefreshCw } from 'lucide-react';
import { api, number, downloadCSV } from '@/lib/api';
import { useAlpha, useQuery, PageTitle, Panel, Empty, Loading, ErrorState } from './shared';
import { SourceEvidence, type Source } from './earnings-workspace';
import SourcePicker, { type CitationInput } from './research-source-picker';
type Definition = {
  id: string;
  label: string;
  sector: string;
  unit: string;
  measurement: string;
  bases: Record<string, string>;
};
type Company = { symbol: string; name: string; sector: string };
type Observation = CitationInput & {
  id: string;
  symbol: string;
  metric: string;
  value: string;
  basis: string;
  definition_note: string;
  scope: string;
  frequency: string;
  period_start: string;
  period_end: string;
  status: string;
  source_family: string;
  content_hash: string;
  source: Source;
};
type Card = {
  metric: string;
  label: string;
  unit: string;
  measurement: string;
  basis: string;
  basis_label: string;
  current: Observation | null;
  previous: Observation | null;
  delta: string | null;
  delta_unit: string;
  comparison_reason: string | null;
};
type Workspace = {
  symbol: string;
  name: string;
  sector: string;
  version: string;
  rows: Card[];
  items: Observation[];
  notice: string;
  comparison_notice: string;
  disclaimer: string;
};
type Draft = CitationInput & {
  request_id: string;
  symbol: string;
  metric: string;
  value: string;
  basis: string;
  definition_note: string;
  scope: string;
  frequency: string;
  period_start: string;
  period_end: string;
  supersedes_id: string | null;
};
const base = '/operating-metrics';
export default function OperatingDashboard() {
  const { user, sessionReady, ensureSession } = useAlpha(),
    [error, setError] = useState('');
  if (!sessionReady) return <Loading />;
  return (
    <div className="global-research operating-dashboard">
      <PageTitle
        eyebrow="LOOK INSIDE THE BUSINESS"
        title="The drivers behind the numbers."
        description="Track source-backed operating metrics for IT services and banks. Preserve the definition, reporting period and measurement basis."
      />
      {!user ? (
        <Empty
          title="Your operating research stays private."
          description="Sign in to record exact source excerpts, review values and compare compatible periods. No company data is filled in automatically."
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
        <PrivateDashboard key={user.id} />
      )}{' '}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
function PrivateDashboard() {
  const catalog = useQuery<{ metrics: Definition[]; companies: Company[] }>(base + '/catalog');
  const [symbol, setSymbol] = useState('TCS'),
    [scope, setScope] = useState('consolidated'),
    [frequency, setFrequency] = useState('quarterly'),
    [family, setFamily] = useState('account_supplied'),
    [editing, setEditing] = useState<Draft | null>(null),
    [reviewing, setReviewing] = useState<Observation | null>(null),
    [decision, setDecision] = useState('reviewed'),
    [reviewNote, setReviewNote] = useState(''),
    [confirmed, setConfirmed] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [remove, setRemove] = useState('');
  const query = useQuery<Workspace>(
    catalog.data
      ? base +
          '/workspace?' +
          new URLSearchParams({ symbol, scope, frequency, source_family: family })
      : null,
  );
  useEffect(() => {
    const value = new URLSearchParams(window.location.search).get('symbol'),
      company = catalog.data?.companies.find((c) => c.symbol === value);
    if (company) {
      setSymbol(company.symbol);
      setScope(company.sector === 'Banking' ? 'standalone' : 'consolidated');
    }
  }, [catalog.data]);
  const company = catalog.data?.companies.find((c) => c.symbol === symbol),
    definitions = catalog.data?.metrics.filter((d) => d.sector === company?.sector) || [];
  function reset() {
    setEditing(null);
    setReviewing(null);
    setError('');
    setRemove('');
  }
  function draft(metric?: string, initial?: Observation, correction = false): Draft {
    const definition =
      definitions.find((d) => d.id === (metric || initial?.metric)) || definitions[0];
    return {
      request_id: crypto.randomUUID(),
      symbol,
      metric: definition.id,
      value: correction ? initial?.value || '' : '',
      basis: initial?.basis || Object.keys(definition.bases)[0],
      definition_note: initial?.definition_note || '',
      scope,
      frequency,
      period_start: correction ? initial?.period_start || '' : '',
      period_end: correction ? initial?.period_end || '' : '',
      supersedes_id: correction ? initial?.id || null : null,
      document_id: correction ? initial?.document_id || '' : '',
      document_kind: initial?.document_kind || 'research_document',
      page: correction ? initial?.page || 1 : 1,
      excerpt: correction ? initial?.excerpt || '' : '',
    };
  }
  async function act(work: () => Promise<void>, refresh = true) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await work();
      if (refresh) query.reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function exportData(csv = false) {
    if (!query.data) return;
    await act(async () => {
      const value = await api<{ workspace: Workspace }>(base + '/export', {
        symbol,
        scope,
        frequency,
        source_family: family,
        expected_version: query.data!.version,
      });
      if (csv)
        downloadCSV('equityai-operating-metrics.csv', [
          [
            'Private operating research. Definitions are personally reviewed, not independently verified. Investments are subject to market risk.',
          ],
          [
            'Company',
            'Metric',
            'Measurement basis',
            'Definition',
            'Current period end',
            'Current value',
            'Unit',
            'Previous period end',
            'Previous value',
            'Change',
            'Change unit',
            'Comparison limit',
            'Exact current excerpt',
            'Source title',
            'Published',
            'Page',
          ],
          ...value.workspace.rows.map((r) => [
            symbol,
            r.label,
            r.basis_label,
            r.current?.definition_note,
            r.current?.period_end,
            r.current?.value,
            r.unit,
            r.previous?.period_end,
            r.previous?.value,
            r.delta,
            r.delta_unit,
            r.comparison_reason,
            r.current?.excerpt,
            r.current?.source.title,
            r.current?.source.published_on,
            r.current?.page,
          ]),
        ]);
      else {
        const url = URL.createObjectURL(
          new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }),
        );
        const a = document.createElement('a');
        a.href = url;
        a.download = 'equityai-private-operating-research.json';
        a.click();
        URL.revokeObjectURL(url);
      }
    }, false);
  }
  if (catalog.loading) return <Loading />;
  if (catalog.error) return <ErrorState message={catalog.error} retry={catalog.reload} />;
  const w = query.data;
  return (
    <>
      <div className="operating-intro">
        <Activity size={30} aria-hidden="true" />
        <div>
          <h2>Different businesses. Different drivers.</h2>
          <p>
            Margins, people and client-currency growth for IT services. Funding mix, interest
            margins and asset quality for banks. No peer ranking or automated investment signal.
          </p>
        </div>
      </div>
      <div className="operating-filters">
        <label className="field">
          Research company
          <select
            aria-label="Operating company"
            value={symbol}
            disabled={busy}
            onChange={(e) => {
              const c = catalog.data?.companies.find((c) => c.symbol === e.target.value);
              setSymbol(e.target.value);
              setScope(c?.sector === 'Banking' ? 'standalone' : 'consolidated');
              reset();
            }}
          >
            {catalog.data?.companies.map((c) => (
              <option key={c.symbol} value={c.symbol}>
                {c.symbol} · {c.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          Reporting scope
          <select
            aria-label="Operating reporting scope"
            value={scope}
            disabled={busy}
            onChange={(e) => {
              setScope(e.target.value);
              reset();
            }}
          >
            <option value="consolidated">Consolidated</option>
            <option value="standalone">Standalone</option>
          </select>
        </label>
        <label className="field">
          Reporting frequency
          <select
            aria-label="Operating frequency"
            value={frequency}
            disabled={busy}
            onChange={(e) => {
              setFrequency(e.target.value);
              reset();
            }}
          >
            <option value="quarterly">Quarterly</option>
            <option value="annual">Annual</option>
          </select>
        </label>
        <label className="field">
          Evidence collection
          <select
            aria-label="Operating evidence collection"
            value={family}
            disabled={busy}
            onChange={(e) => {
              setFamily(e.target.value);
              reset();
            }}
          >
            <option value="account_supplied">My supplied sources</option>
            <option value="illustrative">Synthetic / illustrative sources</option>
          </select>
        </label>
      </div>
      <div className="operating-actions">
        <span className="eyebrow">
          {company?.sector} ·{' '}
          {family === 'illustrative' ? 'SYNTHETIC COLLECTION' : 'PERSONAL SOURCE COLLECTION'}
        </span>
        <div className="earnings-actions">
          <button
            className="btn primary"
            disabled={busy || !definitions.length}
            onClick={() => {
              setReviewing(null);
              setEditing(draft());
            }}
          >
            <Plus size={16} />
            Record operating metric
          </button>
          <button className="btn" disabled={busy || !w} onClick={() => exportData()}>
            JSON receipt
          </button>
          <button className="btn" disabled={busy || !w} onClick={() => exportData(true)}>
            <Download size={15} />
            CSV
          </button>
          <button
            className="icon-btn"
            aria-label="Refresh operating dashboard"
            disabled={busy}
            onClick={() => {
              reset();
              query.reload();
            }}
          >
            <RefreshCw size={17} />
          </button>
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      {query.error && <ErrorState message={query.error} retry={query.reload} />}
      {editing && (
        <ObservationForm
          key={editing.request_id}
          initial={editing}
          definitions={definitions}
          busy={busy}
          onCancel={() => setEditing(null)}
          onSave={(body) =>
            act(async () => {
              const value = await api<Observation>(base + '/observations', body);
              setEditing(null);
              setFamily(value.source_family);
            })
          }
        />
      )}
      {reviewing && (
        <Panel
          title={
            (decision === 'reviewed'
              ? 'Review candidate'
              : decision === 'withdrawn'
                ? 'Withdraw reviewed observation'
                : 'Reject candidate') +
            ' · ' +
            definitions.find((d) => d.id === reviewing.metric)?.label
          }
          sub="Your confirmation does not authenticate a publisher or independently validate the reported value."
        >
          <form
            className="operating-form"
            onSubmit={(e) => {
              e.preventDefault();
              act(async () => {
                await api(base + '/observations/' + reviewing.id + '/review', {
                  expected_hash: reviewing.content_hash,
                  decision,
                  confirmed,
                  note: reviewNote,
                });
                setReviewing(null);
              });
            }}
          >
            <SourceEvidence source={reviewing.source} />
            <p>
              {reviewing.value} · {reviewing.period_start} to {reviewing.period_end} ·{' '}
              {reviewing.scope}
            </p>
            <p className="operating-text">{reviewing.definition_note}</p>
            <label className="field">
              Review reasoning
              <textarea
                aria-label="Operating review reasoning"
                required
                minLength={8}
                maxLength={1000}
                value={reviewNote}
                onChange={(e) => setReviewNote(e.target.value)}
              />
            </label>
            <label className="check">
              <input
                required
                type="checkbox"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
              />
              I checked company, exact quote, value, unit, reporting dates, basis, accounting
              standard and exclusions. This is my personal source review.
            </label>
            <div className="earnings-actions">
              <button className="btn primary" disabled={busy}>
                {decision === 'reviewed'
                  ? 'Confirm personal review'
                  : decision === 'withdrawn'
                    ? 'Confirm withdrawal'
                    : 'Confirm rejection'}
              </button>
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => setReviewing(null)}
              >
                Cancel review
              </button>
            </div>
          </form>
        </Panel>
      )}
      {query.loading ? (
        <Loading />
      ) : (
        w && (
          <>
            <div className="operating-cards">
              {w.rows.map((r) => (
                <article className="operating-card" key={r.metric + ':' + r.basis}>
                  <span className="eyebrow">{r.basis_label}</span>
                  <h2>{r.label}</h2>
                  {r.current ? (
                    <>
                      <strong className="operating-value">
                        {number(Number(r.current.value), r.unit === 'people' ? 0 : 2)}{' '}
                        <small>{r.unit}</small>
                      </strong>
                      <p className="small muted">
                        Reporting period: {r.current.period_start} to {r.current.period_end}
                      </p>
                      <p className="operating-measurement">{r.measurement}</p>
                      {r.delta !== null ? (
                        <div className="operating-delta">
                          <strong>
                            {Number(r.delta) > 0 ? '+' : ''}
                            {number(Number(r.delta), r.unit === 'people' ? 0 : 2)} {r.delta_unit}
                          </strong>
                          <span>vs adjacent period ending {r.previous?.period_end}</span>
                        </div>
                      ) : (
                        <p className="notice">{r.comparison_reason}</p>
                      )}
                      <details>
                        <summary>Definition, sources & comparison</summary>
                        <p className="operating-text">{r.current.definition_note}</p>
                        <SourceEvidence source={r.current.source} />
                        {r.previous && (
                          <>
                            <h3>Adjacent reviewed period</h3>
                            <p>
                              {r.previous.value} {r.unit} · {r.previous.period_start} to{' '}
                              {r.previous.period_end}
                            </p>
                            <SourceEvidence source={r.previous.source} />
                          </>
                        )}
                      </details>
                      <button
                        className="btn small"
                        disabled={busy}
                        onClick={() => {
                          setReviewing(null);
                          setEditing(draft(r.metric, r.current!));
                        }}
                      >
                        Record next period
                      </button>
                    </>
                  ) : (
                    <>
                      <p className="operating-missing">No reviewed evidence yet</p>
                      <p>{r.measurement}</p>
                      <button
                        className="btn small"
                        aria-label={'Add ' + r.label}
                        disabled={busy}
                        onClick={() => {
                          setReviewing(null);
                          setEditing(draft(r.metric));
                        }}
                      >
                        Add observation
                      </button>
                    </>
                  )}
                </article>
              ))}
            </div>
            <p className="notice">{w.comparison_notice}</p>
            <Panel
              title="Operating evidence register"
              sub="Candidates are excluded from the dashboard until you personally review them. Corrections retain the earlier record."
            >
              <div className="operating-register">
                {w.items.length ? (
                  w.items.map((o) => (
                    <article className="operating-record" key={o.id}>
                      <div>
                        <span className="eyebrow">
                          {o.status} · {definitions.find((d) => d.id === o.metric)?.bases[o.basis]}
                        </span>
                        <h3>
                          {definitions.find((d) => d.id === o.metric)?.label} · {o.value}
                        </h3>
                        <p className="small muted">
                          {o.period_start} to {o.period_end} · {o.scope} · {o.frequency}
                        </p>
                      </div>
                      <details>
                        <summary>Inspect saved definition & exact source</summary>
                        <p className="operating-text">{o.definition_note}</p>
                        <SourceEvidence source={o.source} />
                      </details>
                      <div className="earnings-actions">
                        {o.status === 'candidate' && (
                          <>
                            <button
                              className="btn small"
                              disabled={busy}
                              onClick={() => {
                                setEditing(null);
                                setReviewing(o);
                                setDecision('reviewed');
                                setReviewNote('');
                                setConfirmed(false);
                              }}
                            >
                              Review candidate
                            </button>
                            <button
                              className="btn small"
                              disabled={busy}
                              onClick={() => {
                                setEditing(null);
                                setReviewing(o);
                                setDecision('rejected');
                                setReviewNote('');
                                setConfirmed(false);
                              }}
                            >
                              Reject candidate
                            </button>
                          </>
                        )}
                        {o.status === 'reviewed' && (
                          <>
                            <button
                              className="btn small"
                              disabled={busy}
                              onClick={() => {
                                setReviewing(null);
                                setEditing(draft(o.metric, o, true));
                              }}
                            >
                              Correct observation
                            </button>
                            <button
                              className="btn small"
                              disabled={busy}
                              onClick={() => {
                                setEditing(null);
                                setReviewing(o);
                                setDecision('withdrawn');
                                setReviewNote('');
                                setConfirmed(false);
                              }}
                            >
                              Withdraw observation
                            </button>
                          </>
                        )}
                        <button
                          className="btn small danger"
                          disabled={busy}
                          onClick={() =>
                            remove === o.id
                              ? act(async () => {
                                  await api(base + '/observations/' + o.id, undefined, 'DELETE');
                                  setRemove('');
                                })
                              : setRemove(o.id)
                          }
                        >
                          {remove === o.id ? 'Confirm delete observation' : 'Delete observation'}
                        </button>
                      </div>
                    </article>
                  ))
                ) : (
                  <p className="muted">
                    No observations match the selected company, scope, frequency and collection.
                  </p>
                )}
              </div>
            </Panel>
            <p className="notice">
              {w.notice} {w.disclaimer}
            </p>
          </>
        )
      )}
    </>
  );
}
function ObservationForm({
  initial,
  definitions,
  busy,
  onSave,
  onCancel,
}: {
  initial: Draft;
  definitions: Definition[];
  busy: boolean;
  onSave: (value: Draft) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState(initial),
    definition = definitions.find((d) => d.id === form.metric)!;
  return (
    <Panel
      title={
        form.supersedes_id ? 'Correct operating observation' : 'Record an operating observation'
      }
      sub="Preserve the publisher's definition. Reporting dates describe the quarter/year; closing and LTM metrics are measured at that period end."
    >
      <form
        className="operating-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSave(form);
        }}
      >
        <div className="operating-form-grid">
          <label className="field">
            Operating metric
            <select
              aria-label="Operating metric"
              disabled={!!form.supersedes_id}
              value={form.metric}
              onChange={(e) => {
                const d = definitions.find((d) => d.id === e.target.value)!;
                setForm({
                  ...form,
                  metric: d.id,
                  basis: Object.keys(d.bases)[0],
                  value: '',
                  definition_note: '',
                });
              }}
            >
              {definitions.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Measurement basis
            <select
              aria-label="Operating measurement basis"
              disabled={!!form.supersedes_id}
              value={form.basis}
              onChange={(e) => setForm({ ...form, basis: e.target.value })}
            >
              {Object.entries(definition.bases).map(([key, label]) => (
                <option value={key} key={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Reported value · {definition.unit}
            <input
              aria-label="Operating reported value"
              required
              type="number"
              step={definition.unit === 'people' ? '1' : '0.000001'}
              value={form.value}
              onChange={(e) => setForm({ ...form, value: e.target.value })}
            />
          </label>
          <label className="field">
            Reporting period starts
            <input
              aria-label="Operating period starts"
              required
              type="date"
              value={form.period_start}
              onChange={(e) => setForm({ ...form, period_start: e.target.value })}
            />
          </label>
          <label className="field">
            Reporting period ends
            <input
              aria-label="Operating period ends"
              required
              type="date"
              value={form.period_end}
              onChange={(e) => setForm({ ...form, period_end: e.target.value })}
            />
          </label>
        </div>
        <p className="small muted">
          {definition.measurement} · {form.scope} · {form.frequency}
        </p>
        <label className="field">
          Exact definition & exclusions
          <textarea
            aria-label="Operating definition and exclusions"
            required
            minLength={20}
            maxLength={600}
            value={form.definition_note}
            onChange={(e) => setForm({ ...form, definition_note: e.target.value })}
            placeholder="Include accounting standard, population, denominator, annualisation and exclusions. Reuse identical wording only when the source method truly remains unchanged."
          />
        </label>
        <SourcePicker
          symbol={form.symbol}
          value={form}
          onChange={(value) => setForm({ ...form, ...value })}
        />
        <div className="earnings-actions">
          <button className="btn primary" disabled={busy}>
            {busy ? 'Saving…' : 'Save operating candidate'}
          </button>
          <button type="button" className="btn" disabled={busy} onClick={onCancel}>
            Cancel observation
          </button>
        </div>
      </form>
    </Panel>
  );
}
