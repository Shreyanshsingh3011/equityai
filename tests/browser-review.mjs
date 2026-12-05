import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3071';
const browser = await chromium.launch({ headless: true, executablePath: browserPath });
const context = await browser.newContext({
    viewport: { width: 1440, height: 1100 },
    acceptDownloads: true,
  }),
  page = await context.newPage();
const errors = [],
  results = [],
  accessibility = [];
page.on('pageerror', (e) => errors.push(e.message));
function passed(value) {
  results.push(value);
  console.log('PASS review:', value);
}
async function get(route) {
  const r = await page.request.get(base + '/api/v1' + route);
  assert.equal(r.status(), 200);
  return r.json();
}
async function audit(screen) {
  await page.addScriptTag({ path: axePath });
  const value = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = value.violations.map((v) => ({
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
const money = (value) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    maximumFractionDigits: 0,
  }).format(value);
try {
  await page.goto(base + '/portfolio-review');
  await page.getByRole('heading', { name: 'Your portfolio stays private.', exact: true }).waitFor();
  await page.getByRole('button', { name: 'Try sample holdings', exact: true }).click();
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).waitFor();
  const initial = await get('/portfolio-review');
  assert.equal(
    await page.getByLabel('One company maximum percent', { exact: true }).inputValue(),
    '',
  );
  assert.equal(initial.positions.length, 4);
  passed('isolated sample holdings with no recommended limits');
  await page.getByLabel('One company maximum percent', { exact: true }).fill('10');
  await page.getByLabel('One sector maximum percent', { exact: true }).fill('60');
  await page.getByRole('button', { name: 'Save my limits', exact: true }).click();
  await page.getByRole('heading', { name: /concentration checks need a look/ }).waitFor();
  assert.equal((await get('/portfolio-review')).limits.revision, 1);
  await page.getByLabel('Hypothetical market move percent', { exact: true }).fill('-10');
  const before = (await get('/portfolios')).transactions;
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  await page.getByRole('heading', { name: 'Hypothetical scenario', exact: true }).waitFor();
  assert.equal(
    await page.locator('.stress-results .stat-value').nth(1).textContent(),
    money(initial.nav * 0.9),
  );
  assert.deepEqual((await get('/portfolios')).transactions, before);
  await audit('portfolio-review-desktop-light');
  await page.screenshot({
    path: path.join(root, 'evidence/portfolio-review-desktop.png'),
    fullPage: true,
  });
  passed('saved user limits and analytic stress preview preserve holdings');
  const sector = initial.sectors[0].sector;
  await page.getByLabel('Scenario sector override', { exact: true }).selectOption(sector);
  await page.getByLabel('Hypothetical sector move percent', { exact: true }).fill('-25');
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  await page.getByRole('heading', { name: 'Hypothetical scenario', exact: true }).waitFor();
  const expected = initial.positions.reduce(
    (total, p) => total + p.value * (p.sector === sector ? 0.75 : 0.9),
    0,
  );
  assert.equal(
    await page.locator('.stress-results .stat-value').nth(1).textContent(),
    money(expected),
  );
  const downloading = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export review', exact: true }).click();
  const file = await downloading;
  assert.equal(file.suggestedFilename(), 'equityai-portfolio-review.json');
  const exported = JSON.parse(await fs.readFile(await file.path(), 'utf8'));
  assert.equal(exported.scenario.assumptions.sector_shocks[sector], -25);
  assert.equal(exported.review.data_status, 'simulated');
  passed('sector overrides and exported assumptions match the source snapshot');
  const anotherSector = initial.sectors[1].sector;
  await page.getByLabel('Add sector override', { exact: true }).selectOption(anotherSector);
  await page.getByLabel(anotherSector + ' hypothetical move percent', { exact: true }).fill('5');
  const comparing = page.waitForResponse(
    (r) => r.url().endsWith('/portfolio-review/stress') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  const compared = await comparing;
  assert.equal(compared.status(), 200);
  const scenario = await compared.json();
  assert.deepEqual(scenario.assumptions.sector_shocks, { [sector]: -25, [anotherSector]: 5 });
  const breakdown = page.getByRole('region', { name: 'Sector impact breakdown', exact: true });
  await breakdown.waitFor();
  assert.equal(await breakdown.getByRole('listitem').count(), initial.sectors.length);
  assert.equal(await breakdown.getByText(/from this override/).count(), 2);
  await page.getByLabel('Scenario name', { exact: true }).fill('Bank and market exercise');
  await page.getByRole('button', { name: 'Save assumptions', exact: true }).click();
  await page.getByRole('status').filter({ hasText: 'Saved “Bank and market exercise”.' }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await audit('multi-sector-scenario-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.getByRole('button', { name: 'Remove ' + anotherSector, exact: true }).click();
  assert.equal(await breakdown.count(), 0);
  passed('multiple overrides show sector attribution and editing clears the old preview');

  const comparison = page.getByRole('region', {
    name: 'Pinned portfolio scenario comparison',
    exact: true,
  });
  async function runAndPin() {
    await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
    await page.getByRole('button', { name: 'Pin for comparison', exact: true }).click();
  }
  await runAndPin();
  await page.getByRole('button', { name: 'Scenario pinned', exact: true }).waitFor();
  await page.getByLabel('Hypothetical sector move percent', { exact: true }).fill('15');
  await runAndPin();
  assert.equal(await comparison.getByRole('columnheader', { name: /Scenario [12]/ }).count(), 2);
  const difference = comparison.getByRole('row', { name: /Difference from Scenario 1/ });
  assert.equal(await difference.getByRole('cell').count(), 2);
  const downloadComparison = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export review', exact: true }).click();
  const receipt = JSON.parse(await fs.readFile(await (await downloadComparison).path(), 'utf8'));
  assert.deepEqual(
    receipt.comparison.map((pin) => pin.scenario.assumptions.sector_shocks[sector]),
    [-25, 15],
  );
  assert(
    receipt.comparison.every(
      (pin) => pin.scenario.portfolio_fingerprint === initial.portfolio_fingerprint,
    ),
  );
  assert(
    Math.abs(
      receipt.comparison[1].scenario.projected_value -
        receipt.comparison[0].scenario.projected_value -
        initial.sectors[0].value * 0.4,
    ) < 1e-7,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await audit('pinned-scenarios-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await comparison.focus();
  await page.keyboard.press('End');
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.getByRole('button', { name: 'Remove scenario 1', exact: true }).click();
  await comparison.getByRole('row', { name: /Difference from Scenario 2/ }).waitFor();
  passed(
    'pinned scenarios share one price snapshot, export their inputs and update the comparison after removal',
  );
  const trade = await page.request.post(base + '/api/v1/portfolios/transactions', {
    data: { symbol: 'TCS', side: 'BUY', date: '2026-11-10', quantity: 1, price: 100, fees: 0 },
  });
  assert.equal(trade.status(), 200);
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  await page.getByRole('alert').filter({ hasText: 'holdings or source changed' }).waitFor();
  await page.getByRole('button', { name: 'Refresh review', exact: true }).click();
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).waitFor();
  await page.getByRole('status').filter({ hasText: 'Holdings or prices changed.' }).waitFor();
  assert.equal(await comparison.count(), 0);
  await page.getByLabel('Scenario sector override', { exact: true }).selectOption('');
  await page.getByLabel('Hypothetical market move percent', { exact: true }).fill('0');
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  await page.getByRole('heading', { name: 'Hypothetical scenario', exact: true }).waitFor();
  assert.equal(await page.locator('.stress-results .stat-value').nth(2).textContent(), money(0));
  passed('changed holdings invalidate old scenarios; zero-move previews remain exact');
  await page.reload();
  const saved = page
    .locator('.scenario-library-list li')
    .filter({ hasText: 'Bank and market exercise' });
  await saved.waitFor();
  await saved.getByRole('button', { name: 'Load assumptions', exact: true }).click();
  assert.equal(
    await page.getByLabel('Hypothetical market move percent', { exact: true }).inputValue(),
    '-10',
  );
  assert.equal(
    await page.getByLabel('Hypothetical sector move percent', { exact: true }).inputValue(),
    '-25',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await audit('saved-scenario-library-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  const runningSaved = page.waitForResponse(
    (r) => r.url().endsWith('/portfolio-review/stress') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  const rerun = await runningSaved;
  assert.equal(rerun.status(), 200);
  const fresh = await rerun.json();
  assert.notEqual(fresh.portfolio_fingerprint, initial.portfolio_fingerprint);
  assert.deepEqual(fresh.assumptions.sector_shocks, scenario.assumptions.sector_shocks);
  await page
    .getByRole('button', { name: 'Remove saved scenario Bank and market exercise', exact: true })
    .click();
  await page
    .getByRole('button', { name: 'Confirm removal of Bank and market exercise', exact: true })
    .click();
  await page.getByText('No saved scenarios yet.', { exact: true }).waitFor();
  assert.deepEqual((await get('/portfolio-review/scenarios')).items, []);
  const unheld = ['Metals', 'Automobiles', 'Energy', 'Healthcare', 'Consumer Staples'].find(
    (name) => initial.sectors.every((item) => item.sector !== name),
  );
  assert(unheld);
  const partial = await page.request.post(base + '/api/v1/portfolio-review/scenarios', {
    data: {
      request_id: crypto.randomUUID(),
      name: 'Former sector exercise',
      market_shock_pct: -12.35,
      sector_shocks: { [sector]: -16.25, [unheld]: -30 },
    },
  });
  assert.equal(partial.status(), 201);
  await page.reload();
  await page
    .getByText('Overrides without matching holdings: ' + unheld + '.', { exact: true })
    .waitFor();
  await page.getByRole('button', { name: 'Load available moves', exact: true }).click();
  assert.equal(
    await page.getByLabel('Hypothetical market move percent', { exact: true }).inputValue(),
    '-12.35',
  );
  const runningPartial = page.waitForResponse(
    (r) => r.url().endsWith('/portfolio-review/stress') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).click();
  const partialResult = await runningPartial;
  assert.equal(partialResult.status(), 200);
  assert.deepEqual((await partialResult.json()).assumptions.sector_shocks, { [sector]: -16.25 });
  await page.setViewportSize({ width: 1440, height: 1100 });
  passed('saved assumptions survive reload, use current holdings and can be removed');
  assert.equal(
    (
      await page.request.post(base + '/api/v1/journal', {
        data: { symbol: 'TCS', title: 'Revisit the margin thesis', review_on: '2000-01-01' },
      })
    ).status(),
    201,
  );
  assert.equal(
    (
      await page.request.post(base + '/api/v1/alerts', {
        data: { symbol: 'TCS', kind: 'price', op: 'above', price: 1 },
      })
    ).status(),
    200,
  );
  await page.goto(base + '/reviews');
  await page.getByRole('link', { name: /Revisit the margin thesis/ }).waitFor();
  const centre = await get('/review-centre');
  assert.equal(centre.due_notes.length, 1);
  assert.equal(centre.triggered_alerts.length, 1);
  assert(centre.portfolio_breaches.length > 0);
  await audit('review-centre-desktop-light');
  await page.screenshot({
    path: path.join(root, 'evidence/review-centre-desktop.png'),
    fullPage: true,
  });
  await page.getByRole('link', { name: /Revisit the margin thesis/ }).click();
  await page.getByLabel('Note title', { exact: true }).waitFor();
  assert.equal(
    await page.getByLabel('Note title', { exact: true }).inputValue(),
    'Revisit the margin thesis',
  );
  await page.getByLabel('Review date · optional', { exact: true }).fill('2099-01-01');
  await page.getByRole('button', { name: 'Save research note', exact: true }).click();
  await page.getByRole('status').filter({ hasText: 'Research note saved' }).waitFor();
  await page.goto(base + '/reviews');
  await page.getByRole('heading', { name: 'Research to revisit', exact: true }).waitFor();
  assert.equal(await page.getByRole('link', { name: /Revisit the margin thesis/ }).count(), 0);
  passed('due journal links open the owned note and a later review date clears the due queue');
  await page.setViewportSize({ width: 390, height: 844 });
  await audit('review-centre-mobile-light');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({
    path: path.join(root, 'evidence/review-centre-mobile.png'),
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await audit('review-centre-dark');
  await page.goto(base + '/portfolio-review');
  await page.getByRole('button', { name: 'Preview scenario', exact: true }).waitFor();
  await audit('portfolio-review-mobile-dark');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  await audit('portfolio-review-mobile-light');
  await page.screenshot({
    path: path.join(root, 'evidence/portfolio-review-mobile.png'),
    fullPage: true,
  });
  passed('mobile layouts, keyboard access and both themes remain accessible');
  assert.deepEqual(errors, []);
  await fs.writeFile(
    path.join(root, 'evidence/browser-review.json'),
    JSON.stringify({ results, runtime_errors: errors, accessibility }, null, 2),
  );
  console.log(
    'PASS portfolio review:',
    results.length,
    'journeys,',
    accessibility.length,
    'accessible screens',
  );
} catch (error) {
  await page.screenshot({ path: path.join(root, 'evidence/review-failure.png'), fullPage: true });
  await fs.writeFile(
    path.join(root, 'evidence/browser-review.json'),
    JSON.stringify(
      { results, runtime_errors: errors, accessibility, error: String(error) },
      null,
      2,
    ),
  );
  throw error;
} finally {
  await browser.close();
}
