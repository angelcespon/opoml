import { Monitor, Moon, Sun } from 'lucide-react'

import { Button } from '@/components/ui/button'

import { useTheme } from './context'
import { nextPreference, type Preference } from './theme'

const NAME: Record<Preference, string> = {
  system: 'sistema',
  light: 'claro',
  dark: 'oscuro',
}

const ICON = { system: Monitor, light: Sun, dark: Moon }

/** One button: system → light → dark → system. */
export function ThemeButton() {
  const { preference, setPreference } = useTheme()
  const Icon = ICON[preference]

  return (
    <Button
      variant="outline"
      aria-label={`Tema: ${NAME[preference]}. Cambiar a ${NAME[nextPreference(preference)]}.`}
      onClick={() => setPreference(nextPreference(preference))}
    >
      <Icon aria-hidden />
      <span aria-hidden className="hidden sm:inline">
        Tema: {NAME[preference]}
      </span>
    </Button>
  )
}
