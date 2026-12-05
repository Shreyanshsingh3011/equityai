import { chromium, axePath, browserPath } from './browser-tools.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const executable =
  process.env.CHROME_PATH ||
  (process.platform === 'win32'
    ? 'C:/Program Files/Google/Chrome/Application/chrome.exe'
    : undefined);
const browser = await chromium.launch({ headless: true, executablePath: executable });
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } }),
  page = await context.newPage();
const results = [];
try {
  for (const route of [
    '/',
    '/screener',
    '/stocks/TCS',
    '/metrics',
    '/portfolio',
    '/research',
    '/backtest',
    '/account',
  ]) {
    await page.goto((process.env.BASE_URL || 'http://127.0.0.1:3000') + route);
    await page.getByRole('heading', {level:1}).first().waitFor();
    await page.waitForFunction(() => !document.querySelector('.loading'));
    await page.evaluate(() => document.fonts.ready);
    await page.addScriptTag({ path: axePath });
    const result = await page.evaluate(() =>
      window.axe.run(document, {
        runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa'] },
      }),
    );
    const violations = result.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      description: v.description,
      nodes: v.nodes.map((n) => ({ target: n.target, summary: n.failureSummary })),
    }));
    results.push({
      route,
      violations,
      passes: result.passes.length,
      incomplete: result.incomplete.length,
    });
    console.log(route, violations.map((v) => v.id + ':' + v.nodes.length).join(', ') || 'PASS');
  }
  await fs.writeFile(
    path.join(root, 'evidence/accessibility.json'),
    JSON.stringify(
      {
        engine: 'axe-core',
        scope: 'Automated WCAG A/AA checks; not a full manual accessibility audit',
        results,
      },
      null,
      2,
    ),
  );
  if (results.some(result => result.violations.length)) process.exitCode = 1;
} finally {
  await browser.close();
}
