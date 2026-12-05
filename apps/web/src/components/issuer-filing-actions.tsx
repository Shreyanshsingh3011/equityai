'use client';

import { useState, type FormEvent } from 'react';
import Link from 'next/link';
import { ExternalLink, Send } from 'lucide-react';
import { api, percent } from '@/lib/api';
import {
  filingDate,
  filingRupees,
  filingURL,
  type FilingAnswer,
  type FilingThesis,
  type IssuerFiling,
} from '@/lib/issuer-filings';
import { useAlpha } from './shared';

export function AskIssuerFiling({ filing }: { filing: IssuerFiling }) {
  const [question, setQuestion] = useState('');
  const [answers, setAnswers] = useState<FilingAnswer[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const rupees = filingRupees(filing.precision);

  async function submit(text: string) {
    if (busy || !text.trim()) return;
    setBusy(true);
    setError('');
    try {
      const answer = await api<FilingAnswer>(
        `/issuer-filings/${encodeURIComponent(filing.symbol)}/ask`,
        { question: text.trim(), version: filing.version },
      );
      setAnswers((recent) => [...recent.slice(-5), answer]);
      setQuestion('');
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="issuer-action" aria-labelledby="ask-issuer-filing-title">
      <h3 id="ask-issuer-filing-title">Ask this filing</h3>
      <p className="small muted">
        Ask about income, profit, annual growth, or the original source.
      </p>
      {!!answers.length && (
        <div className="issuer-chat-history" aria-live="polite">
          {answers.map(({ question, answer, evidence, disclaimer }, i) => (
            <article className="issuer-answer" key={i} aria-label="Filing answer">
              <h4>{question}</h4>
              <p>{answer}</p>
              <dl>
                <div>
                  <dt>{filing.incomeLabel}</dt>
                  <dd>
                    ₹{rupees.format(evidence.source.figures.income.prior)} cr → ₹
                    {rupees.format(evidence.source.figures.income.current)} cr
                  </dd>
                  <dd>
                    {evidence.incomeGrowth === null
                      ? 'Growth unavailable'
                      : `${percent(evidence.incomeGrowth)} year over year`}
                  </dd>
                </div>
                <div>
                  <dt>Profit attributable to shareholders</dt>
                  <dd>
                    ₹{rupees.format(evidence.source.figures.profit.prior)} cr → ₹
                    {rupees.format(evidence.source.figures.profit.current)} cr
                  </dd>
                  <dd>
                    {evidence.profitGrowth === null
                      ? 'Growth unavailable'
                      : `${percent(evidence.profitGrowth)} year over year`}
                  </dd>
                </div>
              </dl>
              <p className="small muted">
                Years ended {filingDate(evidence.priorPeriodEnd)} and{' '}
                {filingDate(evidence.periodEnd)}
                {' · '}Audited consolidated · Growth (%) = (current − prior) ÷ prior × 100
              </p>
              <a
                className="text-link"
                href={filingURL(evidence.source)}
                target="_blank"
                rel="noopener noreferrer"
              >
                Check the filing · PDF page {evidence.source.page}{' '}
                <ExternalLink size={13} aria-hidden="true" />
              </a>
              <p className="stock-chat-risk">{disclaimer}</p>
            </article>
          ))}
        </div>
      )}
      <div className="issuer-actions" aria-label="Suggested filing questions">
        {[
          'Did profit keep pace with income?',
          'What changed year over year?',
          'Where are these figures reported?',
        ].map((prompt) => (
          <button
            type="button"
            className="btn"
            disabled={busy}
            key={prompt}
            onClick={() => void submit(prompt)}
          >
            {prompt}
          </button>
        ))}
      </div>
      <form
        className="issuer-question"
        onSubmit={(event) => {
          event.preventDefault();
          void submit(question);
        }}
      >
        <label className="field">
          Your filing question
          <input
            value={question}
            maxLength={240}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="How did profit change?"
            disabled={busy}
            required
          />
        </label>
        <button className="btn primary" disabled={busy || !question.trim()}>
          <Send size={15} aria-hidden="true" /> Ask filing
        </button>
      </form>
      {busy && (
        <p className="small muted" role="status">
          Checking the reported figures…
        </p>
      )}
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export function FollowIssuerFiling({ filing }: { filing: IssuerFiling }) {
  const { ensureSession } = useAlpha();
  const [rule, setRule] = useState('profit_trails_income');
  const [threshold, setThreshold] = useState('');
  const [saved, setSaved] = useState<FilingThesis | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const usesThreshold = rule !== 'profit_trails_income';

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError('');
    setSaved(null);
    try {
      await ensureSession();
      setSaved(
        await api<FilingThesis>('/issuer-filings/follows', {
          symbol: filing.symbol,
          version: filing.version,
          rule,
          threshold: usesThreshold ? threshold : null,
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="issuer-action" aria-labelledby="follow-issuer-filing-title">
      <h3 id="follow-issuer-filing-title">Follow a thesis</h3>
      <p className="small muted">
        Save this filing as your baseline. A later reviewed filing that meets your condition appears
        in What changed?
      </p>
      <form className="issuer-follow-form" onSubmit={submit}>
        <label className="field">
          Review when
          <select
            value={rule}
            disabled={busy}
            onChange={(e) => {
              setRule(e.target.value);
              setSaved(null);
            }}
          >
            <option value="profit_trails_income">Profit growth trails income growth</option>
            <option value="profit_growth_below">Profit growth falls below my threshold</option>
            <option value="income_growth_below">Income growth falls below my threshold</option>
          </select>
        </label>
        {usesThreshold && (
          <label className="field">
            Growth threshold (%)
            <input
              type="number"
              min={-1000}
              max={1000}
              step="0.01"
              value={threshold}
              disabled={busy}
              onChange={(e) => {
                setThreshold(e.target.value);
                setSaved(null);
              }}
              required
            />
          </label>
        )}
        <button className="btn primary" disabled={busy || !!saved || (usesThreshold && !threshold)}>
          {busy ? 'Saving…' : 'Save filing thesis'}
        </button>
      </form>
      {saved && (
        <p className="notice" role="status">
          Following {saved.symbol}.{' '}
          <Link className="text-link" href={`/reviews/briefing#filing-follow-${saved.id}`}>
            View your filing thesis
          </Link>
        </p>
      )}
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
