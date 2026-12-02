import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { ThemeContext } from './context'
import {
  applyTheme,
  DARK_QUERY,
  isPreference,
  readPreference,
  resolveTheme,
  savePreference,
  type Preference,
} from './theme'

function storage(): Storage | null {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

function initialPreference(): Preference {
  // While developing, ?theme=dark lets a screenshot ask for a theme.
  const asked = import.meta.env.DEV
    ? new URLSearchParams(window.location.search).get('theme')
    : null

  return isPreference(asked) ? asked : readPreference(storage())
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [preference, setPreference] = useState<Preference>(initialPreference)
  const [systemDark, setSystemDark] = useState(
    () => window.matchMedia(DARK_QUERY).matches,
  )
  const theme = resolveTheme(preference, systemDark)

  // The system can change while the page is open (evening mode, for example).
  useEffect(() => {
    const query = window.matchMedia(DARK_QUERY)
    const change = (event: MediaQueryListEvent) => setSystemDark(event.matches)

    query.addEventListener('change', change)

    return () => query.removeEventListener('change', change)
  }, [])

  useEffect(() => applyTheme(theme), [theme])

  const state = useMemo(
    () => ({
      preference,
      theme,
      setPreference(next: Preference) {
        savePreference(storage(), next)
        setPreference(next)
      },
    }),
    [preference, theme],
  )

  return <ThemeContext.Provider value={state}>{children}</ThemeContext.Provider>
}
