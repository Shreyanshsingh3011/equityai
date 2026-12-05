import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const base = process.env.BASE_URL || 'http://127.0.0.1:3071';
const browser = await chromium.launch({
  headless: true,
  executablePath: browserPath,
});
const context = await browser.newContext({
  viewport: { width: 1440, height: 1100 },
  acceptDownloads: true,
});
const page = await context.newPage();
const errors = [],
  results = [],
  accessibility = [];
function passed(name) {
  results.push(name);
  console.log('PASS workspace:', name);
}
page.on('pageerror', (e) => errors.push(e.message));
async function audit(screen) {
  await page.addScriptTag({ path: axePath });
  const result = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = result.violations.map((v) => ({
    id: v.id,
    nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary })),
  }));
  accessibility.push({ screen, violations });
  assert.equal(violations.length, 0, JSON.stringify(violations));
}
try {
  await page.goto(base + '/');
  await page.getByRole('heading', { name: 'A clearer view of the market.', exact: true }).waitFor();
  assert(await page.getByRole('link', { name: /Compare stocks Two to four/ }).isVisible());
  assert(await page.getByRole('link', { name: /Research journal Your thesis/ }).isVisible());
  await audit('investor-home-guest');
  results.push('public investor overview opens without owner bootstrap');
  assert.equal((await page.request.post(base + '/api/v1/auth/demo')).status(), 200);
  await page.goto(base + '/compare');
  await page.getByRole('button', { name: 'Compare stocks', exact: true }).click();
  await page.locator('.comparison-results tbody').waitFor();
  const expected = await (
    await page.request.post(base + '/api/v1/research/compare', {
      data: { symbols: ['TCS', 'INFY'], model: 'long_term' },
    })
  ).json();
  assert(
    (await page.locator('.comparison-results tbody').textContent()).includes(
      String(Math.round(expected.items[0].analysis.score)),
    ),
  );
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export comparison', exact: true }).click();
  assert.equal((await download).suggestedFilename(), 'equityai-comparison.csv');
  await audit('stock-comparison-light');
  await page.screenshot({
    path: path.join(root, 'evidence/workspace-comparison-desktop.png'),
    fullPage: true,
  });
  await page.getByLabel('Research horizon', { exact: true }).selectOption('swing');
  assert.equal(await page.locator('.comparison-results').count(), 0);
  await page.getByRole('button', { name: 'Compare stocks', exact: true }).click();
  await page.locator('.comparison-results').waitFor();
  assert((await page.locator('.comparison-source').textContent()).includes('Swing research'));
  results.push(
    'comparison uses actual API observations, switches horizon and exports source-labelled data',
  );
  await page.goto(base + '/research?symbol=TCS');
  await page.getByRole('button', { name: 'Why a buy case?', exact: true }).click();
  await page.getByRole('article', { name: 'Research answer' }).waitFor();
  await page.getByRole('link', { name: 'Save to research journal', exact: false }).click();
  await page.getByRole('region', { name: 'Research note editor' }).waitFor();
  await page.getByText('Saved research answer attached', { exact: true }).waitFor();
  await page.getByLabel('Note title', { exact: true }).fill('TCS pricing power thesis');
  await page
    .getByLabel('My thesis', { exact: true })
    .fill('Review profitability against sector peers before forming a view.');
  await page
    .getByLabel('Risks and counter-evidence', { exact: true })
    .fill('Demand and valuation could weaken the case.');
  await page.getByLabel('Review date · optional', { exact: true }).fill('2026-12-01');
  await page.getByRole('button', { name: 'Save research note', exact: true }).click();
  await page.getByRole('button', { name: 'TCS pricing power thesis', exact: true }).waitFor();
  const saved = await (await page.request.get(base + '/api/v1/journal')).json();
  assert(
    saved.items[0].evidence.evidence_hash.length === 64 &&
      saved.items[0].evidence.data_status === 'simulated',
  );
  await page.getByRole('button', { name: 'TCS pricing power thesis', exact: true }).click();
  await page.getByLabel('Research status', { exact: true }).selectOption('reviewing');
  await audit('research-journal-editor-light');
  await page.screenshot({
    path: path.join(root, 'evidence/workspace-journal-desktop.png'),
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Save research note', exact: true }).click();
  await page.locator('.journal-status').filter({ hasText: 'Under review' }).waitFor();
  assert.equal(
    (await (await page.request.get(base + '/api/v1/journal')).json()).items[0].revision,
    2,
  );
  const journalDownload = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export journal', exact: true }).click();
  assert.equal((await journalDownload).suggestedFilename(), 'equityai-research-journal.json');
  results.push(
    'journal retains verified evidence, editable thesis, counter-case, review date and conflict-safe revisions',
  );
  await page.goto(base + '/');
  await page.getByRole('link', { name: 'Continue your research', exact: false }).waitFor();
  await audit('investor-home-personal');
  await page.screenshot({
    path: path.join(root, 'evidence/workspace-home-desktop.png'),
    fullPage: true,
  });
  await page.getByRole('link', { name: 'Continue your research', exact: false }).click();
  await page.getByRole('article', { name: 'Research answer' }).waitFor();
  assert.equal(await page.getByRole('article', { name: 'Research answer' }).count(), 1);
  await page.getByText('Saved evidence verified.', { exact: false }).waitFor();
  results.push('personal home resumes the existing conversation with its original parameters');
  await page.goto(base + '/journal');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'TCS pricing power thesis', exact: true }).click();
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await audit('research-journal-mobile');
  await page.screenshot({
    path: path.join(root, 'evidence/workspace-journal-mobile.png'),
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await audit('research-journal-dark');
  await page.screenshot({
    path: path.join(root, 'evidence/workspace-journal-dark.png'),
    fullPage: true,
  });
  results.push('mobile journal and dark theme retain readable forms and fit the viewport');
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.getByRole('button', { name: 'Close note editor', exact: true }).click();
  assert.equal((await page.request.post(base + '/api/v1/auth/logout')).status(), 200);
  assert.equal((await page.request.post(base + '/api/v1/auth/demo')).status(), 200);
  await page.route('**/api/v1/auth/me', async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 750));
    await route.continue();
  });
  await page.reload();
  await page.getByRole('button', { name: 'New research note', exact: true }).click();
  await page
    .getByLabel('Note title', { exact: true })
    .fill('Editor stays open after account loading');
  assert.equal(
    await page.getByLabel('Note title', { exact: true }).inputValue(),
    'Editor stays open after account loading',
  );
  await page.unroute('**/api/v1/auth/me');
  await page.getByRole('heading', { name: 'Your next idea starts here.', exact: true }).waitFor();
  assert.equal(await page.getByText('TCS pricing power thesis', { exact: true }).count(), 0);
  results.push(
    'a second investor has an isolated journal and a stable editor after delayed sign-in checks',
  );
  assert.deepEqual(errors, []);
  await fs.writeFile(
    path.join(root, 'evidence/browser-workspace.json'),
    JSON.stringify({ results, runtime_errors: errors, accessibility }, null, 2),
  );
  console.log(
    'PASS investor workspace:',
    results.length,
    'journeys,',
    accessibility.length,
    'accessible screens',
  );
} catch (e) {
  await page.screenshot({
    path: path.join(root, 'evidence/workspace-failure.png'),
    fullPage: true,
  });
  throw e;
} finally {
  await browser.close();
}
