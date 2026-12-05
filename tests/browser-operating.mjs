import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3085';
const browser = await chromium.launch({ headless: true, executablePath: browserPath }),
  context = await browser.newContext({
    viewport: { width: 1440, height: 1100 },
    acceptDownloads: true,
  }),
  page = await context.newPage(),
  results = [],
  runtime_errors = [],
  accessibility = [];
page.on('pageerror', (e) => runtime_errors.push(e.message));
const pass = (s) => {
  results.push(s);
  console.log('PASS operating dashboard:', s);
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
async function scan(screen) {
  await page.addScriptTag({ path: axePath });
  const a = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = a.violations.map((v) => ({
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
async function shot(name) {
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    scrollTo(0, 0);
  });
  await page.screenshot({ path: path.join(root, 'evidence', name), fullPage: true });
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
const definition =
  'Consolidated IFRS; reported operating profit divided by revenue; no changed exclusions.';
async function source(symbol, title, text) {
  return post('/documents', {
    symbol,
    title,
    kind: 'other',
    source_url: 'https://example.com/operating-browser-fixture',
    published_on: '2026-10-15',
    excerpts: [{ page: 1, text }],
  });
}
function body(doc, changes = {}) {
  return {
    request_id: crypto.randomUUID(),
    symbol: doc.symbol,
    metric: 'operating_margin',
    value: '24.9',
    basis: 'reported',
    definition_note: definition,
    scope: 'consolidated',
    frequency: 'quarterly',
    period_start: '2026-04-01',
    period_end: '2026-06-30',
    document_id: doc.id,
    document_kind: 'research_document',
    page: 1,
    excerpt: doc.excerpts[0].text,
    ...changes,
  };
}
async function accept(value) {
  return post('/operating-metrics/observations/' + value.id + '/review', {
    expected_hash: value.content_hash,
    decision: 'reviewed',
    confirmed: true,
    note: 'Synthetic workflow review only, not independent financial validation.',
  });
}
const route = (symbol = 'TCS', scope = 'consolidated') =>
  '/operating-metrics/workspace?' +
  new URLSearchParams({ symbol, scope, frequency: 'quarterly', source_family: 'illustrative' });
const margin = () =>
  page
    .locator('.operating-card')
    .filter({ has: page.getByRole('heading', { name: 'Operating margin', exact: true }) });
try {
  await page.goto(base + '/operating-dashboard');
  await page
    .getByRole('heading', { name: 'Your operating research stays private.', exact: true })
    .waitFor();
  assert.equal(
    (await context.request.get(base + '/api/v1/operating-metrics/catalog')).status(),
    401,
  );
  await scan('operating-guest');
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page.getByRole('button', { name: 'Record operating metric', exact: true }).waitFor();
  await page.locator('.operating-card').first().waitFor();
  assert.equal(await page.locator('.operating-card').count(), 4);
  await scan('operating-empty');
  pass('private sector dashboard starts with four explicit gaps and no fabricated company metrics');
  const oldDoc = await source(
      'TCS',
      'Synthetic prior operating quarter',
      'Synthetic workflow only: prior operating margin was 24.9%.',
    ),
    newDoc = await source(
      'TCS',
      'Synthetic current operating quarter',
      'Synthetic workflow only: current operating margin was 25.1%.',
    ),
    correctDoc = await source(
      'TCS',
      'Synthetic corrected operating quarter',
      'Synthetic workflow only: corrected operating margin was 26.2%.',
    );
  const old = await accept(await post('/operating-metrics/observations', body(oldDoc)));
  const market = await get('/instruments/TCS/brief');
  await page.getByRole('button', { name: 'Record operating metric', exact: true }).click();
  await page.getByLabel('Operating metric', { exact: true }).selectOption('operating_margin');
  await page.getByLabel('Operating reported value', { exact: true }).fill('25.1');
  await page.getByLabel('Operating period starts', { exact: true }).fill('2026-07-01');
  await page.getByLabel('Operating period ends', { exact: true }).fill('2026-09-30');
  await page.getByLabel('Operating definition and exclusions', { exact: true }).fill(definition);
  await page.getByLabel('Evidence document', { exact: true }).selectOption(newDoc.id);
  await page.getByLabel('Exact evidence excerpt', { exact: true }).fill(newDoc.excerpts[0].text);
  await scan('operating-candidate-form');
  const candidate = await clickPost('/observations', 'Save operating candidate');
  await page.getByRole('button', { name: 'Review candidate', exact: true }).waitFor();
  assert.equal(
    await page.getByLabel('Operating evidence collection', { exact: true }).inputValue(),
    'illustrative',
  );
  assert.equal(
    (await get(route())).rows.find((r) => r.metric === 'operating_margin').current.id,
    old.id,
  );
  pass(
    'exact source entry creates a candidate, selects its synthetic collection and excludes the value before personal review',
  );
  await page.getByRole('button', { name: 'Review candidate', exact: true }).click();
  await page
    .getByLabel('Operating review reasoning', { exact: true })
    .fill('Workflow review of value, period, unit, definition and the source excerpt.');
  await page.getByLabel(/I checked company, exact quote, value/).check();
  await scan('operating-personal-review');
  await clickPost('/review', 'Confirm personal review');
  await margin().locator('.operating-value').filter({ hasText: '25.1' }).waitFor();
  assert.equal((await get(route())).rows.find((r) => r.metric === 'operating_margin').delta, '0.2');
  await margin().locator('summary').click();
  await margin().getByText(oldDoc.excerpts[0].text, { exact: true }).waitFor();
  await margin().getByText(newDoc.excerpts[0].text, { exact: true }).waitFor();
  await scan('operating-reviewed-comparison');
  await shot('operating-it-desktop.png');
  for (const button of ['CSV', 'JSON receipt']) {
    const wait = page.waitForEvent('download');
    await page.getByRole('button', { name: button, exact: true }).click();
    const value = await fs.readFile(await (await wait).path(), 'utf8');
    if (button === 'CSV') {
      assert(value.includes('percentage points') && value.includes('25.1'));
    } else
      assert.equal(
        JSON.parse(value).workspace.rows.find((r) => r.metric === 'operating_margin').delta,
        '0.2',
      );
  }
  pass(
    'reviewed adjacent periods show exact percentage-point changes, both source excerpts and matching private exports',
  );
  await margin().getByRole('button', { name: 'Record next period', exact: true }).click();
  assert.equal(
    await page.getByLabel('Operating definition and exclusions', { exact: true }).inputValue(),
    definition,
  );
  assert.equal(await page.getByLabel('Operating period ends', { exact: true }).inputValue(), '');
  await page.getByRole('button', { name: 'Cancel observation', exact: true }).click();
  const currentRecord = page
    .locator('.operating-record')
    .filter({ hasText: '2026-07-01 to 2026-09-30' });
  await currentRecord.getByRole('button', { name: 'Correct observation', exact: true }).click();
  await page.getByLabel('Operating reported value', { exact: true }).fill('26.2');
  await page.getByLabel('Evidence document', { exact: true }).selectOption(correctDoc.id);
  await page
    .getByLabel('Exact evidence excerpt', { exact: true })
    .fill(correctDoc.excerpts[0].text);
  const correction = await clickPost('/observations', 'Save operating candidate');
  await page.getByRole('button', { name: 'Review candidate', exact: true }).click();
  await page
    .getByLabel('Operating review reasoning', { exact: true })
    .fill('The corrected synthetic source preserves the same reported definition and dates.');
  await page.getByLabel(/I checked company, exact quote, value/).check();
  await clickPost('/review', 'Confirm personal review');
  assert.equal(
    (await get(route())).rows.find((r) => r.metric === 'operating_margin').current.id,
    correction.id,
  );
  const replacement = page
    .locator('.operating-record')
    .filter({ hasText: 'Operating margin · 26.2' });
  await replacement.getByRole('button', { name: 'Withdraw observation', exact: true }).click();
  await page
    .getByLabel('Operating review reasoning', { exact: true })
    .fill('Withdraw the corrected value while checking additional source context.');
  await page.getByLabel(/I checked company, exact quote, value/).check();
  await clickPost('/review', 'Confirm withdrawal');
  const after = await get(route());
  assert.equal(after.rows.find((r) => r.metric === 'operating_margin').current.id, old.id);
  assert.equal(after.items.find((v) => v.id === candidate.id).status, 'superseded');
  pass(
    'next-period entry reuses a reviewed definition and explicit corrections/withdrawals preserve history without reviving superseded values',
  );
  const bankDoc = await source(
    'HDFCBANK',
    'Synthetic bank operating source',
    'Synthetic workflow only: NIM was 3.2% on assets and 3.5% on interest-earning assets.',
  );
  await accept(
    await post(
      '/operating-metrics/observations',
      body(bankDoc, {
        symbol: 'HDFCBANK',
        scope: 'standalone',
        metric: 'nim',
        basis: 'average_total_assets',
        value: '3.2',
        definition_note:
          'Standalone Indian GAAP; annualised net interest income over average total assets.',
        period_start: '2026-07-01',
        period_end: '2026-09-30',
      }),
    ),
  );
  await accept(
    await post(
      '/operating-metrics/observations',
      body(bankDoc, {
        symbol: 'HDFCBANK',
        scope: 'standalone',
        metric: 'nim',
        basis: 'average_earning_assets',
        value: '3.5',
        definition_note:
          'Standalone Indian GAAP; annualised NII over average interest-earning assets.',
      }),
    ),
  );
  let release,
    started,
    held = false;
  const barrier = new Promise((r) => {
      release = r;
    }),
    ready = new Promise((r) => {
      started = r;
    });
  const matcher = (u) =>
    u.pathname.endsWith('/operating-metrics/workspace') && u.searchParams.get('symbol') === 'TCS';
  await page.route(matcher, async (r) => {
    if (!held) {
      held = true;
      const response = await r.fetch();
      started();
      await barrier;
      await r.fulfill({ response });
    } else await r.continue();
  });
  await page.getByRole('button', { name: 'Refresh operating dashboard', exact: true }).click();
  await ready;
  await page.getByLabel('Operating company', { exact: true }).selectOption('HDFCBANK');
  await page.getByRole('heading', { name: 'Net interest margin', exact: true }).first().waitFor();
  release();
  await page.unrouteAll({ behavior: 'wait' });
  const bank = await get(route('HDFCBANK', 'standalone'));
  assert.equal(bank.rows.filter((r) => r.metric === 'nim').length, 2);
  assert(bank.rows.filter((r) => r.metric === 'nim').every((r) => r.delta === null));
  assert.equal(
    await page.getByRole('heading', { name: 'Operating margin', exact: true }).count(),
    0,
  );
  await scan('operating-bank-bases');
  await shot('operating-bank-desktop.png');
  pass(
    'bank NIM denominators stay separate and a late real IT response cannot replace the selected bank workspace',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await scan('operating-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await shot('operating-mobile.png');
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await scan('operating-mobile-dark');
  await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  pass(
    'sector filters, cards, source controls and empty metrics fit mobile and pass sampled accessibility in both themes',
  );
  await context.request.delete(base + '/api/v1/documents/' + bankDoc.id);
  await page.getByRole('button', { name: 'Refresh operating dashboard', exact: true }).click();
  await page
    .getByText('No observations match the selected company, scope, frequency and collection.', {
      exact: true,
    })
    .waitFor();
  assert((await get(route('HDFCBANK', 'standalone'))).rows.every((r) => r.current === null));
  const latest = await get('/instruments/TCS/brief');
  assert.deepEqual(latest.facts, market.facts);
  assert.equal(latest.score, market.score);
  await post('/auth/logout', {});
  await page.goto(base + '/operating-dashboard');
  await page
    .getByRole('heading', { name: 'Your operating research stays private.', exact: true })
    .waitFor();
  assert.deepEqual(runtime_errors, []);
  pass(
    'source removal clears private operating values, shared market scores stay unchanged and logout removes access',
  );
  await fs.writeFile(
    path.join(root, 'evidence/browser-operating.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (e) {
  await shot('operating-failure.png');
  await fs.writeFile(
    path.join(root, 'evidence/browser-operating.json'),
    JSON.stringify({ error: e.message, results, runtime_errors, accessibility }, null, 2),
  );
  throw e;
} finally {
  await browser.close();
}
