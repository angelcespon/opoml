// @vitest-environment jsdom
// «Borrar test»: only for a test that has not been started, with confirmation.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { PracticeScreen } from './PracticeScreen'
import type { Practice } from './types'

beforeAll(() => {
  // jsdom has no ResizeObserver and Radix asks for one.
  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
})

afterEach(cleanup)

const practiceOf = (over: Partial<Practice> = {}): Practice => ({
  id: 58,
  status: 'ready',
  question_count: 15,
  generated_count: 15,
  error_message: null,
  correction_mode: 'end',
  penalty_mode: 'standard',
  time_limit_seconds: null,
  started_at: null,
  deadline_at: null,
  server_now: '2026-12-03T10:00:00Z',
  submit_reason: null,
  questions: [],
  ...over,
})

type Reply = 'ok' | ApiError

function setup(first: Partial<Practice> = {}, reply: Reply = 'ok') {
  const calls: { path: string; method: string }[] = []
  const live = { practice: practiceOf(first), reply }
  let release: (() => void) | null = null
  const hold = { on: false }

  const api = (async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    calls.push({ path, method })

    if (method === 'DELETE') {
      if (hold.on) await new Promise<void>((resolve) => (release = resolve))
      if (live.reply !== 'ok') throw live.reply

      return undefined
    }

    return structuredClone(live.practice)
  }) as Api

  const router = createMemoryRouter(
    [
      { path: '/tests/:id', element: <PracticeScreen /> },
      { path: '/', element: <p>Inicio</p> },
      { path: '/biblioteca', element: <p>Biblioteca</p> },
    ],
    { initialEntries: ['/tests/58'] },
  )
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={queryClient}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )

  const deletes = () => calls.filter((call) => call.method === 'DELETE')
  const reads = () => calls.filter((call) => call.method === 'GET').length

  return { calls, live, hold, deletes, reads, router, queryClient, release: () => release?.() }
}

const confirm = () => {
  const dialog = screen.getByRole('dialog')

  return Array.from(dialog.querySelectorAll('button')).find((b) => b.textContent === 'Borrar test')!
}

describe('which tests offer it', () => {
  test.each([
    ['ready', {}],
    ['partial', { generated_count: 9 }],
    ['failed', { status: 'failed', generated_count: 0 }],
  ] as const)('%s has the button', async (_name, over) => {
    setup(over)

    expect(await screen.findByRole('button', { name: 'Borrar test' })).toBeTruthy()
  })

  test.each([
    ['generating', { status: 'generating', generated_count: 3 }, 'Generando tu test…'],
    ['in progress', { status: 'in_progress', started_at: '2026-12-03T09:59:00Z', deadline_at: null }, null],
    ['submitted', { status: 'submitted' }, null],
  ] as const)('%s does not', async (_name, over, text) => {
    setup(over)

    if (text) await screen.findByText(text)
    else await waitFor(() => expect(screen.queryByText('Cargando…')).toBeNull())

    expect(screen.queryByRole('button', { name: 'Borrar test' })).toBeNull()
  })
})

describe('the confirmation', () => {
  test('asks first, with focus on «Cancelar», and cancelling sends nothing', async () => {
    const { deletes } = setup()
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))

    expect(screen.getByRole('dialog', { name: '¿Borrar este test?' })).toBeTruthy()
    await waitFor(() =>
      expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Cancelar' })),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(deletes()).toHaveLength(0)
  })

  test('with generated questions it says they still count for today', async () => {
    setup()
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))

    expect(screen.getByText(/siguen contando para tu límite de hoy/)).toBeTruthy()
  })

  test('a failed test says nothing was taken off', async () => {
    setup({ status: 'failed', generated_count: 0 })
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))

    expect(screen.getByText(/No se te descontó nada/)).toBeTruthy()
    expect(screen.queryByText(/siguen contando/)).toBeNull()
  })
})

describe('deleting', () => {
  test('goes to Inicio, sends one request and never reads the deleted test again', async () => {
    const { deletes, calls, router, queryClient } = setup()
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))
    expect(queryClient.getQueryData(['practice', 58])).toBeDefined()

    fireEvent.click(confirm())

    expect(await screen.findByText('Inicio')).toBeTruthy()
    expect(router.state.location.pathname).toBe('/')
    // Going back to /tests/58 must not show the deleted test from the cache.
    expect(queryClient.getQueryData(['practice', 58])).toBeUndefined()
    expect(deletes()).toEqual([{ path: '/practices/58', method: 'DELETE' }])
    // Nothing after the DELETE asks for the test that no longer exists.
    const after = calls.slice(calls.findIndex((call) => call.method === 'DELETE') + 1)
    expect(after.filter((call) => call.path === '/practices/58')).toEqual([])
  })

  test('two clicks in the same instant send one request', async () => {
    const { deletes, hold, release } = setup()
    hold.on = true
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))

    const button = confirm()

    act(() => {
      fireEvent.click(button)
      fireEvent.click(button)
    })

    expect(deletes()).toHaveLength(1)
    await act(async () => release())
    expect(await screen.findByText('Inicio')).toBeTruthy()
  })

  test('while it is sending, the buttons cannot be used', async () => {
    const { hold, release, deletes } = setup()
    hold.on = true
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))
    fireEvent.click(confirm())

    const cancel = screen.getByRole('button', { name: 'Cancelar' }) as HTMLButtonElement

    expect(cancel.disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Borrando…' })).toBeTruthy()
    expect(deletes()).toHaveLength(1)
    await act(async () => release())
  })

  test('a 404 counts as deleted', async () => {
    setup({}, new ApiError(404, 'Test not found'))
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))
    fireEvent.click(confirm())

    expect(await screen.findByText('Inicio')).toBeTruthy()
  })

  test('a 409 closes the dialog and shows the real state, reading once', async () => {
    const { live, reads, deletes } = setup({}, new ApiError(409, 'Only a test that has not been started can be deleted'))
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))
    const before = reads()
    // Meanwhile the test was started somewhere else.
    live.practice = practiceOf({ status: 'in_progress', started_at: '2026-12-03T09:59:00Z' })

    fireEvent.click(confirm())

    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Borrar test' })).toBeNull())
    expect(reads()).toBe(before + 1)
    expect(deletes()).toHaveLength(1)
  })

  test('a 409 on a test that is still deletable says it cannot be, once', async () => {
    const { reads } = setup({}, new ApiError(409, 'The test has reports and cannot be deleted'))
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))
    const before = reads()

    fireEvent.click(confirm())

    expect(await screen.findByText('Este test ya no se puede borrar.')).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(reads()).toBe(before + 1)
  })

  test('a network error keeps the dialog open and allows trying again', async () => {
    const { live, deletes } = setup({}, new ApiError(0, 'No se puede conectar con la API.'))
    fireEvent.click(await screen.findByRole('button', { name: 'Borrar test' }))
    fireEvent.click(confirm())

    expect((await screen.findByRole('alert')).textContent).toMatch(/No se ha podido borrar el test/)
    expect(screen.getByRole('dialog')).toBeTruthy()

    live.reply = 'ok'
    fireEvent.click(confirm())

    expect(await screen.findByText('Inicio')).toBeTruthy()
    expect(deletes()).toHaveLength(2)
  })

  test('the button and the dialog are named and at least 44 px tall', async () => {
    setup()
    const open = await screen.findByRole('button', { name: 'Borrar test' })

    expect(open.className).toMatch(/h-11|min-h-11|h-12|min-h-12/)
    fireEvent.click(open)

    for (const name of ['Cancelar']) {
      expect(screen.getByRole('button', { name }).className).toMatch(/h-11|min-h-11|h-12|min-h-12/)
    }

    expect(confirm().className).toMatch(/h-11|min-h-11|h-12|min-h-12/)
  })
})
