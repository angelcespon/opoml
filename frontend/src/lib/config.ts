// Settings of the frontend (frontend/.env.local). All of them are public.

export type Config = {
  supabaseUrl: string
  supabaseKey: string
  apiUrl: string
}

const NAMES = {
  supabaseUrl: 'VITE_SUPABASE_URL',
  supabaseKey: 'VITE_SUPABASE_ANON_KEY',
  apiUrl: 'VITE_API_URL',
} as const

/** A key that bypasses every protection must never reach a browser. */
export function isSecretKey(key: string): boolean {
  if (key.startsWith('sb_secret_')) return true

  const payload = key.split('.')[1]
  if (!payload) return false

  try {
    const claims = JSON.parse(atob(payload.replace(/-/g, '+').replace(/_/g, '/')))
    return claims.role === 'service_role'
  } catch {
    return false
  }
}

/** Only http(s) addresses: "localhost:8000" would read as a scheme. */
function originOf(address: string): string | null {
  try {
    const url = new URL(address)

    return url.protocol === 'http:' || url.protocol === 'https:'
      ? url.origin
      : null
  } catch {
    return null
  }
}

/** `origin` is where the web itself is served (window.location.origin). */
export function readConfig(
  env: Record<string, string | undefined>,
  origin: string,
): { config: Config } | { problems: string[] } {
  const value = (name: string) => (env[name] ?? '').trim()
  const config = {
    supabaseUrl: value(NAMES.supabaseUrl),
    supabaseKey: value(NAMES.supabaseKey),
    apiUrl: value(NAMES.apiUrl).replace(/\/+$/, ''),
  }
  const problems: string[] = Object.entries(NAMES)
    .filter(([field]) => !config[field as keyof Config])
    .map(([, name]) => `Falta ${name}.`)

  if (isSecretKey(config.supabaseKey)) {
    problems.push(
      `${NAMES.supabaseKey} es una clave secreta. Usa la clave pública y cambia la secreta.`,
    )
  }

  for (const field of ['supabaseUrl', 'apiUrl'] as const) {
    if (config[field] && originOf(config[field]) === null) {
      problems.push(`${NAMES[field]} no es una dirección válida (¿empieza por http?).`)
    }
  }

  // Pointing at itself, the web would get its own page instead of the API.
  if (config.apiUrl && originOf(config.apiUrl) === origin) {
    problems.push(
      `${NAMES.apiUrl} apunta a esta misma web (${origin}). Debe ser la dirección de la API, por ejemplo http://127.0.0.1:8000.`,
    )
  }

  return problems.length ? { problems } : { config }
}
