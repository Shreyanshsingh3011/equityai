import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import { createRequire } from 'node:module';
const require = createRequire(new URL('../apps/web/package.json', import.meta.url));
const ts = require('typescript');
const source = await fs.readFile(new URL('../apps/web/src/lib/api.ts', import.meta.url), 'utf8');
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ES2022 },
});
const { api } = await import(
  'data:text/javascript;base64,' + Buffer.from(outputText).toString('base64')
);
const original = globalThis.fetch,
  calls = [];
globalThis.fetch = (url, options) =>
  new Promise((resolve) => calls.push({ url, options, resolve }));
const finish = (n, value) => calls[n].resolve({ ok: true, json: async () => value });
try {
  const first = api('/workspace'),
    second = api('/workspace');
  assert.equal(calls.length, 1, 'simultaneous readers issue one request');
  finish(0, { owner: 'first' });
  assert.deepEqual(await first, await second);
  const fresh = api('/workspace');
  assert.equal(calls.length, 2, 'resolved private data is never cached');
  finish(1, { owner: 'fresh' });
  await fresh;
  const old = api('/journal');
  const signout = api('/auth/logout', {});
  finish(3, { ok: true });
  await signout;
  const next = api('/journal');
  assert.equal(calls.length, 5, 'account mutations invalidate concurrent-read sharing');
  finish(2, { owner: 'old' });
  finish(4, { owner: 'new' });
  assert.equal((await old).owner, 'old');
  assert.equal((await next).owner, 'new');
  console.log(
    'PASS client request coalescing: concurrent reads share work; resolved reads and session mutations do not reuse account data.',
  );
} finally {
  globalThis.fetch = original;
}
