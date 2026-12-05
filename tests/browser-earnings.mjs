import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3071';
const browser = await chromium.launch({ headless: true, executablePath: browserPath }),
  context = await browser.newContext({ viewport: { width: 1440, height: 1100 } }),
  page = await context.newPage();
const results = [],
  runtime_errors = [],
  accessibility = [];
page.on('pageerror', (e) => runtime_errors.push(e.message));
const pass = (s) => {
  results.push(s);
  console.log('PASS earnings:', s);
};
async function get(route) {
  const r = await context.request.get(base + '/api/v1' + route);
  assert.equal(r.status(), 200);
  return r.json();
}
async function scan(screen) {
  await page.addScriptTag({ path: axePath });
  const r = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = r.violations.map((v) => ({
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
async function waitPost(suffix, button) {
  const response = page.waitForResponse(
    (r) => r.url().endsWith(suffix) && r.request().method() === 'POST',
  );
  await button.click();
  const r = await response;
  assert(r.ok(), await r.text());
  return r.json();
}
try {
  await page.goto(base + '/earnings?symbol=TCS');
  await page
    .getByRole('heading', { name: 'Your financial evidence stays private.', exact: true })
    .waitFor();
  assert.equal(
    (
      await context.request.get(base + '/api/v1/financial-evidence/observations?symbol=TCS')
    ).status(),
    401,
  );
  await scan('earnings-guest');
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page
    .getByRole('heading', { name: 'Reviewed evidence comes first.', exact: true })
    .waitFor();
  const marketBefore = await get('/instruments/TCS/brief');
  await waitPost(
    '/financial-evidence/worked-example',
    page.getByRole('button', { name: 'Explore a synthetic example', exact: true }),
  );
  await page
    .getByRole('heading', { name: 'Quarterly and annual comparisons', exact: true })
    .waitFor();
  const sales = page.locator('.earnings-table tbody tr').filter({ hasText: 'Revenue' });
  assert((await sales.textContent()).includes('1,200'));
  assert.equal(
    await page.getByLabel('Evidence collection', { exact: true }).inputValue(),
    'illustrative',
  );
  await scan('earnings-results-desktop');
  pass('private access, explicit synthetic example and exact period comparisons');
  await waitPost(
    '/financial-evidence/explain',
    page.getByRole('button', { name: 'Explain with sources', exact: true }),
  );
  const answer = page.getByRole('region', {
    name: 'Reviewed financial evidence answer',
    exact: true,
  });
  await answer.getByText(/0.43/).waitFor();
  await answer.locator('summary').click();
  assert.equal(await answer.locator('.earnings-source').count(), 2);
  await scan('earnings-cited-answer');
  await page
    .getByLabel('Question about reviewed statements', { exact: true })
    .fill('Why buy this stock?');
  await waitPost(
    '/financial-evidence/explain',
    page.getByRole('button', { name: 'Explain with sources', exact: true }),
  );
  await answer.getByText(/cannot establish a buy\/sell recommendation/).waitFor();
  pass(
    'source-pinned financial questions, supporting pages and unsupported recommendation handling',
  );
  await page.getByLabel('Reporting scope', { exact: true }).selectOption('standalone');
  await page
    .getByRole('heading', { name: 'Reviewed evidence comes first.', exact: true })
    .waitFor();
  await page.getByLabel('Reporting scope', { exact: true }).selectOption('consolidated');
  await page
    .getByRole('heading', { name: 'Quarterly and annual comparisons', exact: true })
    .waitFor();
  await page.getByLabel('Statement currency', { exact: true }).selectOption('USD');
  await page
    .getByRole('heading', { name: 'Reviewed evidence comes first.', exact: true })
    .waitFor();
  await page.getByLabel('Statement currency', { exact: true }).selectOption('INR');
  await page
    .getByRole('heading', { name: 'Quarterly and annual comparisons', exact: true })
    .waitFor();
  await page.getByLabel('Period basis', { exact: true }).selectOption('annual');
  await page.waitForFunction(() =>
    document.querySelector('.earnings-table tbody tr')?.textContent.includes('4,400'),
  );
  await page.getByLabel('Period basis', { exact: true }).selectOption('quarterly');
  await page.waitForFunction(() =>
    document.querySelector('.earnings-table tbody tr')?.textContent.includes('1,200'),
  );
  pass('scope, currency and annual/quarterly selections keep incompatible evidence separate');
  const ref = await context.request.post(base + '/api/v1/documents', {
    data: {
      symbol: 'TCS',
      title: 'Browser workflow source only',
      kind: 'quarterly_results',
      source_url: 'https://www.tcs.com/investor-relations/browser-fixture-only',
      published_on: '2026-10-15',
      period_end: '2026-09-30',
      excerpts: [
        {
          page: 1,
          text: 'Browser test only. Revenue 1,200 INR millions for 2026-07-01 to 2026-09-30, consolidated.',
        },
      ],
    },
  });
  assert.equal(ref.status(), 201);
  const doc = await ref.json();
  await page.getByRole('button', { name: 'Add an observation', exact: true }).click();
  await page.getByLabel('Source document', { exact: true }).selectOption(doc.id);
  await page.getByLabel('Reported amount', { exact: true }).fill('1200');
  await page.getByLabel('Period starts', { exact: true }).fill('2026-07-01');
  await page.getByLabel('Period ends', { exact: true }).fill('2026-09-30');
  await page.getByLabel('Exact supporting excerpt', { exact: true }).fill(doc.excerpts[0].text);
  await scan('earnings-candidate-form');
  await waitPost(
    '/financial-evidence/observations',
    page.getByRole('button', { name: 'Save candidate', exact: true }),
  );
  let article = page
    .locator('.earnings-observation')
    .filter({ hasText: 'Browser workflow source only' })
    .filter({ hasText: 'candidate' });
  await article.getByRole('button', { name: 'Review observation', exact: true }).waitFor();
  assert.equal(
    (await get('/financial-evidence/workspace?symbol=TCS')).status,
    'insufficient_evidence',
  );
  await article.getByRole('button', { name: 'Review observation', exact: true }).click();
  await page
    .getByLabel('Review note', { exact: true })
    .fill('Confirmed the source amount, unit, reporting scope and period in this workflow test.');
  await page.getByLabel(/I checked the original source, value/).check();
  await scan('earnings-review-confirmation');
  await waitPost('/review', page.getByRole('button', { name: 'Record review', exact: true }));
  assert.equal((await get('/financial-evidence/workspace?symbol=TCS')).rows[0].current, 1200000000);
  pass('real UI candidate entry, explicit personal review and exclusion before acceptance');
  article = page
    .locator('.earnings-observation')
    .filter({ hasText: 'Browser workflow source only' })
    .filter({ hasText: 'Personally reviewed' });
  await article.getByRole('button', { name: 'Create correction', exact: true }).click();
  await page.getByLabel('Reported amount', { exact: true }).fill('1250');
  await waitPost(
    '/financial-evidence/observations',
    page.getByRole('button', { name: 'Save candidate', exact: true }),
  );
  article = page
    .locator('.earnings-observation')
    .filter({ hasText: 'Browser workflow source only' })
    .filter({ hasText: 'candidate' });
  await article.getByRole('button', { name: 'Review observation', exact: true }).click();
  await page
    .getByLabel('Review note', { exact: true })
    .fill('Corrected workflow amount after reviewing original source context.');
  await page.getByLabel(/I checked the original source, value/).check();
  await waitPost('/review', page.getByRole('button', { name: 'Record review', exact: true }));
  let observations = (await get('/financial-evidence/observations?symbol=TCS')).items.filter(
    (v) => v.document_id === doc.id,
  );
  assert.equal(observations.find((v) => v.status === 'reviewed').value, '1250');
  assert.equal(observations.find((v) => v.status === 'superseded').value, '1200');
  pass('explicit correction preserves earlier value and replaces one current observation');
  await page.getByRole('button', { name: 'Earnings & quality', exact: true }).click();
  await page.getByLabel('Evidence collection', { exact: true }).selectOption('account_supplied');
  await page.waitForFunction(() =>
    document.querySelector('.earnings-table tbody tr')?.textContent.includes('1,250'),
  );
  await scan('earnings-personal-results');
  await page.screenshot({
    path: path.join(root, 'evidence/earnings-personal-results.png'),
    fullPage: true,
  });
  await page.getByLabel('Evidence collection', { exact: true }).selectOption('illustrative');
  await page.waitForFunction(() =>
    document.querySelector('.earnings-table tbody tr')?.textContent.includes('1,200'),
  );
  await page.screenshot({
    path: path.join(root, 'evidence/earnings-workspace.png'),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await scan('earnings-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({ path: path.join(root, 'evidence/earnings-mobile.png'), fullPage: true });
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await scan('earnings-mobile-dark');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  pass('desktop, mobile, both themes and all new forms pass sampled accessibility');
  assert.equal((await context.request.delete(base + '/api/v1/documents/' + doc.id)).status(), 200);
  assert.equal(
    (await get('/financial-evidence/observations?symbol=TCS')).items.filter(
      (v) => v.document_id === doc.id,
    ).length,
    0,
  );
  const marketAfter = await get('/instruments/TCS/brief');
  assert.deepEqual(marketAfter.facts, marketBefore.facts);
  assert.equal(marketAfter.score, marketBefore.score);
  await page.goto(base + '/stocks/TCS');
  await page.getByRole('button', { name: 'Results', exact: true }).click();
  await page
    .getByRole('heading', { name: 'The figures. The changes. The evidence.', exact: true })
    .waitFor();
  await scan('stock-results-tab');
  await context.request.post(base + '/api/v1/auth/logout', { data: {} });
  await page.goto(base + '/earnings');
  await page
    .getByRole('heading', { name: 'Your financial evidence stays private.', exact: true })
    .waitFor();
  assert.equal(
    (await context.request.get(base + '/api/v1/financial-evidence/workspace?symbol=TCS')).status(),
    401,
  );
  assert.deepEqual(runtime_errors, []);
  pass(
    'source deletion cascades, stock Results entry works, shared scores stay unchanged and logout revokes access',
  );
  await fs.writeFile(
    path.join(root, 'evidence/browser-earnings.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (error) {
  await fs.writeFile(
    path.join(root, 'evidence/browser-earnings.json'),
    JSON.stringify({ results, runtime_errors, accessibility, error: String(error) }, null, 2),
  );
  await page.screenshot({ path: path.join(root, 'evidence/earnings-failure.png'), fullPage: true });
  throw error;
} finally {
  await browser.close();
}
