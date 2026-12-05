import assert from 'node:assert/strict';
import { axePath, browserPath, chromium } from './browser-tools.mjs';

const base = process.env.BASE_URL || 'http://127.0.0.1:3073';
const browser = await chromium.launch({ headless: true, executablePath: browserPath });

try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 980 } });
  await page.goto(base + '/stocks/TCS');
  const panel = page.locator('#earnings-expectations');
  await panel.getByRole('heading', { name: 'Earnings versus expectations' }).waitFor();
  await panel
    .getByText('A comparable shareholder profit estimate is unavailable for this quarter.')
    .waitFor();
  await panel.getByLabel('Quarter ended').selectOption('2025-09-30');
  await panel.getByRole('heading', { name: 'Profit attributable to shareholders' }).waitFor();
  await panel.getByText('₹12,075', { exact: true }).waitFor();
  assert.match(
    await panel.getByRole('link', { name: 'Issuer results' }).getAttribute('href'),
    /tcs\.com.*#page=8$/,
  );
  assert.match(
    await panel.getByRole('link', { name: 'JM Financial estimates' }).getAttribute('href'),
    /jmflresearch\.com/,
  );

  await page.addScriptTag({ path: axePath });
  const desktop = await page.evaluate(() =>
    window.axe.run('#earnings-expectations', {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  assert.deepEqual(
    desktop.violations.map((item) => item.id),
    [],
  );

  await panel.getByRole('button', { name: 'Ask about this quarter' }).click();
  const composer = page.locator('.stock-chat textarea');
  await composer.waitFor();
  assert.equal(await composer.inputValue(), 'Compare earnings with expectations for 2025-09-30');
  await page.locator('.stock-chat button[type=submit]').click();
  const answer = page.getByRole('article', { name: 'Earnings comparison' });
  await answer.getByText(/reported ₹12,075\.00 crore/).waitFor();
  await answer.getByText(/Investments in securities are subject to market risk/).waitFor();
  assert.match(
    await answer.getByRole('link', { name: 'Issuer results' }).getAttribute('href'),
    /tcs\.com.*#page=8$/,
  );
  assert.equal(
    await answer.getByText('Applied parameters and results', { exact: true }).count(),
    0,
  );

  await page.setViewportSize({ width: 375, height: 900 });
  await page.getByRole('button', { name: 'Brief', exact: true }).click();
  await panel.getByRole('heading', { name: 'Earnings versus expectations' }).waitFor();
  assert.equal(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth), true);
  const mobile = await page.evaluate(() =>
    window.axe.run('#earnings-expectations', {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  assert.deepEqual(
    mobile.violations.map((item) => item.id),
    [],
  );
  const unsupported = await page.request.get(base + '/api/v1/issuer-filings/quarterly/HDFCBANK');
  assert.equal(unsupported.status(), 200);
  assert.deepEqual((await unsupported.json()).quarters, []);
  console.log(
    'PASS quarterly evidence: period history, missing estimates, citations, chat, mobile and accessibility',
  );
} finally {
  await browser.close();
}
