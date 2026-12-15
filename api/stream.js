export const config = {
  runtime: 'edge',
};

const SECRET = process.env.STREAM_SECRET || 'tiksave-hd-default-hmac-key-2026';

function base64UrlToBytes(b64url) {
  const b64 = b64url.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((b64url.length + 3) % 4);
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) {
    bytes[i] = bin.charCodeAt(i);
  }
  return bytes;
}

async function verifyHmac(payloadB64, sigHex) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    enc.encode(SECRET),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const sigBuf = await crypto.subtle.sign('HMAC', key, enc.encode(payloadB64));
  const computedHex = Array.from(new Uint8Array(sigBuf))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
  return computedHex === sigHex;
}

export default async function handler(req) {
  if (req.method === 'OPTIONS') {
    return new Response(null, {
      status: 204,
      headers: {
        'Access-Control-Allow-Origin': '*',
        'Access-Control-Allow-Methods': 'GET, OPTIONS',
        'Access-Control-Allow-Headers': 'Content-Type, Range',
      },
    });
  }

  const reqUrl = new URL(req.url);
  let token = reqUrl.searchParams.get('token') || '';
  if (!token) {
    const parts = reqUrl.pathname.split('/api/stream/');
    if (parts.length > 1) token = parts[1].replace(/\/+$/, '');
  }
  const inline = reqUrl.searchParams.get('inline') === '1';

  if (!token || !token.includes('.')) {
    return new Response(JSON.stringify({ ok: false, error: 'Token không hợp lệ' }), {
      status: 400,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  const [payloadB64, sigHex] = token.split('.', 2);
  const valid = await verifyHmac(payloadB64, sigHex);
  if (!valid) {
    return new Response(JSON.stringify({ ok: false, error: 'Chữ ký token không hợp lệ' }), {
      status: 403,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  let data;
  try {
    const decodedStr = new TextDecoder().decode(base64UrlToBytes(payloadB64));
    data = JSON.parse(decodedStr);
  } catch {
    return new Response(JSON.stringify({ ok: false, error: 'Dữ liệu token lỗi' }), {
      status: 400,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  if (data.exp && Date.now() / 1000 > data.exp) {
    return new Response(JSON.stringify({ ok: false, error: 'Link tải đã hết hạn, vui lòng phân tích lại.' }), {
      status: 410,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  const upstreamHeaders = new Headers(data.h || {});
  const rangeHdr = req.headers.get('range');
  if (rangeHdr) {
    upstreamHeaders.set('Range', rangeHdr);
  }

  const upstream = await fetch(data.u, {
    method: 'GET',
    headers: upstreamHeaders,
    redirect: 'follow',
  });

  if (!upstream.ok && upstream.status !== 206) {
    return new Response(
      JSON.stringify({ ok: false, error: `TikTok CDN trả về HTTP ${upstream.status}` }),
      { status: upstream.status, headers: { 'Content-Type': 'application/json; charset=utf-8' } }
    );
  }

  const outHeaders = new Headers();
  outHeaders.set('Content-Type', upstream.headers.get('Content-Type') || data.c || 'video/mp4');
  const clen = upstream.headers.get('Content-Length');
  const crange = upstream.headers.get('Content-Range');
  if (clen) outHeaders.set('Content-Length', clen);
  if (crange) outHeaders.set('Content-Range', crange);
  outHeaders.set('Accept-Ranges', upstream.headers.get('Accept-Ranges') || 'bytes');
  outHeaders.set('Access-Control-Allow-Origin', '*');

  if (!inline) {
    const fname = data.f || 'tiktok_hd.mp4';
    const asciiFallback = fname.replace(/[^\x20-\x7E]/g, '_');
    const encodedFname = encodeURIComponent(fname);
    outHeaders.set(
      'Content-Disposition',
      `attachment; filename="${asciiFallback}"; filename*=UTF-8''${encodedFname}`
    );
  } else {
    outHeaders.set('Cache-Control', 'public, max-age=3600');
  }

  return new Response(upstream.body, {
    status: upstream.status,
    headers: outHeaders,
  });
}
