import type { SupabaseClient } from '@supabase/supabase-js'
import { createContext, useContext } from 'react'

/** The part of Supabase Auth the app uses (tests pass a fake one). */
export type AuthClient = Pick<
  SupabaseClient['auth'],
  'getSession' | 'onAuthStateChange' | 'signInWithPassword' | 'signOut'
>

export type Auth = {
  status: 'loading' | 'signed-out' | 'signed-in'
  email: string | undefined
  /** Resolves to a message to show, or null if the user got in. */
  signIn: (email: string, password: string) => Promise<string | null>
  signOut: () => Promise<void>
}

export const AuthContext = createContext<Auth | null>(null)

export function useAuth(): Auth {
  const auth = useContext(AuthContext)

  if (!auth) throw new Error('useAuth needs an AuthProvider')

  return auth
}
