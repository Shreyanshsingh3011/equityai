import assert from 'node:assert/strict';
import { chromium, browserPath, axePath } from './browser-tools.mjs';

const base = process.env.BASE_URL || 'http://127.0.0.1:3071';
const api = base + '/api/v1';
const browser = await chromium.launch({ headless: true, executablePath: browserPath });
const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
const page = await context.newPage();
const errors = [];
let demoId;
page.on('pageerror', error => errors.push(error.message));

async function audit() {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.addScriptTag({ path: axePath });
  const violations = await page.evaluate(async () =>
    (await window.axe.run({
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    })).violations.map(item => ({ id: item.id, nodes: item.nodes.map(node => node.target) })),
  );
  assert.deepEqual(violations, []);
}

try {
  await page.goto(base + '/reviews', { waitUntil: 'domcontentloaded' });
  await page.getByRole('heading', { name: 'Your reviews are personal.', exact: true }).waitFor();
  await Promise.all([
    page.waitForURL('**/reviews/results', { waitUntil: 'domcontentloaded' }),
    page.getByRole('link', { name: 'Results calendar', exact: true }).click(),
  ]);
  const tcs = page.getByRole('article', { name: 'TCS', exact: true });
  const infy = page.getByRole('article', { name: 'INFY', exact: true });
  const hdfc = page.getByRole('article', { name: 'HDFCBANK', exact: true });
  const icici = page.getByRole('article', { name: 'ICICIBANK', exact: true });
  await tcs.getByText('12 January 2027', { exact: true }).waitFor();
  await infy.getByText('13 January 2027', { exact: true }).waitFor();
  await tcs.getByText('Tentative date', { exact: true }).waitFor();
  await infy.getByText('Tentative date', { exact: true }).waitFor();
  await hdfc.getByText('Third week of January 2027', { exact: true }).waitFor();
  await icici.getByText('Date pending', { exact: true }).waitFor();
  assert.match(await tcs.getByRole('link', { name: /PDF page 93/ }).getAttribute('href'), /tcs\.com.*#page=93$/);
  assert.match(await hdfc.getByRole('link', { name: 'HDFC Bank compliance calendar' }).getAttribute('href'), /hdfc\.bank\.in.*financial-calendar$/);
  await audit();
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await audit();
  if (process.env.CALENDAR_SCREENSHOT)
    await page.screenshot({ path: process.env.CALENDAR_SCREENSHOT, fullPage: true });
  await page.getByRole('button', { name: 'My companies', exact: true }).click();
  await page.getByRole('heading', { name: 'See your followed companies', exact: true }).waitFor();
  const denied = await context.request.get(api + '/issuer-filings/calendar/followed');
  assert.equal(denied.status(), 401);
  console.log('PASS public calendar, source links, date certainty, and mobile accessibility in both themes');

  const auth = await context.request.post(api + '/auth/demo', { data: {} });
  assert.equal(auth.status(), 200);
  const user = await auth.json();
  assert(user.demo);
  demoId = user.id;
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: 'My companies', pressed: true, exact: true }).waitFor();
  await hdfc.waitFor();
  assert.equal(await icici.count(), 0);
  await page.getByRole('button', { name: 'All pilot companies', exact: true }).click();
  await icici.waitFor();
  const filings = await (await context.request.get(api + '/issuer-filings')).json();
  const version = filings.items.find(item => item.symbol === 'ICICIBANK').version;
  const followed = await context.request.post(api + '/issuer-filings/follows', {
    data: { symbol: 'ICICIBANK', version, rule: 'profit_trails_income' },
  });
  assert.equal(followed.status(), 201);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.getByRole('button', { name: 'My companies', pressed: true, exact: true }).waitFor();
  await icici.waitFor();
  assert.deepEqual(errors, []);
  console.log('PASS private calendar defaults to watched companies and includes a new filing thesis');
} finally {
  try {
    if (demoId) {
      const identity = await (await context.request.get(api + '/auth/me')).json();
      assert(identity.demo && identity.id === demoId);
      assert.equal((await context.request.delete(api + '/account')).status(), 200);
    }
  } finally {
    await browser.close();
  }
}
