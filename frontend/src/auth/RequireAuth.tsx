// Screens behind the login. This only decides what to show: the real
// protection is the API, which verifies the token on every request.

import { Navigate, Outlet, useLocation } from 'react-router'

import { useAuth } from './context'

export function RequireAuth() {
  const { status } = useAuth()
  const location = useLocation()

  if (status === 'loading') {
    return (
      <p role="status" className="p-8 text-muted-foreground">
        Cargando…
      </p>
    )
  }

  if (status === 'signed-out') {
    const from = location.pathname + location.search

    return <Navigate to="/entrar" replace state={{ from }} />
  }

  return <Outlet />
}
