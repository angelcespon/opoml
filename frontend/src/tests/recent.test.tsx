// @vitest-environment jsdom
// «Tests recientes» of Inicio: its words, its states and its polling.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { PRACTICE_POLL_MS } from './queries'
import { describeDocuments, describeItem } from './recent'
import { RecentTests } from './RecentTests'
import type { HistoryItem } from './types'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const itemOf = (over: Partial<HistoryItem> = {}): HistoryItem => ({
  id: 7,
  status: 'ready',
  created_at: '2026-12-02T10:00:00Z',
  started_at: null,
  submitted_at: null,
  submit_reason: null,
  question_count: 10,
  requested_question_count: 10,
  document_names: ['Ley 39-2015.pdf'],
  correct: null,
  incorrect: null,
  unanswered: null,
  accuracy_percentage: null,
  score: null,
  ...over,
})

describe('how a test of the list is told', () => {
  test.each([
    [{ status: 'generating', question_count: 4, requested_question_count: 10 }, 'Generando… 4 de 10', 'working'],
    [{ status: 'failed', question_count: 0 }, 'No se pudo generar', 'problem'],
    [{ status: 'ready' }, 'Listo · 10 preguntas', 'normal'],
    [{ status: 'ready', question_count: 1, requested_question_count: 1 }, 'Listo · 1 pregunta', 'normal'],
    [{ status: 'ready', question_count: 6 }, 'Parcial: 6 de 10 preguntas', 'normal'],
    [{ status: 'in_progress' }, 'En curso', 'normal'],
    [{ status: 'submitted' }, 'Entregado', 'normal'],
    [{ status: 'submitted', score: 6.5 }, 'Entregado · nota 6,5', 'normal'],
    [{ status: 'submitted', score: 4, submit_reason: 'timeout' }, 'Entregado · nota 4 · tiempo agotado', 'normal'],
  ] as const)('%j', (over, label, tone) => {
    expect(describeItem(itemOf(over))).toEqual({ label, tone })
  })

  test('the documents are listed, or a fallback if they are gone', () => {
    expect(describeDocuments(['A.pdf', 'B.pdf'])).toBe('A.pdf, B.pdf')
    expect(describeDocuments([])).toBe('Test sin documentos')
  })
})

function setup(answer: () => unknown) {
  const calls: string[] = []
  const api = (async (path: string) => {
    calls.push(path)
    const result = answer()

    if (result instanceof Error) throw result

    return result
  }) as Api
  const router = createMemoryRouter([
    { path: '/', element: <RecentTests /> },
    { path: '/tests/:id', element: <p>Pantalla del test</p> },
    { path: '/biblioteca', element: <p>Biblioteca</p> },
  ])
  const view = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )

  return { calls, view }
}

const history = (...items: HistoryItem[]) => ({ total: items.length, items })

describe('Tests recientes', () => {
  test('says it is loading', () => {
    setup(() => new Promise(() => {}))

    expect(screen.getByRole('status').textContent).toBe('Cargando…')
  })

  test('asks for the latest five only', async () => {
    const { calls } = setup(() => history())

    await screen.findByText(/Todavía no has creado ningún test/)
    expect(calls).toEqual(['/practices?limit=5'])
  })

  test('with no tests it points to the library', async () => {
    setup(() => history())

    await screen.findByText(/Todavía no has creado ningún test/)
    expect(screen.getByRole('link', { name: /Elige documentos en la biblioteca/ }).getAttribute('href')).toBe(
      '/biblioteca',
    )
  })

  test('each test links to its screen, with its documents and its state', async () => {
    setup(() =>
      history(
        itemOf({ id: 7 }),
        itemOf({ id: 8, status: 'failed', question_count: 0, document_names: ['B.pdf'] }),
      ),
    )

    const links = await screen.findAllByRole('link')

    expect(links.map((link) => link.getAttribute('href'))).toEqual(['/tests/7', '/tests/8'])
    expect(links[0].textContent).toContain('Ley 39-2015.pdf')
    expect(links[0].textContent).toContain('Listo · 10 preguntas')
    expect(links[1].textContent).toContain('No se pudo generar')
    for (const link of links) expect(link.className).toContain('min-h-11')
  })

  test('a failure is a message with a retry that works', async () => {
    let attempt = 0

    setup(() => (attempt++ === 0 ? new ApiError(0, 'No se puede conectar.') : history(itemOf())))

    expect((await screen.findByRole('alert')).textContent).toContain('No se puede conectar.')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByText(/Listo · 10 preguntas/)).toBeTruthy()
  })

  test.each([null, {}, 'html', { total: 1, items: [{ id: 1 }] }, { total: 1, items: 'no' }])(
    'an answer that is not a history (%j) is an error, not a blank list',
    async (body) => {
      setup(() => body)

      expect((await screen.findByRole('alert')).textContent).toContain('algo inesperado')
    },
  )
})

describe('Tests recientes: polling', () => {
  async function tick(ms: number) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms)
      await vi.advanceTimersByTimeAsync(10)
    })
  }

  test('while one is generating it reads again and shows the advance, then stops', async () => {
    vi.useFakeTimers()

    let current = history(itemOf({ status: 'generating', question_count: 2 }))
    const { calls } = setup(() => current)

    await tick(0)
    expect(screen.getByText(/Generando… 2 de 10/)).toBeTruthy()

    current = history(itemOf({ status: 'generating', question_count: 6 }))
    await tick(PRACTICE_POLL_MS)
    expect(screen.getByText(/Generando… 6 de 10/)).toBeTruthy()

    current = history(itemOf({ status: 'ready' }))
    await tick(PRACTICE_POLL_MS)
    expect(screen.getByText(/Listo · 10 preguntas/)).toBeTruthy()

    const done = calls.length

    await tick(60_000)
    expect(calls).toHaveLength(done)
  })

  test('with no test generating it is read once', async () => {
    vi.useFakeTimers()

    const { calls } = setup(() => history(itemOf(), itemOf({ id: 8, status: 'failed' })))

    await tick(0)
    await tick(60_000)
    expect(calls).toHaveLength(1)
  })

  test('leaving Inicio stops the polling', async () => {
    vi.useFakeTimers()

    const { calls, view } = setup(() => history(itemOf({ status: 'generating' })))

    await tick(0)
    await tick(PRACTICE_POLL_MS)
    const before = calls.length

    view.unmount()
    await tick(60_000)
    expect(calls).toHaveLength(before)
  })
})
