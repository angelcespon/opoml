// Is there an OpoML API at VITE_API_URL? GET / is public and answers
// {"status": "ok", "service": "OpoML"}.

import { NOT_THE_API, UNREACHABLE } from './api'

/** A message for the user, or null if all is well. */
export async function checkApi(
  baseUrl: string,
  fetcher: typeof fetch = fetch,
): Promise<string | null> {
  let response: Response

  try {
    response = await fetcher(`${baseUrl}/`, {
      signal: AbortSignal.timeout(8_000),
    })
  } catch {
    return `${UNREACHABLE} (${baseUrl})`
  }

  const body = await response.json().catch(() => null)

  return response.ok && body?.service === 'OpoML'
    ? null
    : `${NOT_THE_API} (${baseUrl})`
}
