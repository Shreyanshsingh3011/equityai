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
const context = await browser.newContext({ viewport: { width: 1440, height: 1050 } }),
  page = await context.newPage();
const errors = [],
  results = [],
  audits = [];
page.on('pageerror', (error) => errors.push(error.message));
try {
  const auth = await context.request.post(base + '/api/v1/auth/demo', { data: {} });
  assert(auth.ok(), 'could not start a demo session for the chat test');
  await page.goto(base + '/stocks/TCS');
  await page.getByRole('button', { name: 'Analysis chat', exact: true }).click();
  await page.getByRole('heading', { name: 'Ask about TCS', exact: true }).waitFor();
  const buy = page.getByRole('button', { name: 'Why a buy case?', exact: true });
  await buy.waitFor();
  await page.waitForFunction(() => !document.querySelector('.stock-chat-prompts button').disabled);
  await buy.click();
  const answer = page.getByRole('article', { name: 'Research answer' });
  await answer.first().waitFor();
  await answer
    .first()
    .getByText(/Evidence against the buy case/)
    .waitFor();
  assert(
    await answer
      .first()
      .getByText(/Illustrative analysis using synthetic data/)
      .isVisible(),
  );
  assert(
    await answer
      .first()
      .getByText(/subject to market risk/)
      .isVisible(),
  );
  results.push('buy case with opposing evidence, synthetic labels and market-risk notice');
  await page.getByRole('button', { name: 'Brief', exact: true }).click();
  await page.getByRole('button', { name: 'Analysis chat', exact: true }).click();
  assert.equal(await answer.count(), 1, 'conversation survives stock tab changes');
  await page.getByText('Applied parameters · inspect or change', { exact: true }).click();
  await page.getByLabel('Threshold 1', { exact: true }).fill('1000000');
  await page.getByRole('button', { name: 'Apply parameters', exact: true }).click();
  await answer.nth(1).waitFor();
  await answer.nth(1).getByText('Applied parameters and results', { exact: true }).click();
  assert((await answer.nth(1).getByText('fail', { exact: true }).count()) >= 1);
  assert((await answer.first().textContent()).includes('Illustrative analysis'));
  results.push('editable parameter recalculation with separate score and saved earlier answer');
  await page.getByRole('button', { name: 'Why a sell case?', exact: true }).click();
  await answer
    .nth(2)
    .getByText(/Counter-evidence against selling/)
    .waitFor();
  await page.getByLabel('Ask about this stock', { exact: true }).fill('What is ROE?');
  await page.getByRole('button', { name: 'Ask with evidence', exact: true }).click();
  await answer
    .nth(3)
    .getByText(/\[TCS\/01-01\]/)
    .waitFor();
  await answer
    .nth(3)
    .getByText(/Data, formulas and source references/)
    .click();
  await answer
    .nth(3)
    .getByText(/TCS\/01-01 ·/)
    .click();
  await answer
    .nth(3)
    .getByText(/synthetic.*reported_financials/)
    .first()
    .waitFor();
  results.push(
    'sell counter-evidence and metric answer with inspectable formula and source references',
  );
  await page
    .getByLabel('Ask about this stock', { exact: true })
    .fill('Guarantee the price tomorrow');
  await page.getByRole('button', { name: 'Ask with evidence', exact: true }).click();
  await answer
    .nth(4)
    .getByText(/cannot verify news/)
    .waitFor();
  assert.equal(await answer.count(), 5);
  assert.equal(await page.locator('.stock-chat-answer .stock-chat-risk').count(), 5);
  results.push('unsupported forecasting request keeps risk disclosure');
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    answer
      .last()
      .getByRole('link', { name: 'Download this answer’s evidence', exact: true })
      .click(),
  ]);
  const exported = JSON.parse(await fs.readFile(await download.path(), 'utf-8'));
  assert.equal(exported.symbol, 'TCS');
  assert.equal(exported.parameters.criteria[0].threshold, 1000000);
  assert(exported.disclaimer.includes('subject to market risk'));
  assert(exported.evidence.length > 0 && exported.evidence_hash);
  results.push('downloaded evidence retains observations, applied rules and risk disclosure');
  await page.getByRole('button', { name: 'New conversation', exact: true }).click();
  assert.equal(await answer.count(), 0);
  await page.getByText('Saved conversations for TCS', { exact: true }).click();
  await page
    .getByRole('button', { name: 'Reopen conversation: Guarantee the price tomorrow', exact: true })
    .click();
  await answer.nth(4).waitFor();
  await page.getByText(/Saved evidence verified/).waitFor();
  assert.equal(await page.getByLabel('Threshold 1', { exact: true }).inputValue(), '1000000');
  await page.reload();
  await page.getByRole('button', { name: 'Analysis chat', exact: true }).click();
  await page.getByText('Saved conversations for TCS', { exact: true }).click();
  await page
    .getByRole('button', { name: 'Reopen conversation: Guarantee the price tomorrow', exact: true })
    .click();
  await answer.nth(4).waitFor();
  await page.getByText('Applied parameters · inspect or change', { exact: true }).click();
  assert.equal(await page.getByLabel('Threshold 1', { exact: true }).inputValue(), '1000000');
  await page.getByRole('button', { name: 'What are the risks?', exact: true }).click();
  await answer.nth(5).waitFor();
  assert.equal(await page.locator('.stock-chat-answer .stock-chat-risk').count(), 6);
  results.push(
    'saved conversation reopens after reload, restores parameters and accepts follow-up',
  );
  await page.addScriptTag({ path: axePath });
  for (const mobile of [false, true]) {
    if (mobile) await page.setViewportSize({ width: 390, height: 844 });
    const scan = await page.evaluate(() =>
      window.axe.run(document, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
      }),
    );
    audits.push({
      screen: mobile ? 'chat-mobile' : 'chat-desktop',
      violations: scan.violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })),
    });
    assert(audits.at(-1).violations.length === 0, JSON.stringify(audits.at(-1)));
    assert(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      'page overflow',
    );
    await page.locator('.stock-chat-settings').evaluate((el) => {
      el.open = false;
    });
    await page.locator('.stock-chat-compose').scrollIntoViewIfNeeded();
    await page.screenshot({
      path: path.join(
        root,
        'evidence',
        mobile ? 'stock-chat-mobile.png' : 'stock-chat-desktop.png',
      ),
      fullPage: false,
    });
  }
  assert.deepEqual(errors, []);
  await fs.writeFile(
    path.join(root, 'evidence/browser-chat.json'),
    JSON.stringify({ results, runtime_errors: errors, accessibility: audits }, null, 2),
  );
  console.log(
    'PASS stock evidence chat:',
    results.length,
    'journeys, two screens without accessibility violations',
  );
} catch (error) {
  console.log(
    'Chat status:',
    await page.locator('[role="alert"], [role="status"]').allTextContents(),
  );
  await page.screenshot({ path: path.join(root, 'evidence/chat-failure.png'), fullPage: true });
  throw error;
} finally {
  await browser.close();
}
