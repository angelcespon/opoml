// Light or dark: the system's choice, or the user's own.
// index.html applies the same rule before the page paints, so there is no
// flash of the wrong theme (a test keeps both in step).

export type Preference = 'system' | 'light' | 'dark'
export type Theme = 'light' | 'dark'

export const STORAGE_KEY = 'opoml-theme'
export const DARK_QUERY = '(prefers-color-scheme: dark)'

const ORDER: Preference[] = ['system', 'light', 'dark']

export function isPreference(value: unknown): value is Preference {
  return ORDER.includes(value as Preference)
}

export function resolveTheme(preference: Preference, systemDark: boolean): Theme {
  if (preference === 'system') return systemDark ? 'dark' : 'light'

  return preference
}

/** What the next click on the button gives: system, light, dark, system… */
export function nextPreference(preference: Preference): Preference {
  return ORDER[(ORDER.indexOf(preference) + 1) % ORDER.length]
}

/** Storage can be missing or full (private windows): never throw. */
export function readPreference(storage: Pick<Storage, 'getItem'> | null): Preference {
  try {
    const stored = storage?.getItem(STORAGE_KEY)

    return isPreference(stored) ? stored : 'system'
  } catch {
    return 'system'
  }
}

export function savePreference(
  storage: Pick<Storage, 'setItem' | 'removeItem'> | null,
  preference: Preference,
) {
  try {
    if (preference === 'system') storage?.removeItem(STORAGE_KEY)
    else storage?.setItem(STORAGE_KEY, preference)
  } catch {
    // The choice then lasts only until the page is closed.
  }
}

export function applyTheme(theme: Theme, doc: Document = document) {
  doc.documentElement.classList.toggle('dark', theme === 'dark')

  // The browser bar takes the colour of the page (read from the theme).
  const color = getComputedStyle(doc.body).backgroundColor
  let meta = doc.querySelector<HTMLMetaElement>('meta[name="theme-color"]')

  if (!meta) {
    meta = doc.createElement('meta')
    meta.name = 'theme-color'
    doc.head.appendChild(meta)
  }

  meta.content = color
}
