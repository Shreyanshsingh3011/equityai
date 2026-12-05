import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..'),
  base = process.env.BASE_URL || 'http://127.0.0.1:3083';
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
  console.log('PASS evidence changes:', s);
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
  const v = await page.evaluate(() =>
    window.axe.run(document, {
      runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
    }),
  );
  const violations = v.violations.map((v) => ({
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
async function shot(name) {
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
    scrollTo(0, 0);
  });
  await page.screenshot({ path: path.join(root, 'evidence', name), fullPage: true });
}
async function source(symbol) {
  return post('/documents', {
    symbol,
    title: 'Synthetic change source · ' + symbol,
    kind: 'other',
    source_url: 'https://example.com/change-fixture',
    published_on: '2026-10-15',
    excerpts: [
      {
        page: 1,
        text:
          symbol +
          '-specific synthetic excerpt: migration takes effort; competition may reduce the advantage. Revenue was 100 INR millions.',
      },
    ],
  });
}
function note(doc, changes = {}) {
  return {
    request_id: crypto.randomUUID(),
    symbol: doc.symbol,
    question_key: 'pricing',
    stance: 'support',
    interpretation:
      doc.symbol +
      '-specific personal inference: investigate switching effort and competitive pricing.',
    as_of: '2026-11-01',
    confirmed: true,
    document_id: doc.id,
    document_kind: 'research_document',
    page: 1,
    excerpt: doc.excerpts[0].text,
    ...changes,
  };
}
async function report(b) {
  const v = await get('/research-boards/' + b.id);
  return post('/research-boards/' + b.id + '/changes', { expected_version: v.version });
}
try {
  await page.goto(base + '/research-grids');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  assert.equal(
    (
      await context.request.post(
        base + '/api/v1/research-boards/' + crypto.randomUUID() + '/changes',
        { data: { expected_version: '0'.repeat(64) } },
      )
    ).status(),
    401,
  );
  await page.getByRole('button', { name: 'Try a private workspace', exact: true }).click();
  await page.getByRole('button', { name: 'New research grid', exact: true }).waitFor();
  const b = await post('/research-boards', {
    request_id: crypto.randomUUID(),
    title: 'Workflow evidence change review',
    template: 'company_grid',
    symbols: ['TCS', 'INFY'],
    questions: [
      {
        key: 'pricing',
        label: 'Pricing evidence',
        prompt: 'Which evidence supports or challenges pricing power?',
      },
      { key: 'risks', label: 'Counter-case', prompt: 'What could weaken the research case?' },
    ],
  });
  await page.goto(base + '/research-grids?board=' + b.id + '&review=changes');
  await page
    .getByRole('heading', { name: 'A detailed baseline is not available yet.', exact: true })
    .waitFor();
  await scan('changes-no-conclusion');
  assert.equal((await report(b)).status, 'no_conclusion');
  pass('private change review opens directly and requires a real future conclusion baseline');
  const tcs = await source('TCS'),
    infy = await source('INFY'),
    a = await post('/research-boards/' + b.id + '/notes', note(tcs)),
    withdraw = await post('/research-boards/' + b.id + '/notes', note(infy));
  const candidate = await post('/financial-evidence/observations', {
    symbol: 'INFY',
    metric: 'revenue',
    value: '100',
    scale: 'millions',
    currency: 'INR',
    scope: 'consolidated',
    frequency: 'quarterly',
    period_start: '2026-07-01',
    period_end: '2026-09-30',
    document_id: infy.id,
    document_kind: 'research_document',
    page: 1,
    excerpt: infy.excerpts[0].text,
  });
  const observation = await post('/financial-evidence/observations/' + candidate.id + '/review', {
    expected_hash: candidate.content_hash,
    decision: 'reviewed',
    confirmed: true,
    note: 'Synthetic workflow check only; not independent financial validation.',
  });
  await post(
    '/research-boards/' + b.id + '/notes',
    note(infy, {
      observation_id: observation.id,
      stance: 'context',
      interpretation: 'A reviewed synthetic amount supplies context without proving an advantage.',
    }),
  );
  let v = await get('/research-boards/' + b.id);
  await post('/research-boards/' + b.id + '/review', {
    expected_version: v.version,
    conclusion:
      'Personal synthetic conclusion: examine the supporting case, gaps and opposing evidence.',
    confirmed: true,
  });
  await page.getByRole('button', { name: 'Refresh board', exact: true }).click();
  await page
    .getByRole('heading', { name: 'Your active evidence is unchanged.', exact: true })
    .waitFor();
  const baseline = (await get('/research-boards/' + b.id)).reviews.at(-1).evidence_baseline;
  assert(
    !JSON.stringify(baseline).includes(tcs.id) &&
      !JSON.stringify(baseline).includes(tcs.excerpts[0].text),
  );
  await scan('changes-unchanged');
  pass(
    'new conclusions capture compact fingerprints without source text and unchanged evidence stays unchanged',
  );
  const second = await post(
    '/research-boards/' + b.id + '/notes',
    note(tcs, {
      supersedes_id: a.id,
      interpretation: 'A revised TCS inference that requires closer examination.',
    }),
  );
  await post(
    '/research-boards/' + b.id + '/notes',
    note(tcs, {
      supersedes_id: second.id,
      stance: 'challenge',
      interpretation:
        'The latest TCS correction questions whether switching effort offsets competition.',
    }),
  );
  await post(
    '/research-boards/' + b.id + '/notes',
    note(tcs, {
      question_key: 'risks',
      stance: 'challenge',
      interpretation: 'A newly recorded counter-case adds a separate research question.',
    }),
  );
  await post('/research-boards/notes/' + withdraw.id + '/withdraw', {
    expected_hash: withdraw.content_hash,
    reason: 'Withdraw this interpretation pending additional source context.',
  });
  await post('/financial-evidence/observations/' + observation.id + '/review', {
    expected_hash: observation.content_hash,
    decision: 'withdrawn',
    confirmed: true,
    note: 'This synthetic observation is no longer eligible for the research comparison.',
  });
  await page.getByRole('button', { name: 'Refresh board', exact: true }).click();
  await page.locator('.change-cell').first().waitFor();
  let value = await report(b);
  assert.equal(value.counts.corrected, 1);
  assert.equal(value.counts.added, 1);
  assert.equal(value.counts.withdrawn, 1);
  assert.equal(value.counts.eligibility_lost, 1);
  assert.equal(value.changed_cells, 3);
  await page.locator('.change-event').first().locator('summary').click();
  await page
    .locator('.change-retained')
    .getByText(tcs.excerpts[0].text, { exact: true })
    .first()
    .waitFor();
  await scan('changes-retained-sources');
  await shot('evidence-changes-desktop.png');
  pass(
    'correction chains, new evidence, withdrawn notes and lost reviewed-observation eligibility remain distinct and source-linked',
  );
  await page.getByLabel('Change review company', { exact: true }).selectOption('INFY');
  assert.equal(await page.locator('.change-cell').count(), 1);
  const records = (await get('/account/export')).records,
    download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Full board receipt', exact: true }).click();
  const receipt = JSON.parse(await fs.readFile(await (await download).path(), 'utf8'));
  assert.equal(receipt.cells.length, 3);
  assert(/^[a-f0-9]{64}$/.test(receipt.content_hash));
  assert.deepEqual((await get('/account/export')).records, records);
  await scan('changes-company-filter');
  pass(
    'company filtering narrows the view while the explicitly labelled full-board receipt preserves the private comparison',
  );
  await post(
    '/research-boards/' + b.id + '/notes',
    note(tcs, {
      question_key: 'risks',
      stance: 'context',
      interpretation: 'Another retained note arrives after this comparison was opened.',
    }),
  );
  const conflict = page.waitForResponse(
    (r) => r.url().endsWith('/changes') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Reload comparison', exact: true }).click();
  assert.equal((await conflict).status(), 409);
  await page.getByRole('alert').filter({ hasText: 'Evidence changed.' }).waitFor();
  await scan('changes-version-conflict');
  await page.getByRole('button', { name: 'Refresh board', exact: true }).click();
  await page.locator('.change-cell').first().waitFor();
  assert.equal((await report(b)).counts.added, 2);
  pass('stale comparisons fail closed and refreshing the board loads the current evidence version');
  await page.goto(base + '/briefing');
  const link = page.locator('.pilot-task').filter({ hasText: b.title });
  await link.waitFor();
  assert((await link.getAttribute('href')).includes('review=changes'));
  await link.click();
  await page
    .getByRole('heading', { name: 'Evidence changes since your conclusion', exact: true })
    .waitFor();
  await page.locator('.change-cell').first().waitFor();
  await scan('changes-briefing-deep-link');
  pass('personal briefing links open the owned board directly in evidence-change review');
  await page.setViewportSize({ width: 390, height: 844 });
  await scan('changes-mobile');
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await shot('evidence-changes-mobile.png');
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await scan('changes-mobile-dark');
  await page.getByRole('button', { name: 'Use light mode', exact: true }).click();
  pass(
    'change summaries, filters and retained source details fit mobile and pass sampled accessibility in both themes',
  );
  assert.equal((await context.request.delete(base + '/api/v1/documents/' + tcs.id)).status(), 200);
  await page.getByRole('button', { name: 'Refresh board', exact: true }).click();
  await page.locator('.change-cell').first().waitFor();
  value = await report(b);
  assert.equal(value.counts.removed, 1);
  assert(!JSON.stringify(value).includes(tcs.excerpts[0].text));
  await page.getByRole('button', { name: 'Back to evidence', exact: true }).click();
  await page
    .getByLabel('Personal conclusion', { exact: true })
    .fill(
      'Updated personal conclusion: source removal and ineligible evidence leave material research gaps.',
    );
  await page.getByLabel(/I reviewed the evidence and gaps/).check();
  const saved = page.waitForResponse(
    (r) => r.url().endsWith('/review') && r.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Record conclusion', exact: true }).click();
  assert.equal((await saved).status(), 200);
  await page.getByRole('button', { name: 'Review evidence changes', exact: true }).click();
  await page
    .getByRole('heading', { name: 'Your active evidence is unchanged.', exact: true })
    .waitFor();
  assert.equal((await report(b)).status, 'unchanged');
  await scan('changes-new-conclusion-reset');
  await post('/auth/logout', {});
  await page.goto(base + '/research-grids');
  await page
    .getByRole('heading', { name: 'Your evidence workspace stays private.', exact: true })
    .waitFor();
  assert.equal(await page.getByText(b.title, { exact: true }).count(), 0);
  assert.deepEqual(runtime_errors, []);
  pass(
    'source deletion removes quoted text, an explicit new conclusion resets the baseline and logout clears access',
  );
  await fs.writeFile(
    path.join(root, 'evidence/browser-evidence-changes.json'),
    JSON.stringify({ results, runtime_errors, accessibility }, null, 2),
  );
} catch (e) {
  await shot('evidence-changes-failure.png');
  await fs.writeFile(
    path.join(root, 'evidence/browser-evidence-changes.json'),
    JSON.stringify({ error: e.message, results, runtime_errors, accessibility }, null, 2),
  );
  throw e;
} finally {
  await browser.close();
}
