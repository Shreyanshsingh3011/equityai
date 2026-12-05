import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3081';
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
  console.log('PASS research memo:', s);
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
async function shot(name, p = page) {
  await p.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    scrollTo(0, 0);
  });
  await p.screenshot({ path: path.join(root, 'evidence', name), fullPage: true });
}
async function build() {
  const w = page.waitForResponse(
    (r) => r.url().endsWith('/memo') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Build private memo', exact: true }).click();
  const r = await w;
  assert(r.ok(), await r.text());
  await page.getByRole('article', { name: 'Private research memo preview', exact: true }).waitFor();
  return r.json();
}
const quote =
  'Synthetic memo workflow: customer switching takes effort, but competitors can lower prices.';
async function source(symbol) {
  return post('/documents', {
    symbol,
    title: 'Synthetic memo source · ' + symbol,
    kind: 'other',
    source_url: 'https://example.com/memo-workflow',
    published_on: '2026-10-15',
    excerpts: [{ page: 1, text: quote }],
  });
}
try {
  await page.goto(base + '/research-grids');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  assert.equal(
    (
      await context.request.post(
        base + '/api/v1/research-boards/' + crypto.randomUUID() + '/memo',
        { data: { expected_version: '0'.repeat(64) } },
      )
    ).status(),
    401,
  );
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page.getByRole('button', { name: 'New research grid', exact: true }).waitFor();
  const tcs = await source('TCS'),
    infy = await source('INFY'),
    b = await post('/research-boards', {
      request_id: crypto.randomUUID(),
      title: 'Workflow research memo',
      template: 'company_grid',
      symbols: ['TCS', 'INFY'],
      questions: [
        {
          key: 'pricing',
          label: 'Pricing evidence',
          prompt: 'What supports or challenges durable pricing power?',
        },
        {
          key: 'gaps',
          label: 'Open research questions',
          prompt: 'Which evidence is still missing from this case?',
        },
      ],
    });
  function note(doc, stance, text) {
    return {
      request_id: crypto.randomUUID(),
      symbol: doc.symbol,
      question_key: 'pricing',
      stance,
      interpretation: text,
      as_of: '2026-11-01',
      confirmed: true,
      document_id: doc.id,
      document_kind: 'research_document',
      page: 1,
      excerpt: quote,
    };
  }
  await post(
    '/research-boards/' + b.id + '/notes',
    note(
      tcs,
      'support',
      'TCS-only private inference: this quote suggests switching effort, not a guaranteed moat.',
    ),
  );
  await post(
    '/research-boards/' + b.id + '/notes',
    note(tcs, 'context', 'Literal markup stays text: <img src=x onerror="window.memoInjected=1">.'),
  );
  await post(
    '/research-boards/' + b.id + '/notes',
    note(
      infy,
      'challenge',
      'INFY-only counter-evidence: competitive pricing could offset migration effort.',
    ),
  );
  let v = await get('/research-boards/' + b.id);
  await post('/research-boards/' + b.id + '/review', {
    expected_version: v.version,
    conclusion: 'Personal board-wide conclusion for TCS and INFY: more source work is needed.',
    confirmed: true,
  });
  await page.goto(base + '/research-grids?board=' + b.id);
  await page.getByRole('heading', { name: b.title, exact: true }).waitFor();
  await page.getByRole('button', { name: 'Research memo', exact: true }).click();
  await page.getByRole('heading', { name: 'Make your research readable.', exact: true }).waitFor();
  await scan('memo-builder-empty');
  pass('private memo builder opens from an owned research board and does not invent a report');
  const records = (await get('/account/export')).records;
  const receipt = await build(),
    paper = page.getByRole('article', { name: 'Private research memo preview', exact: true });
  assert.equal(receipt.memo.citations.length, 2);
  assert.equal(receipt.memo.coverage.missing, 2);
  assert.equal(await page.locator('.board-evidence-content').isVisible(), false);
  assert((await paper.textContent()).includes('TCS-only private inference'));
  assert.equal(await paper.locator('img,script').count(), 0);
  await scan('memo-preview-desktop');
  await shot('memo-desktop.png');
  assert.deepEqual((await get('/account/export')).records, records);
  pass(
    'report preserves personal interpretations, opposing evidence, source numbers, research gaps and board-wide conclusion without saving records',
  );
  const downloads = {};
  for (const [button, key] of [
    ['Printable HTML', 'html'],
    ['Markdown', 'markdown'],
    ['Memo JSON', 'json'],
  ]) {
    const w = page.waitForEvent('download');
    await page.getByRole('button', { name: button, exact: true }).click();
    downloads[key] = await fs.readFile(await (await w).path(), 'utf8');
  }
  assert.equal(JSON.parse(downloads.json).content_hash, receipt.memo.content_hash);
  assert.equal(JSON.parse(downloads.json).citations[0].excerpt, quote);
  assert(
    downloads.markdown.includes(
      '> Synthetic memo workflow: customer switching takes effort, but competitors can lower prices',
    ),
  );
  assert(downloads.html.includes('&lt;img'));
  const offline = await context.newPage(),
    requests = [];
  offline.on('request', (r) => requests.push(r.url()));
  await offline.setContent(downloads.html);
  assert.equal(await offline.locator('script,img,iframe').count(), 0);
  assert.equal(await offline.evaluate(() => window.memoInjected), undefined);
  assert.deepEqual(requests, []);
  await offline.emulateMedia({ media: 'print' });
  await shot('memo-printable-report.png', offline);
  await offline.close();
  pass(
    'standalone printable HTML, Markdown and JSON retain the source trail and render literal markup without scripts or external assets',
  );
  let release, started;
  const barrier = new Promise((r) => {
      release = r;
    }),
    ready = new Promise((r) => {
      started = r;
    });
  let held = false;
  await page.route('**/api/v1/research-boards/*/memo', async (route) => {
    if (!held && route.request().postDataJSON().symbols === null) {
      held = true;
      const response = await route.fetch();
      started();
      await barrier;
      await route.fulfill({ response });
    } else await route.continue();
  });
  await page.getByRole('button', { name: 'Build private memo', exact: true }).click();
  await ready;
  await page.getByLabel('Memo company scope', { exact: true }).selectOption('INFY');
  assert.equal(
    await page.getByRole('article', { name: 'Private research memo preview', exact: true }).count(),
    0,
  );
  await build();
  release();
  await page.unrouteAll({ behavior: 'wait' });
  assert(!(await paper.textContent()).includes('TCS-only private inference'));
  assert((await paper.textContent()).includes('Applies to TCS · INFY'));
  await scan('memo-single-company');
  pass(
    'single-company scope clears the old preview, keeps conclusion scope explicit and discards late real API responses',
  );
  await post('/research-boards/' + b.id + '/notes', {
    ...note(
      infy,
      'context',
      'A later private note changes the evidence snapshot and must require a refreshed board.',
    ),
    question_key: 'gaps',
  });
  const stale = page.waitForResponse(
    (r) => r.url().endsWith('/memo') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Build private memo', exact: true }).click();
  assert.equal((await stale).status(), 409);
  await page.getByRole('alert').filter({ hasText: 'Evidence changed.' }).waitFor();
  assert.equal(await paper.count(), 0);
  await scan('memo-stale-version');
  await page.getByRole('button', { name: 'Back to evidence', exact: true }).click();
  await page.getByRole('button', { name: 'Refresh evidence board', exact: true }).click();
  await page.getByRole('button', { name: 'Research memo', exact: true }).click();
  await build();
  await paper.getByText('Evidence changed since this conclusion.', { exact: true }).waitFor();
  pass(
    'a changed board rejects stale builds and a fresh memo retains the original conclusion with a review warning',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await scan('memo-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await shot('memo-mobile.png');
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await scan('memo-mobile-dark');
  await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  pass(
    'memo preview, source appendix and export controls fit mobile and pass sampled accessibility in both themes',
  );
  assert.equal((await context.request.delete(base + '/api/v1/documents/' + tcs.id)).status(), 200);
  await page.getByRole('button', { name: 'Back to evidence', exact: true }).click();
  await page.getByRole('button', { name: 'Refresh evidence board', exact: true }).click();
  await page.getByRole('button', { name: 'Research memo', exact: true }).click();
  const after = await build();
  assert(!JSON.stringify(after).includes('TCS-only private inference'));
  assert.equal(after.memo.citations.length, 1);
  await post('/auth/logout', {});
  await page.goto(base + '/research-grids');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  assert.equal(await page.getByText(b.title, { exact: true }).count(), 0);
  assert.deepEqual(runtime_errors, []);
  pass(
    'source removal clears dependent excerpts from new memos and logout removes access to the private preview',
  );
  await fs.writeFile(
    path.join(root, 'evidence/browser-memo.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (e) {
  await shot('memo-failure.png');
  await fs.writeFile(
    path.join(root, 'evidence/browser-memo.json'),
    JSON.stringify({ error: e.message, results, runtime_errors, accessibility }, null, 2),
  );
  throw e;
} finally {
  await browser.close();
}
