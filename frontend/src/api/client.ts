const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '')

export class ApiError extends Error {
  status: number
  detail: string

  constructor(status: number, detail: string) {
    super(`API ${status}: ${detail}`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown
  useAdminAuth?: boolean
}

/**
 * Typed API fetch wrapper.
 * - Never ships or reads any secret key from VITE_* or localStorage/sessionStorage.
 * - Uses `credentials: 'include'` so the browser sends the HttpOnly, AES-256-GCM encrypted
 *   session cookie automatically (invisible to JS/XSS).
 * - Sends `X-Requested-With: AgentNetwork` as a CSRF guard on state-changing requests.
 */
export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { body, useAdminAuth: _unused, headers = {}, ...rest } = options
  const reqHeaders: Record<string, string> = {
    'X-Requested-With': 'AgentNetwork',
    ...(headers as Record<string, string>),
  }
  if (body !== undefined) {
    reqHeaders['Content-Type'] = 'application/json'
  }

  const resp = await fetch(`${API_BASE_URL}${path}`, {
    ...rest,
    credentials: 'include',
    headers: reqHeaders,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })

  if (!resp.ok) {
    let detail = resp.statusText
    try {
      const errJson = await resp.json()
      if (typeof errJson?.detail === 'string') {
        detail = errJson.detail
      } else if (errJson?.detail) {
        detail = JSON.stringify(errJson.detail)
      }
    } catch {
      // ignore non-JSON body
    }
    throw new ApiError(resp.status, detail)
  }

  return (await resp.json()) as T
}
