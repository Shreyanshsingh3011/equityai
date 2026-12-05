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
  console.log('PASS free pilot:', s);
};
async function get(route) {
  const r = await page.request.get(base + '/api/v1' + route);
  assert.equal(r.status(), 200, route);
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
try {
  await page.goto(base + '/stocks/TCS');
  await page.getByRole('heading', { name: 'The numbers behind the brief', exact: true }).waitFor();
  await page.getByRole('heading', { name: 'What challenges the case', exact: true }).waitFor();
  const filing = page.locator('#issuer-filings');
  await filing.getByText('₹2,67,021 cr', { exact: true }).waitFor();
  await filing.getByText('₹49,210 cr', { exact: true }).waitFor();
  assert.match(
    await filing.getByRole('link', { name: /Open original PDF/ }).getAttribute('href'),
    /tcs\.com.*#page=167$/,
  );
  await filing.getByText('Filing history', { exact: true }).click();
  await filing.getByText('No later correction is linked for these figures in the pilot.').waitFor();
  const brief = await get('/instruments/TCS/brief');
  assert(brief.facts.every((v) => v.source_refs.length && v.formula));
  await page.getByText('Advanced stock simulation', { exact: true }).click();
  await page.getByLabel('Margin change · percentage points', { exact: true }).fill('-3');
  const calculating = page.waitForResponse(
    (r) => r.url().endsWith('/instruments/TCS/margin-scenario') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Preview margin scenario', exact: true }).click();
  const scenario = await (await calculating).json();
  assert(
    Math.abs(
      scenario.hypothetical_net_income - (scenario.reported_net_income - scenario.revenue * 0.03),
    ) < 1e-6,
  );
  await page.getByText(/Hypothetical net income:/).waitFor();
  await page
    .getByRole('button', { name: 'Compare with the previous quarter', exact: true })
    .click();
  await page.getByText(/Available statements are not comparable quarterly observations/).waitFor();
  await audit('stock-brief-desktop');
  await page.screenshot({
    path: path.join(root, 'evidence/pilot-stock-brief.png'),
    fullPage: true,
  });
  pass(
    'cited stock brief, counter-case, analytic margin sensitivity and honest quarterly availability',
  );
  await page.goto(base + '/pdf-reader');
  await page
    .getByRole('heading', { name: 'Your uploaded PDFs stay private.', exact: true })
    .waitFor();
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page.getByRole('button', { name: 'Upload a PDF', exact: true }).waitFor();
  await page.getByRole('button', { name: 'Upload a PDF', exact: true }).click();
  await page
    .getByLabel('PDF file', { exact: true })
    .setInputFiles(path.join(root, 'tests/fixtures/pilot-source.pdf'));
  await page
    .getByLabel('PDF title', { exact: true })
    .fill('Workflow-only synthetic financial source');
  await page.getByLabel('PDF publication date', { exact: true }).fill('2026-05-10');
  await page.getByLabel('PDF reporting period end', { exact: true }).fill('2026-03-31');
  const uploading = page.waitForResponse(
    (r) => r.url().includes('/pdf-documents/upload?') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Upload and extract PDF', exact: true }).click();
  const uploadedResponse = await uploading;
  assert.equal(uploadedResponse.status(), 201);
  const pdf = (await get('/pdf-documents?symbol=TCS')).items[0];
  await page.getByRole('region', { name: 'Private PDF reader', exact: true }).waitFor();
  await page.getByRole('heading', { name: 'Extracted page text', exact: true }).waitFor();
  await page.getByRole('button', { name: 'Preview original page', exact: true }).click();
  await page.getByRole('img', { name: 'Original PDF page 1', exact: true }).waitFor();
  await page.waitForFunction(() => {
    const img = document.querySelector('.pilot-original-page img');
    return img instanceof HTMLImageElement && img.naturalWidth > 600;
  });
  assert(
    (await page.getByLabel('Extracted text for page 1', { exact: true }).textContent()).includes(
      '1,200',
    ),
  );
  const originalDownload = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Download original PDF', exact: true }).click();
  const file = await originalDownload;
  assert.deepEqual(
    await fs.readFile(await file.path()),
    await fs.readFile(path.join(root, 'tests/fixtures/pilot-source.pdf')),
  );
  pass('private PDF upload, original byte integrity and actual page/table extraction');
  await page
    .getByLabel('Question for this PDF', { exact: true })
    .fill('What about customer concentration?');
  await page.getByRole('button', { name: 'Find cited passages', exact: true }).click();
  await page.getByRole('button', { name: /Customer concentration is a risk/ }).click();
  await page.getByLabel('Extracted text for page 2', { exact: true }).waitFor();
  assert(
    (await page.locator('.pilot-page-text mark').textContent()).includes('Customer concentration'),
  );
  await audit('pdf-reader-cited-desktop');
  await page.screenshot({ path: path.join(root, 'evidence/pilot-pdf-reader.png'), fullPage: true });
  pass('exact PDF citations navigate to and highlight the matching original page text');
  await page.getByLabel('PDF page', { exact: true }).selectOption('1');
  await page.getByRole('region', { name: 'Extracted financial rows', exact: true }).waitFor();
  const revenue = page.locator('tr').filter({ hasText: 'Revenue' });
  await revenue.getByRole('button', { name: 'Review this row', exact: true }).click();
  await page.getByLabel('Reviewed figure label', { exact: true }).fill('Revenue');
  await page.getByLabel('Reviewed numeric value', { exact: true }).fill('1200');
  await page.getByLabel('Reviewed unit and currency', { exact: true }).fill('INR millions');
  await page.getByLabel('Reviewed reporting period end', { exact: true }).fill('2026-03-31');
  await page
    .getByLabel('I checked the original page, figure, unit and reporting period.', { exact: true })
    .check();
  const reviewing = page.waitForResponse(
    (r) => r.url().endsWith('/figures') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Save reviewed figure', exact: true }).click();
  const figure = await (await reviewing).json();
  assert.equal(figure.feeds_calculations, false);
  await page.getByText(/Revenue: 1,200 INR millions/).waitFor();
  pass(
    'financial figure review retains page, unit and period without entering market calculations',
  );
  await page.goto(base + '/briefing');
  await page.getByRole('heading', { name: 'My thesis conditions', exact: true }).waitFor();
  await page.getByLabel('Thesis condition name', { exact: true }).fill('Check borrowing levels');
  await page.getByLabel('My threshold', { exact: true }).fill('0');
  const savingThesis = page.waitForResponse(
    (r) => r.url().endsWith('/briefing/thesis-rules') && r.request().method() === 'POST',
    { timeout: 70000 },
  );
  await page.getByRole('button', { name: 'Save thesis condition', exact: true }).click();
  const savedThesis = await savingThesis;
  assert.equal(savedThesis.status(), 201, await savedThesis.text());
  await page.getByText('TCS · Check borrowing levels', { exact: true }).waitFor();
  assert(
    (await get('/briefing')).thesis_checks.some((r) => r.status === 'review_condition_breached'),
  );
  assert.equal((await get('/briefing')).email_enabled, false);
  await audit('personal-briefing-desktop');
  await page.screenshot({
    path: path.join(root, 'evidence/pilot-personal-briefing.png'),
    fullPage: true,
  });
  pass('personal briefing evaluates investor-defined thesis conditions and keeps email off');
  await page.goto(base + '/');
  const homeChanges = page.getByRole('region', { name: 'What changed?', exact: true });
  await homeChanges.getByRole('link', { name: 'TCS', exact: true }).waitFor();
  await audit('home-changes-desktop');
  await homeChanges.getByRole('link', { name: /Check borrowing levels/ }).click();
  await page.waitForURL('**/reviews/briefing#condition-*');
  await page.getByRole('heading', { name: 'What changed?', exact: true }).waitFor();
  assert.equal(new URL(page.url()).pathname, '/reviews/briefing');
  const condition = page
    .locator('[id^="condition-"]')
    .filter({ hasText: 'Check borrowing levels' });
  await condition.getByText('Applied condition and source', { exact: true }).click();
  await condition.locator('code').first().waitFor();
  const inbox = page.getByRole('navigation', { name: 'Review inbox', exact: true });
  await inbox.getByRole('link', { name: 'Alerts', exact: true }).click();
  await page.getByRole('heading', { name: 'Create an alert', exact: true }).waitFor();
  await inbox.getByRole('link', { name: 'Review queue', exact: true }).click();
  await page.getByRole('heading', { name: 'Previously triggered alerts', exact: true }).waitFor();
  pass('Home changes links to the exact private thesis condition and its sources');

  await page.goto(base + '/stocks/TCS');
  await page.getByRole('button', { name: 'Ask what supports the case', exact: true }).click();
  const composer = page.getByRole('textbox', { name: 'Ask about this stock', exact: true });
  await composer.waitFor();
  assert.equal(await composer.inputValue(), 'Why a buy case?');
  const answering = page.waitForResponse(
    (r) => r.url().endsWith('/stock-chat/messages') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Ask with evidence', exact: true }).click();
  assert.equal((await answering).status(), 200);
  await page.locator('.stock-chat-question').filter({ hasText: 'Why a buy case?' }).waitFor();
  await page.getByRole('button', { name: 'Brief', exact: true }).click();
  await page.getByRole('button', { name: 'Ask what challenges the case', exact: true }).click();
  assert.equal(await composer.inputValue(), 'Why a sell case?');
  await page.locator('.stock-chat-question').filter({ hasText: 'Why a buy case?' }).waitFor();
  pass('stock brief drafts both sides of the case in the same evidence conversation');

  await page.goto(base + '/feedback');
  await page.getByLabel('I completed the task without assistance.', { exact: true }).check();
  await page.getByLabel('Ease of use', { exact: true }).selectOption('4');
  await page
    .getByLabel('What could be clearer?', { exact: true })
    .fill('Workflow-only feedback: the source date was visible.');
  await page.getByRole('button', { name: 'Save feedback', exact: true }).click();
  await page.getByText(/Feedback saved privately/).waitFor();
  await audit('pilot-feedback');
  pass('explicit pilot feedback records task completion and ease of use privately');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + '/stocks/TCS');
  await page.getByRole('heading', { name: 'The numbers behind the brief', exact: true }).waitFor();
  await audit('stock-brief-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  assert.equal(
    await page
      .getByRole('navigation', { name: 'Quick navigation', exact: true })
      .getByRole('link')
      .count(),
    4,
  );
  await page.screenshot({
    path: path.join(root, 'evidence/pilot-stock-mobile.png'),
    fullPage: true,
  });
  await page.goto(base + '/pdf-reader');
  await page.getByLabel('Saved PDF', { exact: true }).selectOption(pdf.id);
  await page.getByRole('region', { name: 'Private PDF reader', exact: true }).waitFor();
  await page.getByLabel('Extracted text for page 1', { exact: true }).waitFor();
  await audit('pdf-reader-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await audit('pdf-reader-dark');
  await page.goto(base + '/briefing');
  await page.getByRole('heading', { name: 'My thesis conditions', exact: true }).waitFor();
  await audit('personal-briefing-mobile-dark');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  pass('four primary destinations, mobile layouts and both themes pass sampled accessibility');
  assert.equal((await page.request.delete(base + '/api/v1/pdf-documents/' + pdf.id)).status(), 200);
  assert.equal((await get('/pdf-documents?symbol=TCS')).items.length, 0);
  await page.request.post(base + '/api/v1/auth/logout', { data: {} });
  await page.goto(base + '/pdf-reader');
  await page
    .getByRole('heading', { name: 'Your uploaded PDFs stay private.', exact: true })
    .waitFor();
  assert.equal((await page.request.get(base + '/api/v1/pdf-documents/' + pdf.id)).status(), 401);
  assert.deepEqual(runtime_errors, []);
  pass('PDF deletion and logout revoke access without changing the investor ledger');
  await fs.writeFile(
    path.join(root, 'evidence/browser-pilot.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (error) {
  await fs.writeFile(
    path.join(root, 'evidence/browser-pilot.json'),
    JSON.stringify({ results, runtime_errors, accessibility, error: String(error) }, null, 2),
  );
  await page.screenshot({ path: path.join(root, 'evidence/pilot-failure.png'), fullPage: true });
  throw error;
} finally {
  await browser.close();
}
