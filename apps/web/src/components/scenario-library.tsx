'use client';

import { useRef, useState } from 'react';
import { api, percent } from '@/lib/api';
import type { SavedScenario, StressPreview } from '@/lib/review-types';
import { ErrorState, Loading, Panel } from './shared';

const path = '/portfolio-review/scenarios';
type Library = { items: SavedScenario[]; limit: number };

export default function ScenarioLibrary({
  library,
  loading,
  error,
  reload,
  preview,
  sectors,
  busy,
  onLoad,
}: {
  library: Library | null;
  loading: boolean;
  error: string;
  reload: () => void;
  preview: StressPreview | null;
  sectors: string[];
  busy: boolean;
  onLoad: (scenario: SavedScenario) => void;
}) {
  const [name, setName] = useState('');
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState('');
  const [actionError, setActionError] = useState('');
  const [confirmation, setConfirmation] = useState('');
  const lastSave = useRef<{ key: string; requestId: string } | null>(null);
  const full = !!library && library.items.length >= library.limit;

  async function change(work: () => Promise<void>) {
    if (pending || busy) return;
    setPending(true);
    setActionError('');
    setMessage('');
    try {
      await work();
      reload();
    } catch (failure) {
      setActionError((failure as Error).message);
    } finally {
      setPending(false);
    }
  }

  function save(event: React.FormEvent) {
    event.preventDefault();
    if (!preview || !name.trim() || full) return;
    const { market_shock_pct, sector_shocks } = preview.assumptions;
    const payload = { name: name.trim(), market_shock_pct, sector_shocks };
    const key = JSON.stringify(payload);
    if (lastSave.current?.key !== key) lastSave.current = { key, requestId: crypto.randomUUID() };
    const request_id = lastSave.current.requestId;
    void change(async () => {
      const saved = await api<SavedScenario>(path, { ...payload, request_id });
      lastSave.current = null;
      setName('');
      setMessage(`Saved “${saved.name}”.`);
    });
  }

  return (
    <Panel
      title="Saved scenarios"
      sub="Save a named set of moves and load it into a fresh preview."
      className="scenario-library"
    >
      <div className="scenario-library-content">
        {loading && <Loading />}
        {error && <ErrorState message={error} retry={reload} />}
        {library && (
          <>
            {preview && !full && (
              <form onSubmit={save} className="scenario-save-form">
                <label className="field">
                  Scenario name
                  <input
                    aria-label="Scenario name"
                    required
                    maxLength={80}
                    value={name}
                    disabled={busy || pending}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="e.g. Banks down, IT steady"
                  />
                </label>
                <button className="btn primary" disabled={busy || pending || !name.trim()}>
                  Save assumptions
                </button>
              </form>
            )}
            {full && (
              <p className="review-small-note">
                You have {library.limit} saved scenarios. Remove one to save another.
              </p>
            )}
            {!preview && !full && (
              <p className="review-small-note">Run a scenario preview to save its assumptions.</p>
            )}
            {!library.items.length && <p className="review-small-note">No saved scenarios yet.</p>}
            <ul className="scenario-library-list">
              {library.items.map((item) => {
                const overrides = Object.entries(item.sector_shocks);
                const missing = overrides.filter(([sector]) => !sectors.includes(sector));
                const removing = confirmation === item.request_id;
                return (
                  <li key={item.request_id}>
                    <strong>{item.name}</strong>
                    <p>
                      Market move {percent(item.market_shock_pct)}
                      {overrides.map(([sector, move]) => ` · ${sector} ${percent(move)}`)}
                    </p>
                    {!!missing.length && (
                      <p>
                        Overrides without matching holdings:{' '}
                        {missing.map(([sector]) => sector).join(', ')}.
                      </p>
                    )}
                    <div className="review-actions">
                      <button
                        className="btn"
                        type="button"
                        disabled={busy || pending}
                        onClick={() => onLoad(item)}
                      >
                        {missing.length ? 'Load available moves' : 'Load assumptions'}
                      </button>
                      <button
                        className="btn"
                        type="button"
                        disabled={busy || pending}
                        aria-label={`${removing ? 'Confirm removal of' : 'Remove saved scenario'} ${item.name}`}
                        onClick={() => {
                          if (!removing) {
                            setConfirmation(item.request_id);
                            return;
                          }
                          void change(async () => {
                            await api(path + '/' + item.request_id, undefined, 'DELETE');
                            setConfirmation('');
                            setMessage(`Removed “${item.name}”.`);
                          });
                        }}
                      >
                        {removing ? 'Confirm removal' : 'Remove'}
                      </button>
                      {removing && (
                        <button
                          className="btn"
                          type="button"
                          disabled={pending}
                          onClick={() => setConfirmation('')}
                        >
                          Cancel
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
        {message && <p role="status">{message}</p>}
        {actionError && <p role="alert">{actionError}</p>}
      </div>
    </Panel>
  );
}
