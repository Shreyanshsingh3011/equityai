'use client';
import { useEffect, useState } from 'react';
import { Download, RefreshCw } from 'lucide-react';
import { api } from '@/lib/api';
import { Panel, Loading, Empty, ErrorState } from './shared';
import { SourceEvidence, type Source } from './earnings-workspace';

type RetainedNote = {
  id: string;
  stance: string;
  interpretation: string;
  as_of: string;
  status: string;
  evidence_current: boolean;
  source: Source;
};
type Event = {
  kind: string;
  message: string;
  previous: RetainedNote | null;
  current: RetainedNote | null;
};
type ChangeReport = {
  title: string;
  status: string;
  message: string;
  baseline_available: boolean;
  baseline_at: string | null;
  compared_at: string;
  counts: Record<string, number>;
  cells: {
    symbol: string;
    question_key: string;
    label: string;
    before: { active: number; current: number };
    after: { active: number; current: number };
    events: Event[];
  }[];
  history_changed: boolean;
  unexplained_version_change: boolean;
  changed_cells: number;
  needs_review: boolean;
  notice: string;
  disclaimer: string;
  content_hash: string;
};
const labels: Record<string, string> = {
  added: 'Added evidence',
  corrected: 'Corrected note',
  withdrawn: 'Withdrawn note',
  removed: 'Removed evidence',
  note_changed: 'Changed note record',
  eligibility_lost: 'Evidence link needs review',
  eligibility_restored: 'Evidence link current again',
};
export default function EvidenceChanges({
  id,
  version,
  symbols,
  onRefreshBoard,
}: {
  id: string;
  version: string;
  symbols: string[];
  onRefreshBoard: () => void;
}) {
  const [data, setData] = useState<ChangeReport | null>(null),
    [error, setError] = useState(''),
    [loading, setLoading] = useState(true),
    [scope, setScope] = useState('all'),
    [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setData(null);
    setError('');
    setLoading(true);
    api<ChangeReport>('/research-boards/' + id + '/changes', { expected_version: version })
      .then((value) => {
        if (active) setData(value);
      })
      .catch((e) => {
        if (active) setError(e.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [id, version, revision]);
  function download() {
    if (!data) return;
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
    );
    const a = document.createElement('a');
    a.href = url;
    a.download = 'equityai-private-evidence-changes.json';
    a.click();
    URL.revokeObjectURL(url);
  }
  const cells = data?.cells.filter((c) => scope === 'all' || c.symbol === scope) || [];
  const time = (value: string) =>
    new Date(value).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) + ' IST';
  return (
    <Panel
      title="Evidence changes since your conclusion"
      sub="See what changed in your recorded research. These are review cues, not company news or trading instructions."
    >
      <div className="changes-toolbar">
        <label className="field">
          View company
          <select
            aria-label="Change review company"
            value={scope}
            onChange={(e) => setScope(e.target.value)}
          >
            <option value="all">All board companies</option>
            {symbols.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>
        <div className="earnings-actions">
          <button className="btn" disabled={loading} onClick={() => setRevision((v) => v + 1)}>
            <RefreshCw size={15} />
            Reload comparison
          </button>
          <button className="btn" onClick={onRefreshBoard}>
            Refresh board
          </button>
          {data && (
            <button className="btn" onClick={download}>
              <Download size={15} />
              Full board receipt
            </button>
          )}
        </div>
      </div>
      {loading ? (
        <Loading />
      ) : error ? (
        <ErrorState message={error} retry={onRefreshBoard} />
      ) : (
        data && (
          <div className="changes-body">
            <p className="small muted">
              {data.baseline_at ? 'Latest conclusion: ' + time(data.baseline_at) + ' · ' : ''}
              Compared: {time(data.compared_at)}
            </p>
            {!data.baseline_available ? (
              <Empty title="A detailed baseline is not available yet." description={data.message} />
            ) : (
              <>
                <p className="notice" role="status">
                  {data.message}
                </p>
                <div className="changes-counts" aria-label="Full board change totals">
                  <span className="small muted">Full board totals</span>
                  {Object.entries(data.counts)
                    .filter(([, n]) => n > 0)
                    .map(([kind, n]) => (
                      <span className="changes-count" key={kind}>
                        {labels[kind]} <strong>{n}</strong>
                      </span>
                    ))}
                  {Object.values(data.counts).every((n) => n === 0) && (
                    <span className="changes-count">No active-note differences</span>
                  )}
                </div>
                {data.history_changed && (
                  <p className="notice">
                    Retained inactive history also changed. This is a snapshot comparison, not a
                    complete event log.
                  </p>
                )}
                {data.unexplained_version_change && (
                  <p className="notice">
                    The evidence version changed without a retained detailed difference. No specific
                    cause is inferred.
                  </p>
                )}
                {cells.length ? (
                  cells.map((c) => (
                    <section className="change-cell" key={c.symbol + ':' + c.question_key}>
                      <div className="change-cell-heading">
                        <h3>
                          {c.symbol} · {c.label}
                        </h3>
                        <p className="small muted">
                          At conclusion: {c.before.active} active / {c.before.current} current ·
                          Now: {c.after.active} active / {c.after.current} current
                        </p>
                      </div>
                      {c.events.map((event, i) => (
                        <article className="change-event" key={event.kind + ':' + i}>
                          <strong className="change-kind">{labels[event.kind]}</strong>
                          <p>{event.message}</p>
                          {(event.previous || event.current) && (
                            <details>
                              <summary>Inspect retained notes & sources</summary>
                              <div className="change-note-pair">
                                {event.previous && (
                                  <Note
                                    title="Original note · retained history"
                                    note={event.previous}
                                  />
                                )}
                                {event.current && (
                                  <Note title="Current active note" note={event.current} />
                                )}
                              </div>
                            </details>
                          )}
                        </article>
                      ))}
                    </section>
                  ))
                ) : (
                  <Empty
                    title={
                      data.status === 'unchanged'
                        ? 'Your active evidence is unchanged.'
                        : 'No changed cells for this company.'
                    }
                    description="The comparison uses retained records from the latest supported baseline. Review dates and history cues may still need attention."
                  />
                )}
              </>
            )}
            <p className="notice">
              {data.notice} {data.disclaimer}
            </p>
            <p className="small muted">
              Receipts include the full board, regardless of the view filter. Downloads contain
              private excerpts and do not update after deletion or later changes.
            </p>
          </div>
        )
      )}
    </Panel>
  );
}
function Note({ title, note }: { title: string; note: RetainedNote }) {
  return (
    <div className="change-retained">
      <h4>{title}</h4>
      <span className="small muted">
        Personal interpretation · {note.stance} · as of {note.as_of} · {note.status}
      </span>
      <p className="change-text">{note.interpretation}</p>
      {!note.evidence_current && (
        <p className="notice">This retained evidence currently needs review.</p>
      )}
      <SourceEvidence source={note.source} />
    </div>
  );
}
