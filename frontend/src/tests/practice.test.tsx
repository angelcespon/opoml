// @vitest-environment jsdom
// The screen of a test being generated, and the rules that choose its view.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { describeLimit, STALL_MS, viewOf } from './practice-state'
import { PracticeScreen } from './PracticeScreen'
import { PRACTICE_POLL_MS } from './queries'
import type { Practice } from './types'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const practiceOf = (over: Partial<Practice> = {}): Practice => ({
  id: 58,
  status: 'generating',
  question_count: 15,
  generated_count: 9,
  error_message: null,
  correction_mode: 'end',
  penalty_mode: 'standard',
  time_limit_seconds: 2700,
  started_at: null,
  deadline_at: null,
  server_now: '2026-12-02T10:00:00Z',
  submit_reason: null,
  questions: [],
  ...over,
})

describe('which view a test is in', () => {
  test.each([
    ['generating', { status: 'generating' }, { kind: 'generating', done: 9, total: 15 }],
    ['ready and complete', { status: 'ready', generated_count: 15 }, { kind: 'ready', done: 15 }],
    ['ready but short', { status: 'ready', generated_count: 9 }, { kind: 'partial', done: 9, total: 15 }],
    ['ready with a single question asked and saved', { status: 'ready', question_count: 1, generated_count: 1 }, { kind: 'ready', done: 1 }],
    ['failed', { status: 'failed', generated_count: 0 }, { kind: 'failed' }],
    ['in progress', { status: 'in_progress' }, { kind: 'in_progress' }],
    ['submitted', { status: 'submitted' }, { kind: 'submitted' }],
  ] as const)('%s', (_name, over, expected) => {
    expect(viewOf(practiceOf(over))).toEqual(expected)
  })

  test('a ready test with no questions is never offered, it counts as failed', () => {
    expect(viewOf(practiceOf({ status: 'ready', generated_count: 0 }))).toEqual({ kind: 'failed' })
  })

  test('the limit is told in words', () => {
    expect(describeLimit(null)).toBe('Sin límite de tiempo')
    expect(describeLimit(2700)).toBe('45 minutos')
    expect(describeLimit(60)).toBe('1 minuto')
    expect(describeLimit(3600)).toBe('1 hora')
    expect(describeLimit(5400)).toBe('1 hora y 30 minutos')
    expect(describeLimit(10800)).toBe('3 horas')
  })
})

type Setup = { first?: () => Practice; url?: string; state?: unknown }

function setup({ first, url = '/tests/58', state }: Setup = {}) {
  const calls: string[] = []
  const live = { practice: first ? first() : practiceOf(), fail: null as ApiError | null }

  const api = (async (path: string) => {
    calls.push(path)
    if (live.fail) throw live.fail

    return structuredClone(live.practice)
  }) as Api

  const router = createMemoryRouter(
    [
      { path: '/tests/:id', element: <PracticeScreen /> },
      { path: '/tests/nuevo', element: <p>Configurar</p> },
      { path: '/', element: <p>Inicio</p> },
      { path: '/biblioteca', element: <p>Biblioteca</p> },
    ],
    { initialEntries: [{ pathname: url, state }] },
  )
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )
  const reads = () => calls.filter((path) => path === '/practices/58').length

  return { calls, live, reads, view, router }
}

async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
    // The query tells React in the next turn: let it show.
    await vi.advanceTimersByTimeAsync(10)
  })
}

describe('Tu test: generando', () => {
  test('while loading it says so', () => {
    setup()

    expect(screen.getByRole('status').textContent).toBe('Cargando…')
  })

  test('shows the progress in words and as a bar', async () => {
    setup()

    expect(await screen.findByText('9 de 15 listas')).toBeTruthy()
    expect(screen.getByRole('progressbar', { name: 'Preguntas listas' }).getAttribute('aria-valuenow')).toBe('60')
    expect(screen.getByText(/Puedes salir de esta pantalla/)).toBeTruthy()
  })

  test('a single question asked is singular', async () => {
    setup({ first: () => practiceOf({ question_count: 1, generated_count: 0 }) })

    expect(await screen.findByText('0 de 1 lista')).toBeTruthy()
  })

  test('offers the way out while it generates', async () => {
    setup()
    await screen.findByText('9 de 15 listas')

    expect(screen.getByRole('link', { name: 'Ir a Inicio' }).getAttribute('href')).toBe('/')
    expect(screen.getByRole('link', { name: 'Ir a la biblioteca' }).getAttribute('href')).toBe('/biblioteca')
  })

  test('reads again every 2 s and shows the advance', async () => {
    vi.useFakeTimers()

    const { live, reads } = setup()

    await tick(0)
    expect(reads()).toBe(1)

    live.practice = practiceOf({ generated_count: 12 })
    await tick(PRACTICE_POLL_MS)
    expect(reads()).toBe(2)
    expect(screen.getByText('12 de 15 listas')).toBeTruthy()
  })

  test.each([
    ['ready', { status: 'ready', generated_count: 15 }, /Tu test está listo/],
    ['partial', { status: 'ready', generated_count: 9 }, /Se han generado/],
    ['failed', { status: 'failed', generated_count: 0 }, /No se ha podido generar/],
  ] as const)('the polling stops when it ends as %s', async (_name, over, text) => {
    vi.useFakeTimers()

    const { live, reads } = setup()

    await tick(0)
    live.practice = practiceOf(over)
    await tick(PRACTICE_POLL_MS)
    expect(screen.getByText(text)).toBeTruthy()

    const done = reads()

    await tick(60_000)
    expect(reads()).toBe(done)
  })

  test('leaving the screen stops the polling', async () => {
    vi.useFakeTimers()

    const { reads, view } = setup()

    await tick(0)
    await tick(PRACTICE_POLL_MS)
    const before = reads()

    view.unmount()
    await tick(60_000)
    expect(reads()).toBe(before)
  })

  test('a test that is not generating is read once', async () => {
    vi.useFakeTimers()

    const { reads } = setup({ first: () => practiceOf({ status: 'ready', generated_count: 15 }) })

    await tick(0)
    await tick(60_000)
    expect(reads()).toBe(1)
  })

  test('without progress for a while it says it is slow; any advance starts the wait again', async () => {
    vi.useFakeTimers()

    const { live } = setup()
    const slow = () => screen.queryByText(/Está tardando más de lo normal/)

    await tick(0)
    await tick(STALL_MS - 4000)
    expect(slow()).toBeNull()

    // The advance is read at the next poll, about 88 s in: the wait starts
    // again there, so the note must not appear at the original 90 s.
    live.practice = practiceOf({ generated_count: 10 })
    await tick(6000)
    expect(screen.getByText('10 de 15 listas')).toBeTruthy()
    expect(slow()).toBeNull()

    await tick(STALL_MS - 8000) // about 174 s: 86 s after the advance
    expect(slow()).toBeNull()
    await tick(8000) // about 182 s: more than 90 s after it
    expect(slow()).not.toBeNull()
  })

  test('a failed update keeps the last answer and says so', async () => {
    vi.useFakeTimers()

    const { live } = setup()

    await tick(0)
    live.fail = new ApiError(0, 'No se puede conectar.')
    await tick(PRACTICE_POLL_MS)

    expect(screen.getByText('9 de 15 listas')).toBeTruthy()
    expect(screen.getByText(/No se puede actualizar ahora mismo/)).toBeTruthy()

    live.fail = null
    live.practice = practiceOf({ generated_count: 11 })
    await tick(PRACTICE_POLL_MS)

    expect(screen.getByText('11 de 15 listas')).toBeTruthy()
    expect(screen.queryByText(/No se puede actualizar ahora mismo/)).toBeNull()
  })
})

describe('Tu test: ready, partial and failed', () => {
  test('a complete test says how many questions, the time and the penalty', async () => {
    setup({ first: () => practiceOf({ status: 'ready', generated_count: 15 }) })

    expect(await screen.findByText(/Tu test está listo/)).toBeTruthy()
    expect(screen.getByText('15 preguntas')).toBeTruthy()
    expect(screen.getByText('45 minutos')).toBeTruthy()
    expect(screen.getByText('Con penalización')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Empezar' })).toBeTruthy()
    expect(screen.getByText(/El reloj de 45 minutos no corre hasta que pulses «Empezar»/)).toBeTruthy()
  })

  test('no limit and no penalty are told as such', async () => {
    setup({
      first: () =>
        practiceOf({ status: 'ready', generated_count: 15, time_limit_seconds: null, penalty_mode: 'none' }),
    })

    expect(await screen.findByText('Sin límite de tiempo')).toBeTruthy()
    expect(screen.getByText('Sin penalización')).toBeTruthy()
  })

  test('a partial test says how many, that the rest cost nothing, and offers to go back', async () => {
    setup({
      first: () => practiceOf({ status: 'ready', generated_count: 9 }),
      state: { configure: '/tests/nuevo?documentos=1' },
    })

    expect(await screen.findByText(/Se han generado/)).toBeTruthy()
    expect(screen.getByText('9 de 15').tagName).toBe('STRONG')
    expect(screen.getByText(/Las 6 que faltan no cuentan para tu límite de hoy/)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Volver a configurar' }).getAttribute('href')).toBe(
      '/tests/nuevo?documentos=1',
    )
    expect(screen.getByRole('button', { name: 'Empezar con las 9 que hay' })).toBeTruthy()
  })

  test('a failed test says nothing was charged', async () => {
    setup({
      first: () => practiceOf({ status: 'failed', generated_count: 0, error_message: 'Processing failed. Please try again.' }),
    })

    const alert = await screen.findByRole('alert')

    expect(alert.textContent).toContain('No se ha podido generar el test')
    expect(alert.textContent).toContain('No se te ha descontado ninguna pregunta')
    // The server's English text is not shown.
    expect(document.body.textContent).not.toContain('Processing failed')
  })

  test('«Volver a configurar» only appears if we know where from', async () => {
    setup({ first: () => practiceOf({ status: 'failed', generated_count: 0 }) })
    await screen.findByRole('alert')

    expect(screen.queryByRole('link', { name: 'Volver a configurar' })).toBeNull()
  })

  test.each([
    ['submitted', /ya se ha entregado/],
  ] as const)('a test that is %s is said so', async (status, text) => {
    setup({ first: () => practiceOf({ status, generated_count: 15 }) })

    expect(await screen.findByText(text)).toBeTruthy()
  })

  test('the links are at least 44 px high', async () => {
    setup({ first: () => practiceOf({ status: 'failed', generated_count: 0 }), state: { configure: '/tests/nuevo?documentos=1' } })
    await screen.findByRole('alert')

    for (const link of screen.getAllByRole('link')) expect(link.className).toContain('min-h-11')
  })
})

describe('Tu test: errores', () => {
  /** The screen at /tests/58 with an API that answers as `answer` says. */
  function mount(answer: (attempt: number) => unknown) {
    let attempt = 0
    const api = (async () => {
      const result = answer(attempt++)

      if (result instanceof Error) throw result

      return result
    }) as Api
    const router = createMemoryRouter([{ path: '/tests/:id', element: <PracticeScreen /> }], {
      initialEntries: ['/tests/58'],
    })

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <ApiContext.Provider value={api}>
          <RouterProvider router={router} />
        </ApiContext.Provider>
      </QueryClientProvider>,
    )
  }

  test('a 404 (a missing test, or another user\'s) says the test does not exist', async () => {
    mount(() => new ApiError(404, 'Test not found'))

    expect(await screen.findByText('Este test no existe.')).toBeTruthy()
    // Retrying cannot help, and nothing says it exists for someone else.
    expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull()
  })

  test.each(['abc', '0', '-5', '1.5', '99999999999'])('a bad id (%s) does not even ask the API', (id) => {
    const { calls } = setup({ url: `/tests/${id}` })

    expect(screen.getByText('Este test no existe.')).toBeTruthy()
    expect(calls).toHaveLength(0)
  })

  test('a failure to load is an error with a retry that works', async () => {
    mount((attempt) =>
      attempt === 0
        ? new ApiError(0, 'No se puede conectar con la API.')
        : practiceOf({ status: 'ready', generated_count: 15 }),
    )

    expect((await screen.findByRole('alert')).textContent).toContain('No se puede conectar con la API.')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByText(/Tu test está listo/)).toBeTruthy()
  })

  test('an answer that is not a test is an error, not a blank screen', async () => {
    mount(() => ({ nope: true }))

    expect((await screen.findByRole('alert')).textContent).toContain('algo inesperado')
  })
})
