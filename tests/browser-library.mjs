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
const runtime_errors = [],
  results = [],
  accessibility = [];
page.on('pageerror', (e) => runtime_errors.push(e.message));
function pass(value) {
  results.push(value);
  console.log('PASS library:', value);
}
async function audit(screen) {
  await page.addScriptTag({ path: axePath });
  const scan = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = scan.violations.map((v) => ({
    id: v.id,
    nodes: v.nodes.map((n) => n.target),
  }));
  accessibility.push({ screen, violations });
  assert.equal(violations.length, 0, JSON.stringify(violations));
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    window.scrollTo(0, 0);
  });
}
async function get(route) {
  const r = await page.request.get(base + '/api/v1' + route);
  assert.equal(r.status(), 200, route);
  return r.json();
}
try {
  await page.goto(base + '/documents');
  await page
    .getByRole('heading', { name: 'Your research library stays private.', exact: true })
    .waitFor();
  await audit('document-room-guest');
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page
    .getByRole('heading', { name: 'Start with the original source.', exact: true })
    .waitFor();
  pass('private workspace starts without fabricated documents');
  await page.getByRole('button', { name: 'Add source reference', exact: true }).click();
  await page
    .getByLabel('Document title', { exact: true })
    .fill('Workflow reference — illustrative text');
  await page
    .getByLabel('Original HTTPS source link', { exact: true })
    .fill('https://example.com/workflow-report.pdf');
  await page.getByLabel('Publication date', { exact: true }).fill('2026-05-10');
  await page.getByLabel('Reporting period end · optional', { exact: true }).fill('2026-03-31');
  await page.getByLabel('Source page 1', { exact: true }).fill('12');
  await page
    .getByLabel('Source excerpt 1', { exact: true })
    .fill(
      'Operating margin is discussed in this user-authored workflow fixture. It is not a real company disclosure.',
    );
  await audit('document-reference-editor');
  await page.getByRole('button', { name: 'Save source reference', exact: true }).click();
  await page
    .getByRole('heading', { name: 'Workflow reference — illustrative text', exact: true })
    .waitFor();
  const docs = await get('/documents?symbol=TCS');
  assert.equal(docs.items.length, 1);
  assert.equal(docs.items[0].verification_status, 'investor_added_unverified');
  await page.getByText('1 saved page excerpts', { exact: true }).click();
  assert.equal(
    await page.getByRole('link', { name: 'Page 12 ↗', exact: true }).getAttribute('href'),
    'https://example.com/workflow-report.pdf#page=12',
  );
  await audit('document-room-desktop');
  await page.screenshot({
    path: path.join(root, 'evidence/document-room-desktop.png'),
    fullPage: true,
  });
  pass('saved source retains original link, page, dates and unverified provenance');
  await page.getByLabel('Words in an excerpt', { exact: true }).fill('OPERATING margin');
  await page.getByRole('button', { name: 'Find passages', exact: true }).click();
  await page.getByText('1 matching passages', { exact: true }).waitFor();
  assert(await page.locator('.library-search').isVisible());
  const downloading = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export reference', exact: true }).click();
  const file = await downloading;
  const exported = JSON.parse(await fs.readFile(await file.path(), 'utf8'));
  assert.equal(exported.content_hash, docs.items[0].content_hash);
  assert.equal(exported.excerpts[0].page, 12);
  pass('literal passage search and provenance export preserve stored content');
  const version = (await get('/stock-chat/parameters')).dataset_version;
  const answers = [];
  for (const [as_of, bullish_above] of [
    ['2026-11-09', 65],
    ['2026-11-10', 80],
  ]) {
    const r = await page.request.post(base + '/api/v1/stock-chat/messages', {
      data: {
        conversation_id: crypto.randomUUID(),
        symbol: 'TCS',
        question: 'Why a buy case?',
        dataset_version: version,
        as_of,
        bullish_above,
      },
    });
    assert.equal(r.status(), 200);
    answers.push(await r.json());
  }
  await page.goto(
    base + '/research-changes?symbol=TCS&after_id=' + encodeURIComponent(answers[1].id),
  );
  await page.getByRole('heading', { name: 'Choose your snapshots', exact: true }).waitFor();
  assert.equal(
    await page.getByLabel('Later analysis', { exact: true }).inputValue(),
    answers[1].id,
  );
  await page.getByLabel('Earlier analysis', { exact: true }).selectOption(answers[0].id);
  await page.getByRole('button', { name: 'Compare saved analyses', exact: true }).click();
  await page.getByRole('heading', { name: 'Your evidence, side by side.', exact: true }).waitFor();
  assert(await page.getByText('bullish above', { exact: true }).isVisible());
  assert(
    (
      await page.getByRole('region', { name: 'Observation comparison', exact: true }).textContent()
    ).includes('Difference'),
  );
  await audit('research-changes-desktop');
  await page.screenshot({
    path: path.join(root, 'evidence/research-changes-desktop.png'),
    fullPage: true,
  });
  const downloadChanges = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export comparison', exact: true }).click();
  const changesFile = await downloadChanges;
  const changes = JSON.parse(await fs.readFile(await changesFile.path(), 'utf8'));
  assert.equal(changes.before.evidence_hash, answers[0].evidence_hash);
  assert.equal(changes.after.evidence_hash, answers[1].evidence_hash);
  assert(changes.changed_observations > 0);
  assert.equal(changes.parameter_changes[0].parameter, 'bullish_above');
  pass('saved snapshots show actual numeric and parameter changes with evidence digests');
  await page.setViewportSize({ width: 390, height: 844 });
  await audit('research-changes-mobile-light');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.screenshot({
    path: path.join(root, 'evidence/research-changes-mobile.png'),
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await audit('research-changes-dark');
  await page.goto(base + '/documents?symbol=TCS');
  await page
    .getByRole('heading', { name: 'Workflow reference — illustrative text', exact: true })
    .waitFor();
  await audit('document-room-mobile-dark');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  await audit('document-room-mobile-light');
  await page.screenshot({
    path: path.join(root, 'evidence/document-room-mobile.png'),
    fullPage: true,
  });
  pass('mobile layout, both themes and keyboard-accessible comparison have no sampled violations');
  await page.getByRole('button', { name: 'Delete reference', exact: true }).click();
  await page.getByRole('button', { name: 'Delete reference permanently', exact: true }).click();
  await page
    .getByRole('heading', { name: 'Start with the original source.', exact: true })
    .waitFor();
  assert.equal((await get('/documents?symbol=TCS')).items.length, 0);
  await page.request.post(base + '/api/v1/auth/logout', { data: {} });
  await page.goto(base + '/research-changes');
  await page
    .getByRole('heading', { name: 'Your research library stays private.', exact: true })
    .waitFor();
  assert.equal(
    await page.getByRole('region', { name: 'Observation comparison', exact: true }).count(),
    0,
  );
  assert.equal((await page.request.get(base + '/api/v1/documents?symbol=TCS')).status(), 401);
  pass('reference deletion and logout remove access to private research');
  assert.deepEqual(runtime_errors, []);
  await fs.writeFile(
    path.join(root, 'evidence/browser-library.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (error) {
  await fs.writeFile(
    path.join(root, 'evidence/browser-library.json'),
    JSON.stringify({ results, runtime_errors, accessibility, error: String(error) }, null, 2),
  );
  await page.screenshot({ path: path.join(root, 'evidence/library-failure.png'), fullPage: true });
  throw error;
} finally {
  await browser.close();
}
