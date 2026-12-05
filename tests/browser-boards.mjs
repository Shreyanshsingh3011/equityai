import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3079';
const browser = await chromium.launch({ headless: true, executablePath: browserPath }),
  context = await browser.newContext({
    viewport: { width: 1440, height: 1100 },
    acceptDownloads: true,
  }),
  page = await context.newPage();
const results = [],
  runtime_errors = [],
  accessibility = [];
page.on('pageerror', (e) => runtime_errors.push(e.message));
const pass = (s) => {
  results.push(s);
  console.log('PASS research boards:', s);
};
async function get(route) {
  const r = await context.request.get(base + '/api/v1' + route);
  assert.equal(r.status(), 200, route);
  return r.json();
}
async function post(route, data) {
  const r = await context.request.post(base + '/api/v1' + route, { data });
  assert(r.ok(), await r.text());
  return r.json();
}
async function clickPost(suffix, name) {
  const invalid = await page.getByRole('button', { name, exact: true }).evaluate((el) =>
    el.form
      ? Array.from(el.form.elements)
          .filter((e) => 'validity' in e && !e.validity.valid)
          .map((e) => ({
            label: e.getAttribute('aria-label') || e.name || e.tagName,
            message: e.validationMessage,
            value: e.value,
          }))
      : [],
  );
  assert.deepEqual(invalid, [], JSON.stringify(invalid));
  const wait = page.waitForResponse(
    (r) => r.url().endsWith(suffix) && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name, exact: true }).click();
  const r = await wait;
  assert(r.ok(), await r.text());
  return r.json();
}
async function scan(screen) {
  await page.addScriptTag({ path: axePath });
  const v = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = v.violations.map((v) => ({
    id: v.id,
    nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary })),
  }));
  accessibility.push({ screen, violations });
  assert.equal(violations.length, 0, JSON.stringify(violations));
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    scrollTo(0, 0);
  });
}
async function screenshot(file) {
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    scrollTo(0, 0);
  });
  await page.screenshot({ path: path.join(root, 'evidence', file), fullPage: true });
}
const quote =
  'Synthetic workflow only: customer migration takes effort. Competitors may reduce prices. Revenue was 100 INR millions.';
async function source(symbol) {
  return post('/documents', {
    symbol,
    title: 'Synthetic board source · ' + symbol,
    kind: 'other',
    source_url: 'https://example.com/workflow-only-board',
    published_on: '2026-10-15',
    excerpts: [{ page: 1, text: quote }],
  });
}
async function evidence(symbol, doc, stance, text) {
  await page
    .getByRole('button', { name: 'Add evidence · ' + symbol + ' · Business evidence', exact: true })
    .click();
  await page.getByLabel('Evidence document', { exact: true }).selectOption(doc.id);
  await page.getByLabel('Exact evidence excerpt', { exact: true }).fill(quote);
  await page.getByLabel('Evidence position', { exact: true }).selectOption(stance);
  await page.getByLabel('Your interpretation', { exact: true }).fill(text);
  await page.getByLabel(/I checked the exact quote, page, company and date/).check();
  return clickPost('/notes', 'Save evidence note');
}
try {
  await page.goto(base + '/research-grids');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  await scan('research-grid-guest');
  assert.equal((await context.request.get(base + '/api/v1/research-boards')).status(), 401);
  await page.goto(base + '/moat-notebook');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  await scan('moat-guest');
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page.getByRole('button', { name: 'New notebook', exact: true }).waitFor();
  pass('both research tools enforce private sign-in and support a disposable workspace');
  const before = await get('/instruments/TCS/brief'),
    tcs = await source('TCS'),
    infy = await source('INFY');
  await page.goto(base + '/research-grids');
  await page.getByRole('button', { name: 'New research grid', exact: true }).click();
  await page.getByLabel('Board title', { exact: true }).fill('Workflow · IT services evidence');
  await page.getByText('Review or customise 6 research questions', { exact: true }).click();
  await page.getByLabel('Question 1 title', { exact: true }).fill('Business evidence');
  await page
    .getByLabel('Question 1 prompt', { exact: true })
    .fill('What supports the business case and what could challenge it?');
  await scan('research-grid-create-form');
  const b = await clickPost('/research-boards', 'Create private board');
  await page.getByRole('heading', { name: b.title, exact: true }).waitFor();
  assert.equal((await get('/research-boards/' + b.id)).coverage.missing, 12);
  await scan('research-grid-empty');
  pass('a reusable two-company question grid keeps twelve missing evidence cells explicit');
  const n = await evidence(
    'TCS',
    tcs,
    'support',
    '=Synthetic personal interpretation: migration effort may support customer retention.',
  );
  await page
    .locator('.board-note')
    .getByText(/migration effort may support/)
    .waitFor();
  await scan('research-grid-supporting-note');
  await evidence(
    'INFY',
    infy,
    'challenge',
    'Synthetic counter-evidence: lower competitor prices may offset migration effort.',
  );
  await page
    .locator('.board-note')
    .getByText(/lower competitor prices/)
    .waitFor();
  await page.locator('.board-note').first().locator('summary').click();
  await page
    .getByText('Synthetic example, not real-company evidence.', { exact: true })
    .first()
    .waitFor();
  await scan('research-grid-citation');
  const csvWait = page.waitForEvent('download');
  await page.getByRole('button', { name: 'CSV', exact: true }).click();
  const csv = await csvWait;
  const csvText = await fs.readFile(await csv.path(), 'utf8');
  assert(csvText.includes("'=Synthetic personal interpretation"));
  assert(csvText.includes('missing_evidence') && csvText.includes(quote));
  pass(
    'support and counter-evidence retain exact source citations and safe CSV exports without filling research gaps',
  );
  await page
    .getByLabel('Personal conclusion', { exact: true })
    .fill('Synthetic conclusion: this case needs more sources and a durability check.');
  await page.getByLabel(/I reviewed the evidence and gaps/).check();
  await clickPost('/review', 'Record conclusion');
  await page.getByText('Evidence snapshot current', { exact: true }).waitFor();
  await scan('research-grid-conclusion');
  const jsonWait = page.waitForEvent('download');
  await page.getByRole('button', { name: 'JSON receipt', exact: true }).click();
  const receipt = JSON.parse(await fs.readFile(await (await jsonWait).path(), 'utf8'));
  assert(receipt.board.latest_review_current && receipt.export_hash);
  assert.equal(receipt.board.reviews[0].coverage.with_current_evidence, 2);
  let releaseLibrary;
  const libraryBarrier = new Promise((resolve) => {
    releaseLibrary = resolve;
  });
  const libraryRoute = (url) =>
    url.pathname.endsWith('/documents') && url.searchParams.get('symbol') === 'TCS';
  await page.route(libraryRoute, async (route) => {
    const response = await route.fetch();
    await libraryBarrier;
    await route.fulfill({ response });
  });
  try {
    await page.locator('.board-note').first().locator('summary').click();
    await page.getByRole('button', { name: 'Correct note', exact: true }).click();
    assert.equal(await page.getByLabel('Evidence document', { exact: true }).inputValue(), tcs.id);
  } finally {
    releaseLibrary();
    await page.unrouteAll({ behavior: 'wait' });
  }
  await page
    .getByLabel('Your interpretation', { exact: true })
    .fill('Synthetic correction: switching effort does not establish a durable advantage.');
  await page.getByLabel(/I checked the exact quote, page, company and date/).check();
  await clickPost('/notes', 'Save correction');
  await page.getByText('Evidence changed since this conclusion', { exact: true }).waitFor();
  await page.getByRole('heading', { name: 'Evidence history', exact: true }).waitFor();
  assert((await get('/briefing')).board_reviews.some((v) => v.id === b.id));
  await scan('research-grid-stale-history');
  await screenshot('research-grid-desktop.png');
  pass(
    'dated conclusions retain coverage snapshots and become stale after an immutable correction',
  );
  await page.locator('.board-note').first().locator('summary').click();
  await page.getByRole('button', { name: 'Withdraw note', exact: true }).click();
  await page
    .getByLabel('Withdrawal reason', { exact: true })
    .fill('Synthetic recheck: source context is insufficient.');
  await clickPost('/withdraw', 'Confirm withdrawal');
  const withdrawn = await get('/research-boards/' + b.id);
  assert.equal(withdrawn.cells[0].notes.length, 0);
  assert.equal(withdrawn.note_history.filter((v) => v.status === 'superseded').length, 1);
  await scan('research-grid-withdrawn');
  pass('withdrawing a correction preserves history and does not reactivate superseded evidence');
  await page.getByRole('button', { name: 'Reuse questions', exact: true }).click();
  await page.getByText('Review or customise 6 research questions', { exact: true }).click();
  assert.equal(
    await page.getByLabel('Question 1 title', { exact: true }).inputValue(),
    'Business evidence',
  );
  const copy = await clickPost('/research-boards', 'Create private board');
  await page.getByRole('heading', { name: copy.title, exact: true }).waitFor();
  const copied = await get('/research-boards/' + copy.id);
  assert.equal(copied.note_history.length, 0);
  assert.equal(copied.reviews.length, 0);
  assert.equal(copied.coverage.missing, 12);
  pass(
    'reusing a question set creates a separate empty board without copying source quotes or conclusions',
  );
  await page.goto(base + '/moat-notebook');
  await page.getByRole('button', { name: 'New notebook', exact: true }).click();
  await page.getByLabel('Board title', { exact: true }).fill('Workflow · claimed switching costs');
  const moat = await clickPost('/research-boards', 'Create private board');
  await page.getByRole('heading', { name: moat.title, exact: true }).waitFor();
  await page
    .getByRole('button', { name: 'Add evidence · TCS · Switching costs', exact: true })
    .click();
  const candidate = await post('/financial-evidence/observations', {
    symbol: 'TCS',
    metric: 'revenue',
    value: '100',
    scale: 'millions',
    currency: 'INR',
    scope: 'consolidated',
    frequency: 'quarterly',
    period_start: '2026-07-01',
    period_end: '2026-09-30',
    document_id: tcs.id,
    document_kind: 'research_document',
    page: 1,
    excerpt: quote,
  });
  const obs = await post('/financial-evidence/observations/' + candidate.id + '/review', {
    expected_hash: candidate.content_hash,
    decision: 'reviewed',
    confirmed: true,
    note: 'Synthetic workflow check only, not independent company validation.',
  });
  await page.getByRole('button', { name: 'Cancel evidence', exact: true }).click();
  await page
    .getByRole('button', { name: 'Add evidence · TCS · Switching costs', exact: true })
    .click();
  await page
    .getByLabel('Link a reviewed observation · optional', { exact: true })
    .selectOption(obs.id);
  assert.equal(
    await page.getByLabel('Exact evidence excerpt', { exact: true }).inputValue(),
    quote,
  );
  await page
    .getByLabel('Your interpretation', { exact: true })
    .fill('Synthetic evidence: a reported amount adds context but does not prove a moat.');
  await page.getByLabel(/I checked the exact quote, page, company and date/).check();
  await scan('moat-linked-observation-form');
  await clickPost('/notes', 'Save evidence note');
  await page.locator('.board-note').waitFor();
  await scan('moat-notebook-desktop');
  await screenshot('moat-notebook-desktop.png');
  await post('/financial-evidence/observations/' + obs.id + '/review', {
    expected_hash: obs.content_hash,
    decision: 'withdrawn',
    confirmed: true,
    note: 'Synthetic workflow withdrawal must invalidate the linked evidence.',
  });
  await page.getByRole('button', { name: 'Refresh evidence board', exact: true }).click();
  await page.getByText('Evidence needs review', { exact: true }).waitFor();
  await scan('moat-changed-financial-link');
  pass(
    'a one-company moat notebook links reviewed observations and flags financial evidence withdrawn later',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await scan('moat-notebook-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  const grid = page.getByRole('region', { name: 'Evidence comparison grid', exact: true });
  await grid.focus();
  await page.keyboard.press('ArrowRight');
  await screenshot('moat-notebook-mobile.png');
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await scan('moat-notebook-mobile-dark');
  await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  pass(
    'desktop, mobile, keyboard-scrolled grids and dark mode pass accessibility checks without viewport overflow',
  );
  assert.equal((await context.request.delete(base + '/api/v1/documents/' + tcs.id)).status(), 200);
  const deleted = await get('/research-boards/' + moat.id);
  assert.equal(deleted.note_history.length, 0);
  const old = await get('/research-boards/' + b.id);
  assert.equal(old.note_history.filter((v) => v.document_id === tcs.id).length, 0);
  assert(old.reviews.length === 1 && !old.latest_review_current);
  const after = await get('/instruments/TCS/brief');
  assert.deepEqual(before.facts, after.facts);
  assert.equal(before.score, after.score);
  await post('/auth/logout', {});
  await page.goto(base + '/research-grids');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  assert.equal(await page.getByText(copy.title, { exact: true }).count(), 0);
  pass(
    'source deletion clears dependent quotes, leaves stale dated conclusions and never changes shared company scores',
  );
  assert.deepEqual(runtime_errors, []);
  await fs.writeFile(
    path.join(root, 'evidence/browser-boards.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (e) {
  await screenshot('boards-failure.png');
  await fs.writeFile(
    path.join(root, 'evidence/browser-boards.json'),
    JSON.stringify({ error: e.message, results, runtime_errors, accessibility }, null, 2),
  );
  throw e;
} finally {
  await browser.close();
}
