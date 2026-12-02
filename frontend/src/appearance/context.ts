import { createContext, useContext } from 'react'

import type { Preference, Theme } from './theme'

export type ThemeState = {
  preference: Preference
  theme: Theme // what is shown now
  setPreference: (preference: Preference) => void
}

export const ThemeContext = createContext<ThemeState | null>(null)

export function useTheme(): ThemeState {
  const state = useContext(ThemeContext)

  if (!state) throw new Error('useTheme needs a ThemeProvider')

  return state
}
