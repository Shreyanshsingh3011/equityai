/** Real browser journey against the running application. No API responses are mocked. */
import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const evidence = path.join(root, 'evidence');
await fs.mkdir(evidence, { recursive: true });
const base = process.env.BASE_URL || 'http://127.0.0.1:3000';
const executable =
  process.env.CHROME_PATH ||
  (process.platform === 'win32'
    ? 'C:/Program Files/Google/Chrome/Application/chrome.exe'
    : undefined);
const context = await chromium.launchPersistentContext(
  path.resolve(root, '../../work/browser-profile'),
  {
    headless: true,
    executablePath: executable,
    viewport: { width: 1440, height: 1050 },
    args: ['--disable-dev-shm-usage'],
    acceptDownloads: true,
  },
);
const page = context.pages()[0] || (await context.newPage());
await context.clearCookies();
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
const results = [];
async function check(name, fn) {
  const t = performance.now();
  await fn();
  results.push({ name, status: 'passed', milliseconds: Math.round(performance.now() - t) });
  console.log('PASS', name);
}
async function nav(url, text) {
  await page.goto(base + url);
  await page.getByRole('heading', { name: text, exact: true }).waitFor({ timeout: 60000 });
}
try {
  await check('dashboard and source label', async () => {
    await nav('/', 'A clearer view of the market.');
    await page.getByRole('region', { name: 'Issuer filings', exact: true }).waitFor();
    assert.equal(await page.getByRole('heading', { name: 'The research universe' }).count(), 0);
    assert(await page.getByText('DEMO WORKSPACE', { exact: true }).isVisible());
    await page.screenshot({ path: path.join(evidence, 'dashboard-desktop.png'), fullPage: true });
  });
  await check('keyboard stock search and detail', async () => {
    const quoteRequests = [];
    const record = (request) => {
      if (/\/instruments\/TCS\/(ohlcv|scores)\?/.test(request.url())) quoteRequests.push(request.url());
    };
    page.on('request', record);
    await page.keyboard.press(process.platform === 'darwin' ? 'Meta+k' : 'Control+k');
    const search = page.getByRole('textbox', { name: 'Search by company, symbol or ISIN' });
    await search.fill('TCS');
    await page.locator('.search-results a').first().waitFor();
    await search.press('ArrowDown');
    await page.keyboard.press('Enter');
    await page.getByRole('heading', { name: 'Tata Consultancy Services', exact: true }).waitFor();
    await page.getByRole('heading', { name: 'The numbers behind the brief', exact: true }).waitFor();
    assert.deepEqual(quoteRequests, [], 'the brief loads without chart or detailed score requests');
    await page.getByText('Advanced details', { exact: true }).click();
    await page.getByRole('button', { name: 'Overview', exact: true }).click();
    await page.getByRole('heading', { name: 'Price history', exact: true }).waitFor();
    await page.waitForFunction(() => performance.getEntriesByType('resource')
      .some((entry) => entry.name.includes('/instruments/TCS/ohlcv?')));
    assert(quoteRequests.some((url) => url.includes('/ohlcv?')));
    page.off('request', record);
    await page.getByRole('button', { name: 'Sources', exact: true }).click();
    await page.getByText('synthetic-demo-only', { exact: true }).first().waitFor();
    await page.getByRole('button', { name: 'All metrics', exact: false }).click();
    await page.getByLabel('Search metrics').fill('RSI 14');
    await page.getByText('RSI 14-day', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(evidence, 'stock-metrics.png'), fullPage: true });
  });
  await check('nested screening, save and CSV export', async () => {
    await nav('/screener', 'Find businesses worth a closer look.');
    await page.locator('tbody tr').first().waitFor();
    await page.getByRole('button', { name: 'Quality compounders', exact: true }).click();
    await page.getByText('Filters changed. Run the screen to update these results.', { exact: true }).waitFor();
    assert(await page.getByRole('button', { name: 'Export results', exact: true }).isDisabled());
    await page.getByText('Edit filters and nested rules', { exact: true }).click();
    await page.getByRole('button', { name: 'Add group', exact: false }).first().click();
    await page.getByRole('button', { name: 'Run screen', exact: true }).click();
    await page.locator('tbody tr').first().waitFor();
    await page.getByRole('button', { name: 'Save screen', exact: true }).click();
    await page.getByRole('status').filter({ hasText: 'Research screen saved' }).waitFor();
    const d = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export results', exact: true }).click();
    const download = await d;
    assert(download.suggestedFilename().endsWith('.csv'));
    const csv = await fs.readFile(await download.path(), 'utf8');
    const cutoff = (await (await page.request.get(base + '/api/v1/market/overview')).json()).as_of;
    assert(csv.includes('"data_status","data_cutoff"'));
    assert(csv.includes(`"simulated","${cutoff}"`));
  });
  await check('watchlist and isolated demo state', async () => {
    await nav('/watchlist', 'Your ideas, kept in view.');
    await page.getByLabel('Company to watch').selectOption('ABB');
    await page.getByRole('button', { name: 'Add to watchlist', exact: true }).click();
    await page.getByRole('button', { name: 'Remove ABB', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Remove ABB', exact: true }).click();
    await page
      .getByRole('button', { name: 'Remove ABB', exact: true })
      .waitFor({ state: 'detached' });
  });
  await check('portfolio import and transaction accounting', async () => {
    await nav('/portfolio', 'Know what your portfolio holds.');
    await page.locator('.stat-value').first().waitFor();
    await page.locator('input[type=file]').setInputFiles({
      name: 'holdings.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('symbol,side,date,quantity,price,fees\nABB,BUY,2026-11-10,2,6500,10\n'),
    });
    await page.getByRole('status').filter({ hasText: '1 transactions imported' }).waitFor();
    await page.locator('tbody').first().getByText('ABB', { exact: true }).waitFor();
    await page.screenshot({ path: path.join(evidence, 'portfolio-desktop.png'), fullPage: true });
  });
  await check('grounded multi-company research', async () => {
    await nav('/research', 'Conviction starts with clarity.');
    await page.getByRole('button', { name: 'Compare companies', exact: true }).click();
    await page.getByLabel('Company symbols').fill('TCS, INFY');
    await page.getByRole('button', { name: 'Generate research', exact: true }).click();
    await page
      .getByRole('heading', { name: 'Tata Consultancy Services', exact: true })
      .waitFor({ timeout: 60000 });
    await page.locator('.source-citation').first().waitFor();
    assert((await page.locator('.source-citation').count()) === 2);
    await page.screenshot({ path: path.join(evidence, 'research-desktop.png'), fullPage: true });
  });
  await check('backtest, execution diagnostics and fills', async () => {
    await page.route('**/api/v1/auth/me', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 750));
      await route.continue();
    });
    await nav('/backtest', 'Explore an idea through time.');
    await page.getByRole('button', { name: 'Run backtest', exact: true }).click();
    await page
      .getByRole('heading', { name: 'Simulation results', exact: true })
      .waitFor({ timeout: 60000 });
    await page.screenshot({ path: path.join(evidence, 'backtest-desktop.png'), fullPage: true });
    await page.getByRole('button', { name: 'Evaluation', exact: true }).click();
    await page.getByText('signal precedes every fill:', { exact: false }).waitFor();
    await page.getByRole('button', { name: 'Trade list', exact: true }).click();
    assert((await page.locator('tbody tr').count()) > 0);
    await page.unroute('**/api/v1/auth/me');
  });
  await check('in-app alert and disabled paid checkout', async () => {
    await nav('/alerts', 'Alerts, on your terms.');
    await page.getByLabel('Threshold (INR)').fill('1');
    await page.getByRole('button', { name: 'Create alert', exact: true }).click();
    await page.getByText('Triggered', { exact: true }).first().waitFor();
    await nav('/pricing', 'Choose your research horizon.');
    await page.getByRole('button', { name: 'Checkout unavailable', exact: false }).first().click();
    await page
      .getByRole('status')
      .filter({ hasText: 'Merchant provider is not configured' })
      .waitFor();
  });
  await check('mobile layout and navigation', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await nav('/', 'A clearer view of the market.');
    await page.getByRole('region', { name: 'Issuer filings', exact: true }).waitFor();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
    await page.screenshot({ path: path.join(evidence, 'dashboard-mobile.png'), fullPage: true });
    await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
    await page.getByText('More tools', { exact: true }).click();
    const researchTools = page.getByRole('navigation', { name: 'Research tools', exact: true });
    await researchTools.getByRole('link', { name: 'Market snapshot', exact: true }).click();
    await page.getByRole('heading', { name: 'Market snapshot', exact: true }).waitFor();
    await page.getByRole('heading', { name: 'The research universe', exact: true }).waitFor();
    await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
    await page
      .getByRole('navigation', { name: 'Research tools', exact: true })
      .getByRole('link', { name: /Metric library/ })
      .click();
    await page
      .getByRole('heading', { name: 'Every parameter. Every formula.', exact: true })
      .waitFor();
    await page.getByLabel('Search metrics').fill('forward');
    await page.getByText('Forward P/E when licensed estimates exist', { exact: true }).waitFor();
  });
  await check('dark mode and account export', async () => {
    await page.setViewportSize({ width: 1440, height: 1050 });
    await nav('/account', 'Your research, your controls.');
    const d = page.waitForEvent('download');
    await page.getByRole('button', { name: 'Export JSON', exact: true }).click();
    assert((await d).suggestedFilename() === 'equityai-account.json');
    await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
    assert((await page.locator('html').getAttribute('data-theme')) === 'dark');
    await page.screenshot({ path: path.join(evidence, 'account-dark.png'), fullPage: true });
    await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  });
  assert.deepEqual(errors, [], 'Browser runtime errors');
  await fs.writeFile(
    path.join(evidence, 'browser-results.json'),
    JSON.stringify({ base, results, runtime_errors: errors }, null, 2),
  );
  console.log('Browser journeys passed:', results.length);
} catch (error) {
  await page.screenshot({ path: path.join(evidence, 'browser-failure.png'), fullPage: true });
  await fs.writeFile(
    path.join(evidence, 'browser-results.json'),
    JSON.stringify({ base, results, runtime_errors: errors, error: String(error) }, null, 2),
  );
  throw error;
} finally {
  await context.close();
}
