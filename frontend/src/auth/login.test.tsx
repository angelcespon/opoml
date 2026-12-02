// @vitest-environment jsdom
// Login, the screens behind it, the API client and the settings. Supabase and
// the network are faked.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeEach, describe, expect, test, vi } from 'vitest'

import { ThemeProvider } from '@/appearance/ThemeProvider'
import { ApiError, createApi, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'
import { isSecretKey, readConfig } from '@/lib/config'
import { routes } from '@/routes'

import { AuthProvider } from './AuthProvider'
import type { AuthClient } from './context'

beforeEach(() => {
  // The screens carry the theme button; jsdom has no matchMedia.
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener() {},
    removeEventListener() {},
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

type Listener = (event: string, session: unknown) => void

function fakeAuth({ signedIn = false } = {}) {
  const session = { access_token: 't', user: { email: 'ana@example.com' } }
  let current: unknown = signedIn ? session : null
  let listener: Listener = () => {}
  const emit = (event: string, next: unknown) => {
    current = next
    listener(event, next)
  }
  const client = {
    getSession: vi.fn(async () => ({ data: { session: current }, error: null })),
    onAuthStateChange: vi.fn((callback: Listener) => {
      listener = callback
      return { data: { subscription: { unsubscribe() {} } } }
    }),
    signInWithPassword: vi.fn(async ({ password }: { password: string }) => {
      if (password !== 'buena') {
        return { error: { status: 400, code: 'invalid_credentials' } }
      }
      emit('SIGNED_IN', session)
      return { error: null }
    }),
    signOut: vi.fn(async () => {
      emit('SIGNED_OUT', null)
      return { error: null }
    }),
  }

  return client
}

function open(path: string, auth = fakeAuth()) {
  const queryClient = new QueryClient()
  const api = (async () => ({ usage: { limit: 100, remaining: 95 } })) as Api
  const router = createMemoryRouter(routes, { initialEntries: [path] })

  render(
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <AuthProvider client={auth as unknown as AuthClient}>
          <ApiContext.Provider value={api}>
            <RouterProvider router={router} />
          </ApiContext.Provider>
        </AuthProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  )

  return { auth, queryClient, router }
}

async function fill(email: string, password: string) {
  fireEvent.change(await screen.findByLabelText('Correo electrónico'), {
    target: { value: email },
  })
  fireEvent.change(screen.getByLabelText('Contraseña'), {
    target: { value: password },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
}

describe('login', () => {
  test('a screen behind the login sends a visitor to it', async () => {
    const { router } = open('/')

    await screen.findByRole('button', { name: 'Entrar' })
    expect(router.state.location.pathname).toBe('/entrar')
  })

  test('signing in opens the screen that was asked for', async () => {
    const { auth, router } = open('/')

    await fill(' ana@example.com ', 'buena')

    await screen.findByRole('heading', { name: 'Inicio' })
    expect(router.state.location.pathname).toBe('/')
    expect(auth.signInWithPassword).toHaveBeenCalledWith({
      email: 'ana@example.com',
      password: 'buena',
    })
    expect(await screen.findByText('95')).toBeTruthy()
  })

  test('wrong credentials give one message and stay', async () => {
    open('/entrar')

    await fill('ana@example.com', 'mala')

    expect((await screen.findByRole('alert')).textContent).toBe(
      'El correo o la contraseña no son correctos.',
    )
    const button = screen.getByRole('button', { name: 'Entrar' })
    expect((button as HTMLButtonElement).disabled).toBe(false)
  })

  test('empty fields are not sent and the first one gets the focus', async () => {
    const { auth } = open('/entrar')

    await fill('', '')

    expect(screen.getByText('Escribe tu correo.')).toBeTruthy()
    expect(screen.getByText('Escribe tu contraseña.')).toBeTruthy()
    expect(document.activeElement?.id).toBe('email')
    expect(auth.signInWithPassword).not.toHaveBeenCalled()
  })

  test('while sending, the form cannot be sent twice', async () => {
    const auth = fakeAuth()
    auth.signInWithPassword.mockImplementation(() => new Promise(() => {}))
    open('/entrar', auth)

    await fill('ana@example.com', 'buena')

    const button = await screen.findByRole('button', { name: 'Entrando…' })
    expect((button as HTMLButtonElement).disabled).toBe(true)
  })

  test('someone signed in is not asked again', async () => {
    const { router } = open('/entrar', fakeAuth({ signedIn: true }))

    await screen.findByRole('heading', { name: 'Inicio' })
    expect(router.state.location.pathname).toBe('/')
  })

  test('signing out leaves this browser only and forgets the data', async () => {
    const { auth, queryClient } = open('/', fakeAuth({ signedIn: true }))
    await screen.findByText('95')

    fireEvent.click(screen.getByRole('button', { name: 'Cerrar sesión' }))

    await screen.findByRole('button', { name: 'Entrar' })
    expect(auth.signOut).toHaveBeenCalledWith({ scope: 'local' })
    await waitFor(() =>
      expect(queryClient.getQueryData(['me'])).toBeUndefined(),
    )
  })
})

describe('API client', () => {
  function client(status: number, body: unknown, token: string | undefined = 'abc') {
    const onUnauthorized = vi.fn()
    const fetcher = vi.fn<typeof fetch>(
      async () =>
        new Response(status === 204 ? null : JSON.stringify(body), { status }),
    )
    const api = createApi({
      baseUrl: 'http://api',
      getToken: async () => token,
      onUnauthorized,
      fetcher,
    })

    return { api, fetcher, onUnauthorized }
  }

  const sent = (fetcher: ReturnType<typeof client>['fetcher']) =>
    new Headers(fetcher.mock.calls[0][1]!.headers)

  test('sends the token and returns the body', async () => {
    const { api, fetcher } = client(200, { ok: 1 })

    await expect(api('/me')).resolves.toEqual({ ok: 1 })

    expect(fetcher.mock.calls[0][0]).toBe('http://api/me')
    expect(sent(fetcher).get('Authorization')).toBe('Bearer abc')
  })

  test('says JSON only for JSON bodies', async () => {
    const json = client(200, {})
    await json.api('/x', { method: 'POST', body: '{}' })
    expect(sent(json.fetcher).get('Content-Type')).toBe('application/json')

    const file = client(200, {})
    await file.api('/x', { method: 'POST', body: new FormData() })
    expect(sent(file.fetcher).has('Content-Type')).toBe(false)
  })

  test('a 204 has no body', async () => {
    await expect(client(204, null).api('/x')).resolves.toBeUndefined()
  })

  test('a 401 ends the session; other errors do not', async () => {
    const expired = client(401, { detail: 'Invalid' })
    await expect(expired.api('/me')).rejects.toThrow('Invalid')
    expect(expired.onUnauthorized).toHaveBeenCalledOnce()

    const limit = client(429, { detail: { remaining: 3 } })
    const error = await limit
      .api('/practices')
      .catch((caught: unknown) => caught as ApiError)
    expect(error).toBeInstanceOf(ApiError)
    const { status, detail } = error as ApiError
    expect([status, detail]).toEqual([429, { remaining: 3 }])
    expect(limit.onUnauthorized).not.toHaveBeenCalled()
  })

  test('an unreachable server is status 0', async () => {
    const api = createApi({
      baseUrl: 'http://api',
      getToken: async () => undefined,
      onUnauthorized: () => {},
      fetcher: async () => {
        throw new TypeError('Failed to fetch')
      },
    })

    await expect(api('/me')).rejects.toMatchObject({ status: 0 })
  })
})

describe('settings', () => {
  const jwt = (role: string) => `x.${btoa(JSON.stringify({ role }))}.y`
  const env = {
    VITE_SUPABASE_URL: 'https://p.supabase.co',
    VITE_SUPABASE_ANON_KEY: jwt('anon'),
    VITE_API_URL: 'http://127.0.0.1:8000/',
  }

  const WEB = 'http://localhost:5173'

  test('reads the three values', () => {
    expect(readConfig(env, WEB)).toEqual({
      config: {
        supabaseUrl: env.VITE_SUPABASE_URL,
        supabaseKey: env.VITE_SUPABASE_ANON_KEY,
        apiUrl: 'http://127.0.0.1:8000',
      },
    })
  })

  test('names what is missing', () => {
    expect(readConfig({}, WEB)).toEqual({
      problems: [
        'Falta VITE_SUPABASE_URL.',
        'Falta VITE_SUPABASE_ANON_KEY.',
        'Falta VITE_API_URL.',
      ],
    })
  })

  test.each([jwt('service_role'), 'sb_secret_abc'])(
    'refuses a secret key',
    (key) => {
      expect(isSecretKey(key)).toBe(true)
      expect(
        readConfig({ ...env, VITE_SUPABASE_ANON_KEY: key }, WEB),
      ).toHaveProperty('problems')
    },
  )

  test.each([jwt('anon'), 'sb_publishable_abc', ''])('accepts %s', (key) => {
    expect(isSecretKey(key)).toBe(false)
  })
})
