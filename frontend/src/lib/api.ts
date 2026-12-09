// Every call to the FastAPI backend goes through here: it adds the session
// token and turns failures into one kind of error.

export class ApiError extends Error {
  status: number // 0: the API could not be reached
  detail: unknown

  constructor(status: number, detail: unknown) {
    super(typeof detail === 'string' ? detail : `HTTP ${status}`)
    this.status = status
    this.detail = detail
  }
}

export const UNREACHABLE =
  'No se puede conectar con la API. Comprueba que está en marcha y que permite esta web (FRONTEND_ORIGINS).'
export const TOO_SLOW = 'La API tarda demasiado en responder.'
export const NOT_THE_API =
  'La respuesta no es la de la API. Comprueba que VITE_API_URL apunta a ella.'

const TIMEOUT_MS = 30_000

type Options = {
  baseUrl: string
  getToken: () => Promise<string | undefined>
  onUnauthorized: () => void
  fetcher?: typeof fetch
  timeoutMs?: number
}

export type Api = <T>(path: string, init?: RequestInit) => Promise<T>

export function createApi({
  baseUrl,
  getToken,
  onUnauthorized,
  fetcher,
  timeoutMs = TIMEOUT_MS,
}: Options): Api {
  return async function api<T>(path: string, init: RequestInit = {}) {
    const headers = new Headers(init.headers)
    const token = await getToken()

    if (token) headers.set('Authorization', `Bearer ${token}`)

    // FormData sets its own Content-Type (with the boundary).
    if (typeof init.body === 'string') {
      headers.set('Content-Type', 'application/json')
    }

    let response: Response

    try {
      response = await (fetcher ?? fetch)(baseUrl + path, {
        ...init,
        headers,
        // Never wait for ever: a silent server must end in an error.
        signal: init.signal ?? AbortSignal.timeout(timeoutMs),
      })
    } catch (error) {
      const slow = (error as Error | null)?.name === 'TimeoutError'

      throw new ApiError(0, slow ? TOO_SLOW : UNREACHABLE)
    }

    if (response.status === 204) return undefined as T

    let body: { detail?: unknown } | null = null
    let valid = true

    try {
      body = await response.json()
    } catch {
      valid = false
    }

    if (!response.ok) {
      if (response.status === 401) onUnauthorized()
      throw new ApiError(response.status, body?.detail ?? null)
    }

    // A 200 that is not JSON is some other server (or the web itself).
    if (!valid) throw new ApiError(response.status, NOT_THE_API)

    return body as T
  }
}
