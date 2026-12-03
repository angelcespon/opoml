// Used by the build (vite.config.ts). Vite writes every VITE_* variable into
// the JavaScript, even one the code never uses, so all of them are checked.

import { isSecretKey } from './config.ts'

/** The names, never the values, of the VITE_* variables holding a secret key. */
export function secretVariables(env: Record<string, unknown>): string[] {
  return Object.entries(env)
    .filter(
      ([name, value]) =>
        name.startsWith('VITE_') &&
        typeof value === 'string' &&
        // Trimmed as readConfig does before asking the same function.
        isSecretKey(value.trim()),
    )
    .map(([name]) => name)
}
