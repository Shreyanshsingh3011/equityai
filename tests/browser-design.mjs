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
const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } }),
  page = await context.newPage();
const errors = [],
  results = [],
  accessibility = [];
page.on('pageerror', (error) => errors.push(error.message));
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
  await page.goto(base + '/research?symbol=TATASTEEL');
  await page.getByRole('heading', { name: 'Ask about TATASTEEL', exact: true }).waitFor();
  assert.equal(
    await page.getByLabel('Choose a company', { exact: true }).inputValue(),
    'TATASTEEL',
  );
  assert(!(await page.getByLabel('Company symbols', { exact: true }).isVisible()));
  const composer = await page.locator('.stock-chat-compose').boundingBox();
  assert(
    composer && composer.y + composer.height <= 1100,
    'chat composer is visible in the first desktop screen',
  );
  const observed = await (await page.request.get(base + '/api/v1/instruments/TATASTEEL')).json();
  await page.getByText('SAMPLE DATA', { exact: true }).waitFor();
  assert(
    (await page.locator('.studio-price').textContent()).includes(
      observed.price.toLocaleString('en-IN', {
        maximumFractionDigits: 2,
        minimumFractionDigits: 2,
      }),
    ),
  );
  assert(
    (await page.locator('.studio-score').textContent()).includes(
      String(Math.round(observed.score)),
    ),
  );
  assert(await page.getByText('SAMPLE DATA', { exact: true }).isVisible());
  await page.evaluate(() => document.fonts.ready);
  await audit('research-desktop-light');
  await page.screenshot({
    path: path.join(root, 'evidence/design-research-desktop.png'),
    fullPage: true,
  });
  results.push('research opens directly in stock chat with selected deep-linked company');
  await page.setViewportSize({ width: 1280, height: 720 });
  const compactComposer = await page.locator('.stock-chat-compose').boundingBox();
  assert(
    compactComposer && compactComposer.y + compactComposer.height <= 720,
    'composer stays visible in a compact desktop window',
  );
  await page.screenshot({
    path: path.join(root, 'evidence/design-research-compact.png'),
    fullPage: false,
  });
  results.push('compact desktop keeps the question box visible without page scrolling');
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.getByRole('button', { name: 'Why a buy case?', exact: true }).click();
  await page.getByRole('article', { name: 'Research answer' }).waitFor();
  await page.getByRole('button', { name: 'Compare companies', exact: true }).click();
  await page.getByLabel('Company symbols', { exact: true }).fill('TCS, INFY');
  await page.getByRole('button', { name: 'Generate research', exact: true }).click();
  await page.locator('.source-citation').first().waitFor();
  assert.equal(await page.locator('.source-citation').count(), 2);
  await page.getByRole('button', { name: 'Stock chat', exact: true }).click();
  assert.equal(await page.getByRole('article', { name: 'Research answer' }).count(), 1);
  await page.getByLabel('Choose a company', { exact: true }).selectOption('INFY');
  await page.getByRole('heading', { name: 'Ask about INFY', exact: true }).waitFor();
  assert(new URL(page.url()).searchParams.get('symbol') === 'INFY');
  results.push(
    'simple chat/report switch preserves conversation and company picker updates context',
  );
  await page.setViewportSize({ width: 390, height: 844 });
  assert(await page.getByRole('navigation', { name: 'Quick navigation', exact: true }).isVisible());
  assert.equal(
    await page
      .getByRole('navigation', { name: 'Quick navigation', exact: true })
      .getByRole('link')
      .count(),
    4,
  );
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  await page.evaluate(() => document.fonts.ready);
  await audit('research-mobile-light');
  await page.screenshot({
    path: path.join(root, 'evidence/design-research-mobile.png'),
    fullPage: true,
  });
  results.push('mobile company research fits viewport with four primary navigation shortcuts');
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.getByRole('button', { name: 'Use dark mode', exact: true }).click();
  await audit('research-desktop-dark');
  await page.screenshot({
    path: path.join(root, 'evidence/design-research-dark.png'),
    fullPage: true,
  });
  results.push('dark research theme preserves readable inputs, prompts and disclosures');
  assert.deepEqual(errors, []);
  await fs.writeFile(
    path.join(root, 'evidence/browser-design.json'),
    JSON.stringify({ results, runtime_errors: errors, accessibility }, null, 2),
  );
  console.log('PASS research design:', results.length, 'journeys, three accessible screens');
} catch (error) {
  console.log(await page.locator('[role="alert"]').allTextContents());
  await page.screenshot({ path: path.join(root, 'evidence/design-failure.png'), fullPage: true });
  throw error;
} finally {
  await browser.close();
}
