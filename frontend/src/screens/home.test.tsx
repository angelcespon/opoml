// @vitest-environment jsdom
// The card of Inicio is never blank.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { HomeScreen } from './HomeScreen'

afterEach(cleanup)

// These tests are about the limit card: the list of recent tests (it has its
// own tests) always answers «no tests», so `api` only sees the other calls.
function home(api: Api) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const routed = ((path: string, init?: RequestInit) =>
    path.startsWith('/practices')
      ? Promise.resolve({ total: 0, items: [] })
      : api(path, init)) as Api
  const router = createMemoryRouter([{ path: '/', element: <HomeScreen /> }])

  render(
    <QueryClientProvider client={queryClient}>
      <ApiContext.Provider value={routed}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )
}

const card = () => screen.getByRole('heading', { name: 'Inicio' }).parentElement!

describe('Inicio', () => {
  test('while waiting it says it is loading', () => {
    home((() => new Promise(() => {})) as Api)

    expect(card().textContent).toContain('Cargando…')
  })

  test('shows the limit', async () => {
    home((async () => ({ usage: { limit: 100, remaining: 12345 } })) as Api)

    expect(await screen.findByText('12.345')).toBeTruthy()
    expect(card().textContent).toContain('de 100 preguntas')
  })

  test('a failure is a clear message with a way to retry', async () => {
    const api = vi
      .fn<Api>()
      .mockRejectedValueOnce(new ApiError(0, 'No se puede conectar.'))
      .mockResolvedValueOnce({ usage: { limit: 100, remaining: 7 } })
    home(api as unknown as Api)

    expect((await screen.findByText(/No se han podido cargar/)).textContent).toContain(
      'No se puede conectar.',
    )
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByText('7')).toBeTruthy()
  })

  test.each([
    ['null', null],
    ['an empty object', {}],
    ['HTML text', '<html></html>'],
    ['the wrong shape', { usage: { limit: 'cien' } }],
    ['a list', []],
  ])('%s from the API is an error, not a blank card', async (_name, body) => {
    home((async () => body) as Api)

    expect((await screen.findByText(/algo inesperado/)).textContent).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Reintentar' })).toBeTruthy()
  })

  test('the card has text in every state', async () => {
    let finish!: (value: unknown) => void
    home((() =>
      new Promise<unknown>((resolve) => {
        finish = resolve
      })) as Api)
    expect(card().textContent!.length).toBeGreaterThan('Inicio'.length)

    finish({ usage: { limit: 100, remaining: 5 } })
    await screen.findByText('5')
    expect(card().textContent!.length).toBeGreaterThan('Inicio'.length)
  })
})
