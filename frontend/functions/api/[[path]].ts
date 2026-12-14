/**
 * Cloudflare Pages Function: Same-origin reverse proxy for /api/* -> Render backend.
 *
 * Preserves HttpOnly + Secure + SameSite=Lax admin session cookies and X-Requested-With
 * CSRF headers without downgrading cookie security to SameSite=None.
 *
 * Required Cloudflare Pages environment variable:
 *   BACKEND_ORIGIN = https://<your-render-service>.onrender.com
 */

interface Env {
  BACKEND_ORIGIN?: string
}

export const onRequest = async (context: {
  request: Request
  env: Env
  params: { path?: string | string[] }
}): Promise<Response> => {
  const backendOrigin = (context.env.BACKEND_ORIGIN || '').trim().replace(/\/$/, '')
  if (!backendOrigin) {
    return new Response(
      JSON.stringify({ detail: 'BACKEND_ORIGIN is not configured on Cloudflare Pages.' }),
      { status: 500, headers: { 'Content-Type': 'application/json' } },
    )
  }

  const incomingUrl = new URL(context.request.url)
  const rawPath = context.params.path
  const subpath = Array.isArray(rawPath) ? rawPath.join('/') : rawPath || ''
  const targetUrl = `${backendOrigin}/${subpath}${incomingUrl.search}`

  // Forward request headers safely (strip hop-by-hop / Host headers)
  const headers = new Headers(context.request.headers)
  headers.delete('host')
  headers.delete('cf-connecting-ip')
  headers.delete('cf-ipcountry')
  headers.delete('cf-ray')
  headers.delete('cf-visitor')

  const clientIp = context.request.headers.get('cf-connecting-ip')
  if (clientIp) {
    headers.set('x-forwarded-for', clientIp)
  }
  headers.set('x-forwarded-proto', 'https')

  const method = context.request.method.toUpperCase()
  const hasBody = method !== 'GET' && method !== 'HEAD'

  let upstream: Response
  try {
    upstream = await fetch(targetUrl, {
      method,
      headers,
      body: hasBody ? context.request.body : undefined,
      redirect: 'manual',
    })
  } catch {
    return new Response(
      JSON.stringify({
        detail:
          'Backend is waking up or temporarily unreachable (Render Free cold start takes ~30-60s). Please retry.',
      }),
      { status: 502, headers: { 'Content-Type': 'application/json' } },
    )
  }

  // Clone headers so Set-Cookie (HttpOnly; Secure; SameSite=Lax; Path=/) passes through intact
  const respHeaders = new Headers(upstream.headers)
  respHeaders.delete('content-encoding')
  respHeaders.delete('content-length')
  respHeaders.delete('transfer-encoding')

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers: respHeaders,
  })
}
