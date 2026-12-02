// The frame of every screen behind the login. The other sections of the
// design (library, tests) are added with their screens.

import { LogOut } from 'lucide-react'
import { NavLink, Outlet } from 'react-router'

import { ThemeButton } from '@/appearance/ThemeButton'
import { useAuth } from '@/auth/context'
import { Button } from '@/components/ui/button'

export function AppLayout() {
  const { email, signOut } = useAuth()

  return (
    <div className="min-h-svh">
      <a
        href="#content"
        className="sr-only rounded-md bg-card px-4 py-3 focus:not-sr-only focus:absolute focus:m-2 focus:ring-3 focus:ring-ring"
      >
        Saltar al contenido
      </a>
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
          <p translate="no" className="text-xl font-semibold">
            OpoML
          </p>
          <nav aria-label="Principal" className="flex flex-1 gap-2">
            <NavLink
              to="/"
              end
              className="flex h-11 items-center rounded-md px-3 font-medium text-muted-foreground hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring aria-[current=page]:bg-accent aria-[current=page]:text-accent-foreground md:h-10"
            >
              Inicio
            </NavLink>
          </nav>
          <p className="min-w-0 truncate text-sm text-muted-foreground">
            {email}
          </p>
          <ThemeButton />
          <Button variant="outline" onClick={() => void signOut()}>
            <LogOut aria-hidden /> Cerrar sesión
          </Button>
        </div>
      </header>
      <main id="content" tabIndex={-1} className="mx-auto max-w-5xl px-4 py-8">
        <Outlet />
      </main>
    </div>
  )
}
