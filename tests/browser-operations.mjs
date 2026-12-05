import { chromium, axePath, browserPath } from './browser-tools.mjs';
import { createHmac, randomBytes } from 'node:crypto';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3000';
const browser = await chromium.launch({
    headless: true,
    executablePath: browserPath,
  }),
  context = await browser.newContext(),
  page = await context.newPage();
const errors = [];
page.on('pageerror', (error) => errors.push(error.message));
const results = [];
const email = 'owner-' + randomBytes(8).toString('hex') + '@example.test',
  password = 'browser-owner-password-42';
function code(secret) {
  let bits = '';
  for (const char of secret)
    bits += 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'.indexOf(char).toString(2).padStart(5, '0');
  const bytes = Buffer.from(bits.match(/.{8}/g).map((v) => parseInt(v, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const hash = createHmac('sha1', bytes).update(counter).digest(),
    offset = hash[19] & 15;
  return ((hash.readUInt32BE(offset) & 0x7fffffff) % 1000000).toString().padStart(6, '0');
}
try {
  await page.goto(base + '/setup#key=local-browser-verification-key-not-for-production');
  await page.getByLabel('Your name').fill('Internal owner');
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill(password);
  await page.waitForFunction(
    () => document.querySelector('input[autocomplete="off"]')?.value.length >= 32,
  );
  await page.getByRole('button', { name: 'Create owner account', exact: true }).click();
  await page.getByRole('heading', { name: 'Connect your research sources.' }).waitFor();
  assert.equal(new URL(page.url()).hash, '');
  assert(await page.getByLabel('Upstox access token').isVisible());
  assert(await page.getByRole('button', { name: 'Use Upstox internally' }).isDisabled());
  results.push('owner setup and private source controls');
  await page.screenshot({ path: path.join(root, 'evidence/connections.png'), fullPage: true });
  await page.goto(base + '/security');
  await page.getByLabel('Current password').fill(password);
  await page.getByRole('button', { name: 'Set up authenticator' }).click();
  const secret = await page.locator('.secret-value').textContent();
  await page.getByLabel('Authenticator code', { exact: true }).fill(code(secret));
  await page.getByRole('button', { name: 'Confirm authenticator' }).click();
  await page.getByRole('button', { name: 'I have saved my recovery codes' }).waitFor();
  const codes = (await page.locator('pre').textContent()).trim().split('\n');
  assert.equal(codes.length, 8);
  await page.getByRole('button', { name: 'I have saved my recovery codes' }).click();
  results.push('authenticator enrollment and recovery-code handoff');
  await page.goto(base + '/account');
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill(password);
  await page.getByLabel('Authenticator or recovery code (if enabled)').fill(codes[0]);
  await page.locator('form').getByRole('button', { name: 'Sign in', exact: true }).click();
  await page.getByRole('heading', { name: 'Account details' }).waitFor();
  results.push('MFA recovery login');
  await page.goto(base + '/history');
  await page.getByRole('button', { name: 'Save current score', exact: true }).click();
  await page.locator('tbody tr').first().waitFor();
  assert.equal(await page.locator('tbody tr').count(), 1);
  results.push('saved score history');
  await page.goto(base + '/alerts');
  await page.getByLabel('Alert type').selectOption('score');
  await page.getByLabel('Score threshold (0–100)').fill('0');
  await page.getByRole('button', { name: 'Create alert', exact: true }).click();
  await page.getByText('Triggered', { exact: true }).waitFor();
  await page.getByLabel('Alert type').selectOption('event');
  await page.getByLabel('Event type').selectOption('earnings');
  await page.getByRole('button', { name: 'Create alert', exact: true }).click();
  await page.getByText('TCS event: earnings', { exact: true }).waitFor();
  await page.goto(base + '/events');
  await page
    .getByLabel('Announcement headline')
    .fill('Synthetic earnings release for browser testing');
  await page.getByLabel('HTTPS source reference').fill('https://example.test/filing/browser-test');
  await page.getByLabel('Published at (your local time)').fill('2026-11-10T10:00');
  await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Record event', exact: true }).click();
  await page
    .getByRole('link', { name: 'Synthetic earnings release for browser testing' })
    .waitFor();
  await page.goto(base + '/alerts');
  await page.getByText(/Synthetic earnings release for browser testing/).waitFor();
  assert.equal(await page.getByText('Triggered', { exact: true }).count(), 2);
  results.push('score and announcement alerts with cited source events');
  await page.goto(base + '/release');
  await page.getByRole('heading', { name: 'Check the research against its sources.' }).waitFor();
  const response = await page.request.get(base + '/api/v1/admin/validation/candidates?symbol=TCS');
  const preview = await response.json(),
    observation = preview.items.find((m) => m.id === '01-01');
  await page.getByLabel(/^Reference value/).fill(String(observation.value));
  await page.getByLabel('Independent source name').fill('Browser comparison fixture');
  await page.getByLabel('HTTPS reference URL').fill('https://example.test/reference');
  await page.getByLabel('Page, statement or source locator').fill('Statement page 12');
  await page.getByRole('checkbox').check();
  await page.getByRole('button', { name: 'Record comparison', exact: true }).click();
  await page.getByText(/Practice comparison passed/).waitFor();
  assert.equal(
    (await (await page.request.get(base + '/api/v1/admin/release')).json()).compared_indicators,
    0,
  );
  await page.getByRole('button', { name: 'Withdraw receipt', exact: true }).click();
  await page.getByLabel('Reason for withdrawal').fill('Withdraw synthetic browser comparison');
  await page.getByRole('button', { name: 'Confirm withdrawal', exact: true }).click();
  await page.getByText('Withdrawn', { exact: true }).waitFor();
  results.push('reference comparison, practice exclusion and immutable withdrawal');
  const audits = [];
  for (const route of [
    '/setup',
    '/connections',
    '/security',
    '/history',
    '/forgot-password',
    '/reset-password',
    '/verify-email',
    '/events',
    '/release',
  ]) {
    await page.goto(base + route);
    await page.locator('h1').waitFor();
    await page.waitForFunction(() => !document.querySelector('.loading'));
    await page.addScriptTag({ path: axePath });
    const scan = await page.evaluate(() =>
      window.axe.run(document, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
      }),
    );
    audits.push({
      route,
      violations: scan.violations.map((v) => ({
        id: v.id,
        impact: v.impact,
        nodes: v.nodes.map((n) => n.target),
      })),
    });
  }
  assert.deepEqual(errors, []);
  assert(
    audits.every((a) => a.violations.length === 0),
    JSON.stringify(audits),
  );
  await fs.writeFile(
    path.join(root, 'evidence/browser-operations.json'),
    JSON.stringify({ results, runtime_errors: errors, accessibility: audits }, null, 2),
  );
  console.log('PASS', results.join('; '), '· nine owner screens: zero accessibility violations');
} catch (error) {
  console.log(
    'Operations screen status:',
    await page.locator('[role="status"], [role="alert"]').allTextContents(),
  );
  console.log('Operations path:', new URL(page.url()).pathname);
  throw error;
} finally {
  await browser.close();
}
