// The session of Supabase Auth. supabase-js keeps the token in the browser's
// storage and renews it; the app only asks who is signed in.

import type { Session } from '@supabase/supabase-js'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { AuthContext, type Auth, type AuthClient } from './context'

// One message for a wrong email and a wrong password: it does not tell which
// addresses have an account.
function messageFor(error: { status?: number; code?: string }): string {
  if (error.code === 'invalid_credentials' || error.status === 400) {
    return 'El correo o la contraseña no son correctos.'
  }
  if (error.status === 429) {
    return 'Demasiados intentos. Espera un momento y vuelve a probar.'
  }
  return 'No se ha podido iniciar sesión. Revisa tu conexión y vuelve a probar.'
}

export function AuthProvider({
  client,
  children,
}: {
  client: AuthClient
  children: ReactNode
}) {
  const queryClient = useQueryClient()
  const [session, setSession] = useState<Session | null | undefined>(undefined)

  useEffect(() => {
    let active = true

    client.getSession().then(({ data }) => {
      if (active) setSession(data.session)
    })
    const { data } = client.onAuthStateChange((event, next) => {
      // Nothing cached for one user may be shown to the next one.
      if (event === 'SIGNED_OUT') queryClient.clear()
      setSession(next)
    })

    return () => {
      active = false
      data.subscription.unsubscribe()
    }
  }, [client, queryClient])

  const auth = useMemo<Auth>(
    () => ({
      status:
        session === undefined
          ? 'loading'
          : session
            ? 'signed-in'
            : 'signed-out',
      email: session?.user.email,
      async signIn(email, password) {
        try {
          const { error } = await client.signInWithPassword({ email, password })
          return error ? messageFor(error) : null
        } catch {
          return messageFor({})
        }
      },
      async signOut() {
        // Only this browser: other devices stay signed in.
        await client.signOut({ scope: 'local' })
      },
    }),
    [client, session],
  )

  return <AuthContext.Provider value={auth}>{children}</AuthContext.Provider>
}
