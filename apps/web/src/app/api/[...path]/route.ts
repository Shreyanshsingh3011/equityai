import { NextRequest } from 'next/server';
export const runtime = 'nodejs';
export const dynamic = 'force-dynamic';
const MAX_BODY = 2_100_000;
async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  const { path } = await params;
  const maximum = request.method === 'POST' && path.join('/') === 'v1/pdf-documents/upload' ? 4_194_304 : MAX_BODY;
  const base = process.env.API_INTERNAL_URL || 'http://127.0.0.1:8000';
  const target = new URL(`/api/${path.map(encodeURIComponent).join('/')}`, base);
  target.search = request.nextUrl.search;
  const headers = new Headers();
  for (const name of ['content-type', 'cookie', 'origin', 'x-alpha-signature']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  let body: Uint8Array<ArrayBuffer> | undefined;
  if (!['GET', 'HEAD'].includes(request.method)) {
    const reader = request.body?.getReader();
    if (reader) {
      let size = 0;
      const chunks: Uint8Array[] = [];
      while (true) {
        const r = await reader.read();
        if (r.done) break;
        size += r.value.byteLength;
        if (size > maximum) {
          await reader.cancel();
          return Response.json({ error: { message: 'Request exceeds 2 MB' } }, { status: 413 });
        }
        chunks.push(r.value);
      }
      body = new Uint8Array(size);
      let offset = 0;
      for (const c of chunks) {
        body.set(c, offset);
        offset += c.length;
      }
    }
  }
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers,
      body,
      cache: 'no-store',
      redirect: 'manual',
      signal: AbortSignal.timeout(60000),
    });
    const outgoing = new Headers();
    for (const name of [
      'content-type',
      'cache-control',
      'x-request-id',
      'server-timing',
      'content-disposition',
      'retry-after',
    ]) {
      const value = upstream.headers.get(name);
      if (value) outgoing.set(name, value);
    }
    for (const cookie of upstream.headers.getSetCookie()) outgoing.append('set-cookie', cookie);
    return new Response(upstream.body, { status: upstream.status, headers: outgoing });
  } catch {
    return Response.json(
      {
        error: {
          code: 'API_UNAVAILABLE',
          message: 'The research service is temporarily unavailable. Please try again.',
        },
      },
      { status: 503 },
    );
  }
}
export {
  proxy as GET,
  proxy as POST,
  proxy as DELETE,
  proxy as PUT,
  proxy as PATCH,
  proxy as HEAD,
};
