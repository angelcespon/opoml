import { createClient } from '@supabase/supabase-js'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'

import { AuthProvider } from '@/auth/AuthProvider'
import { ApiStatus } from '@/components/ApiStatus'
import { DesignSample } from '@/design/DesignSample'
import { ApiError, createApi } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'
import { readConfig, type Config } from '@/lib/config'
import { checkApi } from '@/lib/health'
import { routes } from '@/routes'

function start(config: Config) {
  const supabase = createClient(config.supabaseUrl, config.supabaseKey)
  const api = createApi({
    baseUrl: config.apiUrl,
    getToken: async () =>
      (await supabase.auth.getSession()).data.session?.access_token,
    // The API no longer accepts the session: back to the login.
    onUnauthorized: () => void supabase.auth.signOut({ scope: 'local' }),
  })
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        // Try even if the browser thinks it is offline, so a failure shows as
        // an error instead of a query waiting for ever.
        networkMode: 'always',
        // A 4xx will not change by asking again.
        retry: (count, error) =>
          count < 2 &&
          !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      },
    },
  })

  return {
    supabase,
    api,
    queryClient,
    router: createBrowserRouter(routes),
    checkApi: () => checkApi(config.apiUrl),
  }
}

const settings = readConfig(import.meta.env, window.location.origin)
const app = 'config' in settings ? start(settings.config) : null

export default function App() {
  // The design sample needs no settings (development only).
  if (!app && import.meta.env.DEV && window.location.pathname === '/muestra') {
    return <DesignSample />
  }

  if (!app) {
    return (
      <main className="mx-auto max-w-reading p-8">
        <h1 className="text-2xl font-semibold">Falta configurar la web</h1>
        <p>Revisa frontend/.env.local (copia de .env.example):</p>
        <ul className="list-disc pl-6">
          {'problems' in settings &&
            settings.problems.map((problem) => <li key={problem}>{problem}</li>)}
        </ul>
      </main>
    )
  }

  return (
    <QueryClientProvider client={app.queryClient}>
      <AuthProvider client={app.supabase.auth}>
        <ApiContext.Provider value={app.api}>
          <ApiStatus check={app.checkApi} />
          <RouterProvider router={app.router} />
        </ApiContext.Provider>
      </AuthProvider>
    </QueryClientProvider>
  )
}
