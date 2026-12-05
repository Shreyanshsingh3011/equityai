'use client';

import { memo, useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Sparkles,
  Send,
  TrendingUp,
  TrendingDown,
  ShieldCheck,
  SlidersHorizontal,
  ChartNoAxesCombined,
  ArrowUpRight,
} from 'lucide-react';
import { api, number } from '@/lib/api';
import { filingDate } from '@/lib/issuer-filings';
import { Panel, useAlpha, useQuery } from './shared';
import { QuarterSources, type QuarterlyEvidence } from './quarterly-evidence';

type Rule = { metric_id: string; operator: 'gte' | 'lte'; threshold: number };
type Settings = {
  dataset_version: string;
  as_of: string;
  defaults: Rule[];
  metrics: { id: string; name: string; unit: string }[];
  disclaimer: string;
};
type Evidence = {
  id: string;
  evidence_id: string;
  name: string;
  value: number | null;
  unit: string;
  formula: string;
  validity_status: string;
  reason: string | null;
  period_end: string | null;
  as_of: string | null;
  source_refs: string[];
  source_snapshot_id: string | null;
};
type Factor = {
  factor: string;
  score: number | null;
  coverage: number;
  weight: number;
  effective_weight: number;
  contribution: number;
  stance: string;
  evidence_ids: string[];
};
type Answer = {
  symbol: string;
  conversation_id: string;
  request_id: string;
  id: string;
  question: string;
  answer: string[];
  generated_at: string;
  as_of: string;
  dataset_version: string;
  data_status: string;
  illustrative: boolean;
  view: string;
  disclaimer: string;
  evidence_hash: string;
  evidence: Evidence[];
  factors: Factor[];
  limitations: string[];
  quarterly_evidence?: { asOf: string; quarter: QuarterlyEvidence | null };
  parameters: {
    horizon: string;
    bullish_above: number;
    bearish_below: number;
    minimum_coverage: number;
    criteria_status: string;
    criteria: (Rule & {
      name: string;
      value: number | null;
      unit: string;
      result: string;
      reason: string | null;
      evidence_id: string;
    })[];
  };
};
const prompts = [
  'Why a buy case?',
  'Why a sell case?',
  'What are the risks?',
  'Explain the applied parameters',
  'Explain valuation',
  'Explain simply',
  'Compare with the previous quarter',
];
const promptIcons = [
  TrendingUp,
  TrendingDown,
  ShieldCheck,
  SlidersHorizontal,
  ChartNoAxesCombined,
  Sparkles,
  ChartNoAxesCombined,
];
const promptHints = [
  'Explore the strengths',
  'Challenge the thesis',
  'Know the downside',
  'See what drives the score',
  'Put the price in context',
  'Understand the terms',
  'Check whether quarterly evidence exists',
];
const EvidenceAnswer = memo(function EvidenceAnswer({ answer }: { answer: Answer }) {
  if (answer.quarterly_evidence) {
    const evidence = answer.quarterly_evidence;
    return (
      <article className="stock-chat-answer" aria-label="Earnings comparison">
        <div className="assistant-brand">
          <span>
            <Sparkles size={16} aria-hidden="true" />
          </span>
          <strong>EquityAI</strong>
          <small>Filings and broker previews</small>
        </div>
        {answer.answer.map((text, index) => (
          <p key={index}>{text}</p>
        ))}
        {evidence.quarter ? <QuarterSources quarter={evidence.quarter} /> : null}
        <p className="small muted">Evidence available as of {filingDate(evidence.asOf)}.</p>
        <p className="stock-chat-risk">{answer.disclaimer}</p>
      </article>
    );
  }
  return (
    <article className="stock-chat-answer" aria-label="Research answer">
      <div className="assistant-brand">
        <span>
          <Sparkles size={16} />
        </span>
        <strong>EquityAI</strong>
        <small>{answer.illustrative ? 'Sample data' : 'Internal data'}</small>
      </div>
      <p className="eyebrow">
        {answer.illustrative ? 'SYNTHETIC · ILLUSTRATIVE' : 'INTERNAL SOURCE DATA'} ·{' '}
        {answer.view.replaceAll('_', ' ')}
      </p>
      {answer.answer.map((text, i) => (
        <p key={i}>{text}</p>
      ))}
      <details>
        <summary>Applied parameters and results</summary>
        <p>
          {answer.parameters.horizon === 'long_term' ? 'Long-term' : 'Swing'} model · bullish score
          ≥ {answer.parameters.bullish_above}; bearish score ≤ {answer.parameters.bearish_below};
          required factor coverage {number(answer.parameters.minimum_coverage * 100)}%. Values
          between the thresholds are mixed. Unavailable scores remain insufficient evidence.
        </p>
        <div className="table-scroll">
          <table>
            <caption>
              Your criteria · {answer.parameters.criteria_status.replaceAll('_', ' ')}
            </caption>
            <thead>
              <tr>
                <th>Parameter</th>
                <th>Required</th>
                <th>Observed</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {answer.parameters.criteria.map((r) => (
                <tr key={r.metric_id}>
                  <td>{r.name}</td>
                  <td>
                    {r.operator === 'gte' ? '≥' : '≤'} {number(r.threshold)} {r.unit}
                  </td>
                  <td>
                    {number(r.value)} {r.unit}
                  </td>
                  <td>
                    {r.result}
                    {r.reason && (
                      <small className="muted"> · {r.reason.replaceAll('_', ' ')}</small>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="table-scroll">
          <table>
            <caption>Actual model weights and contributions</caption>
            <thead>
              <tr>
                <th>Factor</th>
                <th>Score</th>
                <th>Base weight</th>
                <th>Effective weight</th>
                <th>Contribution</th>
                <th>Coverage</th>
              </tr>
            </thead>
            <tbody>
              {answer.factors.map((f) => (
                <tr key={f.factor}>
                  <td>
                    {f.factor} · {f.stance}
                  </td>
                  <td>{number(f.score)}/100</td>
                  <td>{number(f.weight * 100)}%</td>
                  <td>{number(f.effective_weight * 100)}%</td>
                  <td>{number(f.contribution)} points</td>
                  <td>{number(f.coverage * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted">
          Weights are rebalanced across available factors. Factor scores compare available sector
          peers; selected filter results are a separate test.
        </p>
      </details>
      <details>
        <summary>Data, formulas and source references ({answer.evidence.length})</summary>
        <p className="small muted">
          Analysis cutoff {answer.as_of} · source version {answer.dataset_version}. Each observation
          retains its financial period and price session; those dates can differ.
        </p>
        {answer.evidence.map((row) => (
          <details className="stock-chat-evidence" key={row.id}>
            <summary>
              {row.evidence_id} · {row.name}: {number(row.value)} {row.unit}
            </summary>
            <p>Formula: {row.formula}</p>
            <p>
              Financial period: {row.period_end || 'unavailable'} · price session:{' '}
              {row.as_of || 'unavailable'}
            </p>
            <p>
              Status: {row.validity_status}
              {row.reason ? ' · ' + row.reason : ''}
            </p>
            <ul>
              {row.source_refs.map((ref) => (
                <li key={ref}>
                  <code>{ref}</code>
                </li>
              ))}
            </ul>
            {row.source_snapshot_id && (
              <p>
                Immutable snapshot: <code>{row.source_snapshot_id}</code>
              </p>
            )}
          </details>
        ))}
        <p className="small muted">
          Saved evidence receipt: <code>{answer.evidence_hash}</code> ·{' '}
          {new Date(answer.generated_at).toLocaleString()}
        </p>
      </details>
      <details>
        <summary>Missing evidence and limitations</summary>
        <ul>
          {answer.limitations.map((v, i) => (
            <li key={i}>{v}</li>
          ))}
        </ul>
      </details>
      <p className="stock-chat-risk">{answer.disclaimer}</p>
      <Link className="btn" href={`/documents?symbol=${encodeURIComponent(answer.symbol)}`}>
        Company document room <ArrowUpRight size={14} />
      </Link>
      <Link
        className="btn"
        href={`/research-changes?symbol=${encodeURIComponent(answer.symbol)}&after_id=${encodeURIComponent(answer.id)}`}
      >
        Compare with earlier research <ArrowUpRight size={14} />
      </Link>
      <Link
        className="btn"
        href={`/journal?symbol=${encodeURIComponent(answer.symbol)}&evidence_id=${encodeURIComponent(answer.id)}`}
      >
        Save to research journal <ArrowUpRight size={14} />
      </Link>
      <a
        className="btn"
        href={`/api/v1/stock-chat/conversations/${encodeURIComponent(answer.conversation_id)}/evidence/${encodeURIComponent(answer.request_id)}`}
        download
      >
        Download this answer’s evidence
      </a>
    </article>
  );
});

export default function StockChat({ symbol, draft = '' }: { symbol: string; draft?: string }) {
  const { user, ensureSession } = useAlpha(),
    settings = useQuery<Settings>('/stock-chat/parameters');
  const [conversation, setConversation] = useState(''),
    [turns, setTurns] = useState<Answer[]>([]),
    [question, setQuestion] = useState(''),
    [busy, setBusy] = useState(false),
    [error, setError] = useState('');
  const [rules, setRules] = useState<Rule[]>([]),
    [horizon, setHorizon] = useState('long_term'),
    [bullish, setBullish] = useState(65),
    [bearish, setBearish] = useState(35),
    [coverage, setCoverage] = useState(70);
  const inFlight = useRef(false),
    defaultsInitialized = useRef(false),
    composer = useRef<HTMLTextAreaElement>(null),
    latest = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (draft) {
      setQuestion(draft);
      composer.current?.focus();
    }
  }, [draft]);
  useEffect(() => {
    latest.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [turns]);
  const [historyPage, setHistoryPage] = useState<string[]>([]),
    [historyStatus, setHistoryStatus] = useState('');
  const saved = useQuery<{
    items: {
      conversation_id: string;
      symbol: string;
      last_question: string;
      turn_count: number;
      updated_at: string;
    }[];
    next_cursor: string | null;
  }>(
    user
      ? `/stock-chat/conversations?symbol=${encodeURIComponent(symbol)}${historyPage.length ? '&before=' + encodeURIComponent(historyPage.at(-1)!) : ''}`
      : null,
  );
  useEffect(() => {
    setConversation(crypto.randomUUID());
    setTurns([]);
  }, [symbol]);
  useEffect(() => {
    if (settings.data && !defaultsInitialized.current) {
      defaultsInitialized.current = true;
      setRules(settings.data.defaults);
    }
  }, [settings.data]);
  const reopen = useCallback(
    async (id: string) => {
      if (inFlight.current) return;
      inFlight.current = true;
      setBusy(true);
      setError('');
      setHistoryStatus('');
      try {
        const result = await api<{ items: Answer[]; evidence_verified: boolean }>(
          `/stock-chat/conversations/${encodeURIComponent(id)}`,
        );
        if (
          !result.evidence_verified ||
          !result.items.length ||
          result.items.some((turn) => turn.symbol !== symbol)
        )
          throw Error('This conversation is unavailable for this company.');
        const last = result.items.at(-1)!;
        defaultsInitialized.current = true;
        setConversation(id);
        setTurns(result.items);
        setQuestion('');
        setRules(
          last.parameters.criteria.map(({ metric_id, operator, threshold }) => ({
            metric_id,
            operator,
            threshold,
          })),
        );
        setHorizon(last.parameters.horizon);
        setBullish(last.parameters.bullish_above);
        setBearish(last.parameters.bearish_below);
        setCoverage(last.parameters.minimum_coverage * 100);
        setHistoryStatus(
          'Saved evidence verified. The last applied parameters have been restored. New questions use the currently active source version.',
        );
      } catch (e) {
        setError((e as Error).message);
      } finally {
        inFlight.current = false;
        setBusy(false);
      }
    },
    [symbol],
  );
  const openedLink = useRef('');
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('conversation');
    if (!user || !id || openedLink.current === id) return;
    openedLink.current = id;
    void reopen(id);
  }, [user, reopen]);
  async function ask(text: string) {
    if (!text.trim() || !settings.data || inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      if (![bullish, bearish, coverage, ...rules.map((r) => r.threshold)].every(Number.isFinite))
        throw Error('Enter a valid number for every parameter.');
      await ensureSession();
      const id = conversation || crypto.randomUUID();
      setConversation(id);
      const result = await api<Answer>('/stock-chat/messages', {
        conversation_id: id,
        request_id: crypto.randomUUID(),
        symbol,
        question: text,
        dataset_version: settings.data.dataset_version,
        as_of: settings.data.as_of,
        horizon,
        bullish_above: bullish,
        bearish_below: bearish,
        minimum_coverage: coverage / 100,
        criteria: rules,
      });
      setTurns((previous) => [...previous, result]);
      saved.reload();
      setHistoryPage([]);
      setQuestion((previous) => (previous === text ? '' : previous));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  function changeRule(index: number, value: Partial<Rule>) {
    setRules((previous) => previous.map((rule, i) => (i === index ? { ...rule, ...value } : rule)));
  }
  return (
    <section
      className={`stock-chat ${turns.length ? 'has-conversation' : 'is-empty'}`}
      aria-label={`${symbol} evidence chat`}
    >
      <Panel
        title={`Ask about ${symbol}`}
        sub="A clearer view of the buy case, the sell case, and everything in between."
      >
        <div className="stock-chat-body">
          {settings.error && <p role="alert">{settings.error}</p>}
          <div className="chat-tools">
            <details className="stock-chat-history">
              <summary>Saved conversations for {symbol}</summary>
              {!user && (
                <p className="muted">Start a chat or sign in to see your saved conversations.</p>
              )}
              {saved.error && <p role="alert">{saved.error}</p>}
              {user && saved.loading && <p role="status">Loading saved conversations…</p>}
              {user && !saved.loading && !saved.error && !saved.data?.items.length && (
                <p>No saved conversations on this page.</p>
              )}
              {saved.data?.items.map((item) => (
                <div className="stock-chat-actions" key={item.conversation_id}>
                  <button
                    className="btn"
                    disabled={busy}
                    aria-label={`Reopen conversation: ${item.last_question}`}
                    onClick={() => void reopen(item.conversation_id)}
                  >
                    {item.last_question.slice(0, 100)}
                  </button>
                  <span className="small muted">
                    {item.turn_count}/20 turns · {new Date(item.updated_at).toLocaleString()}
                  </span>
                </div>
              ))}
              {user && (
                <div className="stock-chat-actions">
                  <button
                    className="btn"
                    disabled={busy || !historyPage.length}
                    onClick={() => setHistoryPage((previous) => previous.slice(0, -1))}
                  >
                    Newer conversations
                  </button>
                  <button
                    className="btn"
                    disabled={busy || !saved.data?.next_cursor}
                    onClick={() => {
                      if (saved.data?.next_cursor)
                        setHistoryPage((previous) => [...previous, saved.data!.next_cursor!]);
                    }}
                  >
                    Older conversations
                  </button>
                  <button
                    className="btn"
                    disabled={busy}
                    onClick={() => {
                      setHistoryPage([]);
                      saved.reload();
                    }}
                  >
                    Refresh saved chats
                  </button>
                </div>
              )}
            </details>
            {historyStatus && <p role="status">{historyStatus}</p>}
            <details className="stock-chat-settings">
              <summary>Applied parameters · inspect or change</summary>
              <p className="small muted">
                Illustrative defaults, not validated trading thresholds. Apply changes to generate a
                fresh answer; earlier answers retain their original parameters. Enter each metric
                threshold in the displayed unit.
              </p>
              <div className="stock-chat-models">
                <label className="field">
                  Chat research horizon
                  <select
                    value={horizon}
                    disabled={busy}
                    onChange={(e) => setHorizon(e.target.value)}
                  >
                    <option value="long_term">Long-term fundamentals</option>
                    <option value="swing">Swing research</option>
                  </select>
                </label>
                <label className="field">
                  Bullish score at least
                  <input
                    type="number"
                    min="1"
                    max="100"
                    required
                    value={Number.isFinite(bullish) ? bullish : ''}
                    disabled={busy}
                    onChange={(e) => setBullish(e.target.valueAsNumber)}
                  />
                </label>
                <label className="field">
                  Bearish score at most
                  <input
                    type="number"
                    min="0"
                    max="99"
                    required
                    value={Number.isFinite(bearish) ? bearish : ''}
                    disabled={busy}
                    onChange={(e) => setBearish(e.target.valueAsNumber)}
                  />
                </label>
                <label className="field">
                  Minimum factor coverage (%)
                  <input
                    type="number"
                    min="60"
                    max="100"
                    required
                    value={Number.isFinite(coverage) ? coverage : ''}
                    disabled={busy}
                    onChange={(e) => setCoverage(e.target.valueAsNumber)}
                  />
                </label>
              </div>
              {rules.map((rule, i) => (
                <div className="stock-chat-rule" key={i}>
                  <label className="field">
                    Parameter {i + 1}
                    <select
                      value={rule.metric_id}
                      disabled={busy}
                      onChange={(e) => changeRule(i, { metric_id: e.target.value })}
                    >
                      {settings.data?.metrics.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name} ({m.unit})
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    Comparison {i + 1}
                    <select
                      value={rule.operator}
                      disabled={busy}
                      onChange={(e) =>
                        changeRule(i, { operator: e.target.value as Rule['operator'] })
                      }
                    >
                      <option value="gte">At least (≥)</option>
                      <option value="lte">At most (≤)</option>
                    </select>
                  </label>
                  <label className="field">
                    Threshold {i + 1}
                    <input
                      type="number"
                      step="any"
                      required
                      value={Number.isFinite(rule.threshold) ? rule.threshold : ''}
                      disabled={busy}
                      onChange={(e) => changeRule(i, { threshold: e.target.valueAsNumber })}
                    />
                  </label>
                  <button
                    className="btn"
                    disabled={busy}
                    aria-label={`Remove parameter ${i + 1}`}
                    onClick={() => setRules((previous) => previous.filter((_, j) => j !== i))}
                  >
                    Remove
                  </button>
                </div>
              ))}
              <div className="stock-chat-actions">
                <button
                  className="btn"
                  disabled={busy || rules.length >= 8 || !settings.data}
                  onClick={() => {
                    const next = settings.data?.metrics.find(
                      (m) => !rules.some((r) => r.metric_id === m.id),
                    );
                    if (next)
                      setRules((previous) => [
                        ...previous,
                        { metric_id: next.id, operator: 'gte', threshold: 0 },
                      ]);
                  }}
                >
                  Add parameter
                </button>
                <button
                  className="btn primary"
                  disabled={busy || !settings.data}
                  onClick={() => void ask('Explain the applied parameters')}
                >
                  Apply parameters
                </button>
                <button
                  className="btn"
                  disabled={busy || !settings.data}
                  onClick={() => {
                    setRules(settings.data?.defaults || []);
                    setHorizon('long_term');
                    setBullish(65);
                    setBearish(35);
                    setCoverage(70);
                  }}
                >
                  Reset defaults
                </button>
              </div>
            </details>
          </div>
          <div
            className="stock-chat-log"
            role="log"
            tabIndex={0}
            aria-label="Stock research conversation"
            aria-live="polite"
            aria-relevant="additions"
          >
            {turns.length === 0 && (
              <div className="chat-welcome">
                <span>
                  <Sparkles size={28} />
                </span>
                <h3>Find the why behind your next idea.</h3>
                <p className="muted">Start with a question. Leave with a clearer view.</p>
              </div>
            )}
            <div className="stock-chat-prompts" aria-label="Suggested research questions">
              {prompts.map((prompt, index) => {
                const Icon = promptIcons[index];
                return (
                  <button
                    className="btn"
                    key={prompt}
                    aria-label={prompt}
                    disabled={busy || !settings.data || turns.length >= 20}
                    onClick={() => void ask(prompt)}
                  >
                    <span className={`prompt-icon prompt-icon-${index}`}>
                      <Icon size={19} />
                    </span>
                    <span className="prompt-copy">
                      <strong>{prompt}</strong>
                      <small>{promptHints[index]}</small>
                    </span>
                    <ArrowUpRight className="prompt-arrow" size={15} />
                  </button>
                );
              })}
            </div>
            {turns.map((turn, i) => (
              <div key={turn.id} ref={i === turns.length - 1 ? latest : undefined}>
                <p className="stock-chat-question">
                  <strong>You</strong>
                  <span>{turn.question}</span>
                </p>
                <EvidenceAnswer answer={turn} />
              </div>
            ))}
          </div>
          {busy && <p role="status">Checking parameters and retrieving stock evidence…</p>}
          {error && (
            <p role="alert" className="notice">
              {error}{' '}
              <button className="btn" onClick={settings.reload}>
                Refresh source parameters
              </button>
            </p>
          )}
          <form
            className="stock-chat-compose"
            onSubmit={(e) => {
              e.preventDefault();
              void ask(question);
            }}
          >
            <label className="field">
              Ask about this stock
              <textarea
                ref={composer}
                rows={1}
                maxLength={1000}
                required
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder={`Ask anything about ${symbol}'s score, valuation or risks…`}
                disabled={busy || turns.length >= 20}
              />
            </label>
            <button
              className="btn primary"
              type="submit"
              disabled={busy || !question.trim() || !settings.data || turns.length >= 20}
            >
              <Send size={16} /> Ask with evidence
            </button>
          </form>
          <div className="stock-chat-actions chat-session-footer">
            <button
              className="btn"
              disabled={busy || !turns.length}
              onClick={() => {
                setConversation(crypto.randomUUID());
                setTurns([]);
                setError('');
                setHistoryStatus('');
              }}
            >
              New conversation
            </button>
            <span className="small muted">{turns.length}/20 messages · saved privately</span>
          </div>
          <p className="small muted chat-scope-note">
            Covers scores, buy/sell cases, risks, valuation and parameters.{' '}
            <a
              href="https://investor.sebi.gov.in/investment_risk_managment.html"
              target="_blank"
              rel="noreferrer"
            >
              Understand investment risks
            </a>
            .
          </p>
          <p className="stock-chat-risk stock-chat-top-risk">
            Investments in securities are subject to market risk. Research only, not personalized
            investment advice.
          </p>
        </div>
      </Panel>
    </section>
  );
}
