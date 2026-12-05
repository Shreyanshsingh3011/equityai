// Coalesce only concurrent reads. No resolved account or market data is cached.
const pendingReads = new Map<string, Promise<unknown>>();
let requestGeneration = 0;
export function api<T>(path: string, body?: unknown, method?: string): Promise<T> {
  const verb = method || (body === undefined ? 'GET' : 'POST');
  if (verb !== 'GET') {
    requestGeneration++;
    pendingReads.clear();
  }
  const key = `${requestGeneration}:${path}`;
  const existing = verb === 'GET' ? pendingReads.get(key) : undefined;
  if (existing) return existing as Promise<T>;
  const request = fetch(`/api/v1${path}`, {
    method: verb,
    credentials: 'same-origin',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  })
    .then(async (response) => {
      const value = await response.json();
      if (!response.ok)
        throw new Error(value.error?.message || 'The request could not be completed.');
      return value as T;
    })
    .finally(() => {
      if (pendingReads.get(key) === request) pendingReads.delete(key);
      if (verb !== 'GET') {
        requestGeneration++;
        pendingReads.clear();
      }
    });
  if (verb === 'GET' && pendingReads.size < 64) pendingReads.set(key, request);
  return request;
}
export const money = (n: number | null | undefined, decimals = 2) =>
  n == null
    ? '—'
    : new Intl.NumberFormat('en-IN', {
        style: 'currency',
        currency: 'INR',
        maximumFractionDigits: decimals,
      }).format(n);
export const number = (n: number | null | undefined, d = 2) =>
  n === null || n === undefined
    ? '—'
    : new Intl.NumberFormat('en-IN', { maximumFractionDigits: d }).format(n);
export const percent = (n: number | null | undefined) =>
  n === null || n === undefined ? '—' : `${n >= 0 ? '+' : ''}${number(n)}%`;
export function downloadCSV(name: string, rows: unknown[][]) {
  const content = rows
    .map((row) =>
      row
        .map((v) => {
          let text = String(v ?? '');
          if (!(typeof v === 'number' && Number.isFinite(v)) && /^[=+@\-\t\r]/.test(text))
            text = "'" + text;
          return '"' + text.replaceAll('"', '""') + '"';
        })
        .join(','),
    )
    .join('\r\n');
  const url = URL.createObjectURL(new Blob([content], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
