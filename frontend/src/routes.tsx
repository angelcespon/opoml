import type { RouteObject } from 'react-router'

import { RequireAuth } from '@/auth/RequireAuth'
import { DesignSample } from '@/design/DesignSample'
import { LibraryScreen } from '@/library/LibraryScreen'
import { AppLayout } from '@/screens/AppLayout'
import { HomeScreen } from '@/screens/HomeScreen'
import { LoginScreen } from '@/screens/LoginScreen'
import { NewTestScreen } from '@/tests/NewTestScreen'
import { PracticeScreen } from '@/tests/PracticeScreen'
import { ReviewScreen } from '@/tests/ReviewScreen'

export const routes: RouteObject[] = [
  { path: '/entrar', element: <LoginScreen /> },
  {
    element: <RequireAuth />,
    children: [
      {
        element: <AppLayout />,
        children: [
          { path: '/', element: <HomeScreen /> },
          { path: '/biblioteca', element: <LibraryScreen /> },
          { path: '/tests/nuevo', element: <NewTestScreen /> },
          { path: '/tests/:id', element: <PracticeScreen /> },
          { path: '/tests/:id/revision', element: <ReviewScreen /> },
        ],
      },
    ],
  },
  // The design sample, only while developing.
  ...(import.meta.env.DEV
    ? [{ path: '/muestra', element: <DesignSample /> }]
    : []),
  { path: '*', element: <p className="p-8">Esta página no existe.</p> },
]
