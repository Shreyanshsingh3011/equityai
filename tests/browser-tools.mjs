import { createRequire } from 'node:module';
const webRequire = createRequire(new URL('../apps/web/package.json', import.meta.url));
const testRequire = createRequire(import.meta.url);
export const { chromium } = webRequire('@playwright/test');
export const axePath = testRequire.resolve('axe-core/axe.min.js');
export const browserPath =
  process.env.CHROME_PATH ||
  (process.platform === 'win32'
    ? 'C:/Program Files/Google/Chrome/Application/chrome.exe'
    : undefined);
