'use client';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { api, number } from '@/lib/api';
import type { User } from '@/lib/types';
import { Panel, PageTitle, useAlpha, useQuery, ErrorState } from './shared';

function Message({ value }: { value: string }) {
  return value ? (
    <p role="status" className="notice">
      {value}
    </p>
  ) : null;
}

export function EventsPage() {
  const { user } = useAlpha(),
    events = useQuery<{
      items: {
        id: string;
        symbol: string;
        headline: string;
        event_type: string;
        source_url: string;
        published_at: string;
        data_status: string;
      }[];
    }>(user?.role === 'admin' ? '/admin/events' : null);
  const [form, setForm] = useState({
      symbol: 'TCS',
      event_type: 'earnings',
      headline: '',
      source_url: '',
      published_at: '',
      internal_use_attested: false,
    }),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState('');
  if (user?.role !== 'admin')
    return (
      <>
        <PageTitle
          title="Company events"
          description="Sign in to your owner account to manage announcement sources."
        />
        <Link className="btn" href="/account">
          Sign in as owner
        </Link>
      </>
    );
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api('/admin/events', {
        ...form,
        symbol: form.symbol.trim().toUpperCase(),
        published_at: new Date(form.published_at).toISOString(),
      });
      events.reload();
      setMessage(
        'Event recorded with its source reference. Matching in-app alerts have been evaluated.',
      );
      setForm((v) => ({ ...v, headline: '', source_url: '', published_at: '' }));
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageTitle
        title="Company events"
        description="Record announcements from sources you can use internally. Source references and publication dates stay attached to the event."
      />
      <Panel
        title="Record a source event"
        sub="In demo mode, events are labelled simulated. Internal source events are labelled operator supplied until independently corroborated."
      >
        <form className="auth-form" onSubmit={submit}>
          <label className="field">
            Symbol
            <input
              required
              maxLength={32}
              value={form.symbol}
              onChange={(e) => setForm({ ...form, symbol: e.target.value })}
            />
          </label>
          <label className="field">
            Event type
            <select
              value={form.event_type}
              onChange={(e) => setForm({ ...form, event_type: e.target.value })}
            >
              {['earnings', 'dividend', 'board_meeting', 'split', 'bonus', 'other'].map((v) => (
                <option key={v} value={v}>
                  {v.replaceAll('_', ' ')}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            Announcement headline
            <input
              required
              minLength={5}
              maxLength={500}
              value={form.headline}
              onChange={(e) => setForm({ ...form, headline: e.target.value })}
            />
          </label>
          <label className="field">
            HTTPS source reference
            <input
              type="url"
              required
              pattern="https://.*"
              value={form.source_url}
              onChange={(e) => setForm({ ...form, source_url: e.target.value })}
            />
          </label>
          <label className="field">
            Published at (your local time)
            <input
              type="datetime-local"
              required
              value={form.published_at}
              onChange={(e) => setForm({ ...form, published_at: e.target.value })}
            />
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              required
              checked={form.internal_use_attested}
              onChange={(e) => setForm({ ...form, internal_use_attested: e.target.checked })}
            />
            I have permission to use this source internally.
          </label>
          <button className="btn primary" disabled={busy}>
            Record event
          </button>
          <Message value={message} />
        </form>
      </Panel>
      <Panel title="Source events">
        {events.error && <ErrorState message={events.error} />}
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Company</th>
                <th>Event</th>
                <th>Publication</th>
                <th>Source status</th>
              </tr>
            </thead>
            <tbody>
              {events.data?.items.map((row) => (
                <tr key={row.id}>
                  <td>{row.symbol}</td>
                  <td>
                    <a className="text-link" href={row.source_url} target="_blank" rel="noreferrer">
                      {row.headline}
                    </a>
                  </td>
                  <td>{new Date(row.published_at).toLocaleString()}</td>
                  <td>{row.data_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}

export function SetupPage() {
  const { setUser } = useAlpha(),
    router = useRouter();
  const [form, setForm] = useState({ name: '', email: '', password: '', setup_key: '' });
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState('');
  useEffect(() => {
    const key = new URLSearchParams(location.hash.slice(1)).get('key');
    if (key) {
      setForm((v) => ({ ...v, setup_key: key }));
      history.replaceState(history.state, '', location.pathname);
    }
  }, []);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMessage('');
    try {
      setUser(await api<User>('/auth/bootstrap', form));
      setForm({ name: '', email: '', password: '', setup_key: '' });
      router.push('/connections');
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageTitle
        eyebrow="PRIVATE WORKSPACE"
        title="Set up your owner account."
        description="Create the account that manages your internal research workspace and data connections."
      />
      <Panel
        title="One-time owner setup"
        sub="Use the private setup link supplied with your deployment."
      >
        <form className="auth-form" onSubmit={submit}>
          <label className="field">
            Your name
            <input
              required
              maxLength={80}
              autoComplete="name"
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </label>
          <label className="field">
            Email
            <input
              type="email"
              required
              autoComplete="email"
              value={form.email}
              onChange={(e) => setForm({ ...form, email: e.target.value })}
            />
          </label>
          <label className="field">
            Password
            <input
              type="password"
              required
              minLength={16}
              maxLength={128}
              autoComplete="new-password"
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
            />
            <small>At least 16 characters. Save this in your password manager.</small>
          </label>
          <label className="field">
            Private setup key
            <input
              type="password"
              required
              minLength={32}
              autoComplete="off"
              value={form.setup_key}
              onChange={(e) => setForm({ ...form, setup_key: e.target.value })}
            />
          </label>
          <button className="btn primary" disabled={busy}>
            {busy ? 'Creating account…' : 'Create owner account'}
          </button>
          <Message value={message} />
        </form>
      </Panel>
      <Link href="/account" className="text-link">
        Already set up? Sign in
      </Link>
    </>
  );
}

type ProviderStatus = {
  active_market: { mode: string };
  upstox: { connected: boolean };
  synced_symbols: { symbol: string; retrieved_at: string }[];
};
type Job = { id: string; kind: string; status: string; error: string };
export function ConnectionsPage() {
  const { user } = useAlpha(),
    status = useQuery<ProviderStatus>(user?.role === 'admin' ? '/admin/providers' : null),
    jobs = useQuery<{ items: Job[] }>(user?.role === 'admin' ? '/admin/jobs' : null);
  const [token, setToken] = useState(''),
    [symbols, setSymbols] = useState('TCS, INFY, HCLTECH'),
    [attested, setAttested] = useState(false),
    [busy, setBusy] = useState(false),
    [message, setMessage] = useState('');
  async function action(task: () => Promise<unknown>, success: string) {
    setBusy(true);
    setMessage('');
    try {
      await task();
      setMessage(success);
      status.reload();
      jobs.reload();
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
          title="Data connections"
          description="Sign in to your owner account to manage source access."
        />
        <Link className="btn" href="/account">
          Sign in
        </Link>
      </>
    );
  return (
    <>
      <PageTitle
        eyebrow="INTERNAL DEVELOPMENT"
        title="Connect your research sources."
        description="Upstox access is restricted to your owner account. Synced observations replace the demo universe when you activate the source."
      />
      {status.error && <ErrorState message={status.error} retry={status.reload} />}
      <AISettingsPanel />
      <p>
        <Link className="text-link" href="/release">
          Release checks and source comparisons
        </Link>{' '}
        ·{' '}
        <Link className="text-link" href="/events">
          Manage company events and source references
        </Link>
      </p>
      <Panel
        title="Upstox"
        sub={
          status.data?.upstox.connected
            ? 'Token connected. Replace it here when it expires.'
            : 'Connect a valid access token with the required API entitlements.'
        }
      >
        <form
          className="auth-form"
          onSubmit={(e) => {
            e.preventDefault();
            void action(async () => {
              await api('/admin/providers/upstox/connect', {
                access_token: token,
                internal_development_only: attested,
              });
              setToken('');
            }, 'Upstox connected. Select companies to sync.');
          }}
        >
          <label className="field">
            Upstox access token
            <input
              type="password"
              autoComplete="off"
              required
              minLength={20}
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
            <small>
              Encrypted on the server. The saved token is never returned to the browser.
            </small>
          </label>
          <label className="checkbox">
            <input
              type="checkbox"
              required
              checked={attested}
              onChange={(e) => setAttested(e.target.checked)}
            />
            I have access for internal development and will use this connection internally.
          </label>
          <button className="btn primary" disabled={busy}>
            Save connection
          </button>
        </form>
      </Panel>
      <Panel
        title="Sync companies"
        sub="Import annual statements, ownership and daily price history. Missing fields stay unavailable."
      >
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            void action(async () => {
              const queued = await api<{ jobs: string[] }>('/admin/providers/upstox/sync', {
                symbols: symbols
                  .split(',')
                  .map((s) => s.trim().toUpperCase())
                  .filter(Boolean),
              });
              for (const id of queued.jobs) {
                setMessage(
                  `Syncing company ${queued.jobs.indexOf(id) + 1} of ${queued.jobs.length}…`,
                );
                await api(`/admin/providers/jobs/${id}/run`, {});
              }
            }, 'Sync complete. Review source coverage before activating.');
          }}
        >
          <label className="field wide">
            NSE symbols, separated by commas
            <input required value={symbols} onChange={(e) => setSymbols(e.target.value)} />
          </label>
          <button className="btn primary" disabled={busy || !status.data?.upstox.connected}>
            {busy ? 'Working…' : 'Sync selected companies'}
          </button>
        </form>
        <Message value={message} />
        <p className="small muted">
          Imported:{' '}
          {status.data?.synced_symbols.map((s) => s.symbol).join(', ') || 'No companies yet'}
        </p>
        <div className="panel-actions">
          <button
            className="btn primary"
            disabled={busy || !status.data?.synced_symbols.length}
            onClick={() =>
              void action(async () => {
                await api('/admin/providers/activate', { mode: 'upstox_internal' });
                location.assign('/');
              }, 'Source activated')
            }
          >
            Use Upstox internally
          </button>
          <button
            className="btn"
            disabled={busy}
            onClick={() =>
              void action(async () => {
                await api('/admin/providers/activate', { mode: 'demo' });
                location.assign('/');
              }, 'Demo activated')
            }
          >
            Use demo fixtures
          </button>
        </div>
        <p className="notice">
          Original statement publication dates and corporate action adjustments need independent
          review. Historical source backtests remain unavailable.
        </p>
      </Panel>
      <Panel title="Import jobs">
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Job</th>
                <th>Status</th>
                <th>Details</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {jobs.data?.items
                .filter((j) => j.kind === 'upstox_sync')
                .map((j) => (
                  <tr key={j.id}>
                    <td>{j.id.slice(0, 10)}</td>
                    <td>{j.status}</td>
                    <td>{j.error || '—'}</td>
                    <td>
                      {['pending', 'retry', 'running'].includes(j.status) && (
                        <button
                          className="btn"
                          disabled={busy}
                          onClick={() =>
                            void action(
                              () => api(`/admin/providers/jobs/${j.id}/run`, {}),
                              'Import request processed. Review the job status; active jobs keep their ten-minute lease.',
                            )
                          }
                        >
                          {j.status === 'running' ? 'Retry stalled import' : 'Run import'}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}

function AISettingsPanel() {
  const status = useQuery<{ enabled: boolean; authentication_available: boolean; model: string }>(
      '/research/ai/status',
    ),
    [sharing, setSharing] = useState(false),
    [spend, setSpend] = useState(false),
    [message, setMessage] = useState(''),
    [busy, setBusy] = useState(false);
  async function save(enabled: boolean) {
    setBusy(true);
    try {
      await api('/admin/ai', {
        enabled,
        sharing_authorized: sharing,
        billable_requests_authorized: spend,
      });
      status.reload();
      setMessage(
        enabled
          ? 'Model answers enabled. Choose the model option on each research request.'
          : 'Model answers disabled.',
      );
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Panel
      title="Grounded model answers"
      sub={`${status.data?.model || 'AI Gateway'} · ${status.data?.enabled ? 'Enabled' : 'Disabled'}`}
    >
      <p>
        Models receive your question and selected company metrics. Numeric values are rendered from
        the retrieved source observations; model claims must cite those observations.
      </p>
      <p className="small muted">
        Gateway authentication:{' '}
        {status.data?.authentication_available
          ? 'Available on this server'
          : 'Configure AI_GATEWAY_API_KEY privately, or deploy with Vercel OIDC'}
        . Live model requests have not been verified during this build. Gateway account
        verification, credits and spending limits may need setup.
      </p>
      <form
        className="auth-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save(true);
        }}
      >
        <label className="checkbox">
          <input
            type="checkbox"
            required
            checked={sharing}
            onChange={(e) => setSharing(e.target.checked)}
          />
          I authorize sending the selected metrics and my research question to AI Gateway and its
          model provider.
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            required
            checked={spend}
            onChange={(e) => setSpend(e.target.checked)}
          />
          I authorize billable model requests under my Gateway account and will configure its
          spending limit.
        </label>
        <div className="panel-actions">
          <button className="btn primary" disabled={busy || !status.data?.authentication_available}>
            Enable model answers
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => void save(false)}>
            Disable model answers
          </button>
        </div>
        <Message value={message} />
      </form>
    </Panel>
  );
}

export function SecurityPage() {
  const { user, setUser } = useAlpha(),
    state = useQuery<{ email_verified: boolean; mfa_enabled: boolean; email_delivery: string }>(
      user ? '/account/security' : null,
    );
  const [password, setPassword] = useState(''),
    [code, setCode] = useState(''),
    [secret, setSecret] = useState(''),
    [recovery, setRecovery] = useState<string[]>([]),
    [message, setMessage] = useState(''),
    [busy, setBusy] = useState(false);
  async function action(task: () => Promise<void>) {
    setBusy(true);
    setMessage('');
    try {
      await task();
      state.reload();
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!user)
    return (
      <Link className="btn" href="/account">
        Sign in to manage security
      </Link>
    );
  return (
    <>
      <PageTitle
        title="Account security"
        description="Protect your account with an authenticator and keep recovery codes in a safe place."
      />
      <Panel title="Email verification">
        <p>
          {state.data?.email_verified
            ? 'Your email is verified.'
            : 'Your email has not been verified.'}
        </p>
        <p className="small muted">Delivery: {state.data?.email_delivery || 'Checking…'}</p>
        <button
          className="btn"
          disabled={busy || state.data?.email_verified}
          onClick={() =>
            void action(async () => {
              await api('/auth/verification/request', {});
              setMessage('Verification link sent through the configured delivery channel.');
            })
          }
        >
          Send verification link
        </button>
      </Panel>
      <Panel
        title="Two-factor authentication"
        sub={
          state.data?.mfa_enabled
            ? 'Authenticator enabled'
            : 'Add a TOTP authenticator such as your password manager.'
        }
      >
        <form
          className="auth-form"
          onSubmit={(e) => {
            e.preventDefault();
            void action(async () => {
              if (state.data?.mfa_enabled) {
                await api('/account/mfa/disable', { password, code });
                setPassword('');
                setCode('');
                setUser(null);
                location.assign('/account');
              } else if (secret) {
                const value = await api<{ recovery_codes: string[] }>('/account/mfa/confirm', {
                  code,
                });
                setRecovery(value.recovery_codes);
                setSecret('');
                setPassword('');
                setCode('');
                setMessage('MFA enabled. Save your one-use recovery codes now.');
              } else {
                const value = await api<{ secret: string }>('/account/mfa/enroll', { password });
                setSecret(value.secret);
                setPassword('');
              }
            });
          }}
        >
          {!secret && (
            <label className="field">
              Current password
              <input
                type="password"
                autoComplete="current-password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
          )}
          {secret && (
            <div className="notice">
              <p>Add this setup key to your authenticator:</p>
              <code className="secret-value">{secret}</code>
            </div>
          )}
          {(secret || state.data?.mfa_enabled) && (
            <label className="field">
              Authenticator {state.data?.mfa_enabled ? 'or recovery ' : ''}code
              <input
                required
                autoComplete="one-time-code"
                maxLength={64}
                value={code}
                onChange={(e) => setCode(e.target.value)}
              />
            </label>
          )}
          <button className="btn primary" disabled={busy || user.demo}>
            {state.data?.mfa_enabled
              ? 'Disable MFA and sign out'
              : secret
                ? 'Confirm authenticator'
                : 'Set up authenticator'}
          </button>
        </form>
        {recovery.length > 0 && (
          <div className="notice">
            <p>Save these codes now. Each works once and replaces an authenticator code.</p>
            <pre>{recovery.join('\n')}</pre>
            <button className="btn" onClick={() => setRecovery([])}>
              I have saved my recovery codes
            </button>
          </div>
        )}
      </Panel>
      <Message value={message} />
    </>
  );
}

export function AccountActionPage({ kind }: { kind: string }) {
  const [token, setToken] = useState(''),
    [email, setEmail] = useState(''),
    [password, setPassword] = useState(''),
    [code, setCode] = useState(''),
    [message, setMessage] = useState(''),
    [busy, setBusy] = useState(false);
  useEffect(() => {
    const value = new URLSearchParams(location.hash.slice(1)).get('token');
    if (value) {
      setToken(value);
      history.replaceState(history.state, '', location.pathname);
    }
  }, []);
  const verify = kind === 'verify-email',
    request = kind === 'forgot-password';
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api(
        request
          ? '/auth/password/request'
          : verify
            ? '/auth/verification/confirm'
            : '/auth/password/reset',
        request ? { email } : verify ? { token } : { token, password, totp_code: code },
      );
      setMessage(
        request
          ? 'If your account exists, check your configured email delivery channel.'
          : verify
            ? 'Email verified.'
            : 'Password updated. Sign in with your new password.',
      );
      setToken('');
      setPassword('');
      setCode('');
    } catch (e) {
      setMessage((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageTitle
        title={
          request ? 'Reset your password' : verify ? 'Verify your email' : 'Choose a new password'
        }
        description="Account links expire after 30 minutes and can be used once."
      />
      <Panel>
        <form className="auth-form" onSubmit={submit}>
          {request ? (
            <label className="field">
              Account email
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </label>
          ) : (
            <label className="field">
              One-use token
              <input
                type="password"
                required
                autoComplete="off"
                value={token}
                onChange={(e) => setToken(e.target.value)}
              />
            </label>
          )}
          {!request && !verify && (
            <>
              <label className="field">
                New password
                <input
                  type="password"
                  required
                  minLength={12}
                  maxLength={128}
                  autoComplete="new-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
              <label className="field">
                Authenticator or recovery code, if enabled
                <input
                  autoComplete="one-time-code"
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                />
              </label>
            </>
          )}
          <button className="btn primary" disabled={busy}>
            {request ? 'Send reset link' : verify ? 'Verify email' : 'Update password'}
          </button>
          <Message value={message} />
        </form>
      </Panel>
      <Link className="text-link" href="/account">
        Return to sign in
      </Link>
    </>
  );
}

type SavedScore = {
  id: string;
  symbol: string;
  created_at: string;
  snapshot: { score: number | null; coverage: number; model: string; as_of: string };
};
export function HistoryPage() {
  const { user, notify } = useAlpha(),
    [symbol, setSymbol] = useState('TCS'),
    [selected, setSelected] = useState('TCS'),
    history = useQuery<{
      items: SavedScore[];
      changes: { factor: string; change: number }[];
      note: string;
    }>(user ? `/research/history?symbol=${encodeURIComponent(selected)}` : null);
  return (
    <>
      <PageTitle
        title="Research score history"
        description="Save the score you observe today and compare factor contributions over time."
      />
      <Panel title="Saved observations">
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            setSelected(symbol.trim().toUpperCase());
          }}
        >
          <label className="field">
            Symbol
            <input required value={symbol} onChange={(e) => setSymbol(e.target.value)} />
          </label>
          <button className="btn">View history</button>
          <button
            type="button"
            className="btn primary"
            onClick={() =>
              api('/research/snapshots', { symbol: selected })
                .then(() => {
                  history.reload();
                  notify('Score observation saved');
                })
                .catch((e) => notify(e.message))
            }
          >
            Save current score
          </button>
        </form>
        {history.error && <ErrorState message={history.error} />}
        <p className="small muted">{history.data?.note}</p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Saved</th>
                <th>Model</th>
                <th>Score</th>
                <th>Coverage</th>
              </tr>
            </thead>
            <tbody>
              {history.data?.items.map((row) => (
                <tr key={row.id}>
                  <td>{new Date(row.created_at).toLocaleString()}</td>
                  <td>{row.snapshot.model}</td>
                  <td>{number(row.snapshot.score)}</td>
                  <td>{number(row.snapshot.coverage * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {history.data?.changes.map((c) => (
          <p key={c.factor}>
            {c.factor}: {number(c.change)} contribution points
          </p>
        ))}
      </Panel>
    </>
  );
}
