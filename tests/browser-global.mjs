import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3071';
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
  console.log('PASS global research:', s);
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
    window.scrollTo(0, 0);
  });
}
try {
  await page.goto(base + '/commitments');
  await page
    .getByRole('heading', { name: 'Your statement tracker stays private.', exact: true })
    .waitFor();
  await scan('commitments-guest');
  assert.equal((await context.request.get(base + '/api/v1/commitments?symbol=TCS')).status(), 401);
  await page.goto(base + '/valuation-lab');
  await page
    .getByRole('heading', { name: 'Your valuation assumptions stay private.', exact: true })
    .waitFor();
  await scan('valuation-guest');
  assert.equal(
    (await context.request.get(base + '/api/v1/valuation-lab/models?symbol=TCS')).status(),
    401,
  );
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page.getByRole('button', { name: 'Load illustrative inputs', exact: true }).waitFor();
  const before = await get('/instruments/TCS/brief');
  pass('private routes require sign-in and a disposable research workspace can be opened');
  const original = await post('/documents', {
    symbol: 'TCS',
    title: 'Workflow-only management source',
    kind: 'other',
    source_url: 'https://www.tcs.com/investor-relations/workflow-only-original',
    published_on: '2026-04-15',
    excerpts: [
      {
        page: 1,
        text: 'Workflow example only: management targets consolidated revenue of at least 110 INR crores for July to September 2026.',
      },
    ],
  });
  const outcome = await post('/documents', {
    symbol: 'TCS',
    title: 'Workflow-only outcome source',
    kind: 'other',
    source_url: 'https://www.tcs.com/investor-relations/workflow-only-outcome',
    published_on: '2026-10-15',
    excerpts: [
      {
        page: 1,
        text: 'Workflow example only: revenue 1200 INR millions for July to September 2026, consolidated.',
      },
    ],
  });
  await page.goto(base + '/commitments?symbol=TCS');
  await page.getByRole('button', { name: 'Record a statement', exact: true }).click();
  await page.getByLabel('Evidence document', { exact: true }).selectOption(original.id);
  await page.getByLabel('Exact evidence excerpt', { exact: true }).fill(original.excerpts[0].text);
  await page.getByLabel('Statement label', { exact: true }).fill('Workflow revenue guidance');
  await page.getByLabel('Speaker', { exact: true }).fill('Workflow CEO');
  await page.getByLabel('Statement date', { exact: true }).fill('2026-04-10');
  await page.getByLabel('Review deadline', { exact: true }).fill('2026-10-31');
  await page.getByLabel('Record an explicit numeric target', { exact: true }).check();
  await page.getByLabel('Target amount', { exact: true }).fill('110');
  await page.getByLabel('Target unit', { exact: true }).selectOption('crores');
  await page.getByLabel('Target reporting basis', { exact: true }).selectOption('quarterly');
  await page.getByLabel('Target period starts', { exact: true }).fill('2026-07-01');
  await page.getByLabel('Target period ends', { exact: true }).fill('2026-09-30');
  await scan('management-statement-form');
  const rootStatement = await clickPost('/commitments', 'Save statement');
  await page.getByRole('heading', { name: 'Workflow revenue guidance', exact: true }).waitFor();
  assert((await get('/commitments?symbol=TCS')).items[0].needs_review);
  pass(
    'exact source quotation, speaker, reporting target and review deadline are recorded through the UI',
  );
  const candidate = await post('/financial-evidence/observations', {
    symbol: 'TCS',
    metric: 'revenue',
    value: '1200',
    scale: 'millions',
    currency: 'INR',
    scope: 'consolidated',
    frequency: 'quarterly',
    period_start: '2026-07-01',
    period_end: '2026-09-30',
    document_id: outcome.id,
    document_kind: 'research_document',
    page: 1,
    excerpt: outcome.excerpts[0].text,
  });
  const reviewed = await post('/financial-evidence/observations/' + candidate.id + '/review', {
    expected_hash: candidate.content_hash,
    decision: 'reviewed',
    confirmed: true,
    note: 'Workflow review of the source amount, scope, units and period.',
  });
  await page.getByRole('button', { name: 'Refresh statements', exact: true }).click();
  await page.getByText(/1200 INR millions · target condition met/).waitFor();
  await scan('management-reviewed-outcome');
  await page.getByRole('button', { name: 'Add outcome review', exact: true }).click();
  await page
    .getByLabel('Outcome reasoning', { exact: true })
    .fill(
      'The reviewed workflow result exceeds the stated target after converting crores to millions.',
    );
  await page.getByLabel(/I reviewed the original statement and subsequent evidence/).check();
  await scan('management-outcome-form');
  await clickPost('/assess', 'Save outcome review');
  await page.locator('.commitment-list').getByText('met', { exact: true }).waitFor();
  await scan('management-history-desktop');
  await page.screenshot({
    path: path.join(root, 'evidence/global-management.png'),
    fullPage: true,
  });
  pass(
    'matching reviewed financial outcome, exact unit conversion and personal outcome review preserve source history',
  );
  await post('/financial-evidence/observations/' + reviewed.id + '/review', {
    expected_hash: reviewed.content_hash,
    decision: 'withdrawn',
    confirmed: true,
    note: 'Workflow source is being rechecked; previous assessment must become stale.',
  });
  await page.getByRole('button', { name: 'Refresh statements', exact: true }).click();
  await page.locator('.commitment-list').getByText('Needs review', { exact: true }).waitFor();
  assert((await get('/briefing')).commitment_reviews.some((v) => v.id === rootStatement.id));
  await page.goto(base + '/briefing');
  await page
    .getByRole('heading', { name: 'Management statements to revisit', exact: true })
    .waitFor();
  await page.getByRole('link', { name: /TCS · Workflow revenue guidance/ }).waitFor();
  pass(
    'withdrawn outcome evidence marks the assessment stale and appears in the personal briefing',
  );
  await page.goto(base + '/valuation-lab?symbol=TCS');
  await page.getByRole('button', { name: 'Load illustrative inputs', exact: true }).click();
  await page.getByLabel('Forecast growth · % per year', { exact: true }).fill('0');
  await page.getByLabel('Cost of equity · % per year', { exact: true }).fill('10');
  await page.getByLabel('Terminal growth · % per year', { exact: true }).fill('0');
  await page.getByLabel('Optional reference price · per share', { exact: true }).fill('50');
  await page.getByLabel(/I understand these are my assumptions/).check();
  await scan('valuation-assumptions-form');
  let modelResult = await clickPost('/valuation-lab/calculate', 'Calculate equity scenario');
  assert(Math.abs(Number(modelResult.base.value_per_share) - 50) < 1e-10);
  assert(Math.abs(Number(modelResult.reverse_dcf.implied_growth_pct)) < 1e-15);
  await page.getByText('INR 50', { exact: true }).waitFor();
  await scan('valuation-analytic-result');
  const savedModel = await clickPost('/valuation-lab/models', 'Save model snapshot');
  assert.equal((await get('/valuation-lab/models?symbol=TCS')).items.length, 1);
  await clickPost('/valuation-lab/models', 'Save model snapshot');
  assert.equal((await get('/valuation-lab/models?symbol=TCS')).items.length, 1);
  pass(
    'analytic equity DCF, reverse-growth solution and idempotent saved snapshot match independently calculated references',
  );
  await page.getByLabel('Forecast growth · % per year', { exact: true }).fill('8');
  assert.equal(
    await page.getByRole('button', { name: 'Save model snapshot', exact: true }).count(),
    0,
  );
  modelResult = await clickPost('/valuation-lab/calculate', 'Calculate equity scenario');
  assert(Number(modelResult.base.value_per_share) > 50);
  await page.getByLabel('Compare with a saved model', { exact: true }).selectOption(savedModel.id);
  await page
    .getByRole('region', { name: 'Scrollable model assumptions comparison', exact: true })
    .waitFor();
  await scan('valuation-assumption-comparison');
  const downloadWait = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download assumptions & result', exact: true }).click();
  const download = await downloadWait;
  const downloaded = JSON.parse(await fs.readFile(await download.path(), 'utf8'));
  assert.equal(downloaded.evidence_hash, modelResult.evidence_hash);
  assert.equal(downloaded.assumptions.growth_pct, '8');
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    window.scrollTo(0, 0);
  });
  await page.screenshot({ path: path.join(root, 'evidence/global-valuation.png'), fullPage: true });
  pass(
    'editing invalidates old results, saved assumptions compare clearly and exported receipts match the calculation',
  );
  let releaseResponse, responseReady;
  const heldResponse = new Promise((resolve) => {
    releaseResponse = resolve;
  });
  const actualResponseReady = new Promise((resolve) => {
    responseReady = resolve;
  });
  await page.route(
    '**/api/v1/valuation-lab/calculate',
    async (route) => {
      const response = await route.fetch();
      responseReady();
      await heldResponse;
      await route.fulfill({ response });
    },
    { times: 1 },
  );
  await page.getByRole('button', { name: 'Calculate equity scenario', exact: true }).click();
  await actualResponseReady;
  await page.getByLabel('Forecast growth · % per year', { exact: true }).fill('12');
  const lateResponse = page.waitForResponse(
    (r) => r.url().endsWith('/valuation-lab/calculate') && r.request().method() === 'POST',
  );
  releaseResponse();
  await lateResponse;
  await page.waitForFunction(() =>
    [...document.querySelectorAll('button')].some(
      (b) => b.textContent === 'Calculate equity scenario' && !b.disabled,
    ),
  );
  assert.equal(await page.locator('.global-model-summary').count(), 0);
  modelResult = await clickPost('/valuation-lab/calculate', 'Calculate equity scenario');
  assert.equal(modelResult.assumptions.growth_pct, '12');
  pass(
    'late responses from real calculations are discarded after the investor changes assumptions',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await scan('valuation-mobile-light');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({
    path: path.join(root, 'evidence/global-valuation-mobile.png'),
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await scan('valuation-mobile-dark');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.goto(base + '/commitments');
  await page.getByRole('heading', { name: 'Workflow revenue guidance', exact: true }).waitFor();
  await scan('management-mobile-dark');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  pass(
    'desktop, mobile, both themes, source forms and scrollable financial tables pass sampled accessibility',
  );
  assert.equal(
    (await context.request.delete(base + '/api/v1/documents/' + original.id)).status(),
    200,
  );
  assert.equal((await get('/commitments?symbol=TCS')).items.length, 0);
  assert.equal(
    (await context.request.delete(base + '/api/v1/valuation-lab/models/' + savedModel.id)).status(),
    200,
  );
  assert.equal((await get('/valuation-lab/models?symbol=TCS')).items.length, 0);
  const after = await get('/instruments/TCS/brief');
  assert.deepEqual(after.facts, before.facts);
  assert.equal(after.score, before.score);
  await context.request.post(base + '/api/v1/auth/logout', { data: {} });
  await page.goto(base + '/commitments');
  await page
    .getByRole('heading', { name: 'Your statement tracker stays private.', exact: true })
    .waitFor();
  assert.equal(
    (await context.request.get(base + '/api/v1/valuation-lab/models?symbol=TCS')).status(),
    401,
  );
  assert.deepEqual(runtime_errors, []);
  pass(
    'source deletion cascades, model removal is private, shared scores stay unchanged and logout revokes access',
  );
  await fs.writeFile(
    path.join(root, 'evidence/browser-global.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (error) {
  await fs.writeFile(
    path.join(root, 'evidence/browser-global.json'),
    JSON.stringify({ results, runtime_errors, accessibility, error: String(error) }, null, 2),
  );
  await page.screenshot({ path: path.join(root, 'evidence/global-failure.png'), fullPage: true });
  throw error;
} finally {
  await browser.close();
}
