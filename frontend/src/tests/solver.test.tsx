// @vitest-environment jsdom
// Starting a test and solving it, against a fake API that can be slowed down
// or made to fail, one request at a time.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { PracticeScreen } from './PracticeScreen'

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
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

type Json = Record<string, unknown>
type Req = { method: string; path: string; body?: Json }

type Server = {
  practice: Json & { questions: Json[] }
  calls: Req[]
  /** The default answer of the fake API to a request. */
  apply: (req: Req) => unknown
  count: (method: string, pattern: RegExp) => number
}

const SERVER_NOW = '2026-12-02T10:00:00Z'

const questions = () =>
  [1, 2, 3].map((n) => ({
    question_id: 100 + n,
    position: n,
    statement: `Enunciado ${n}`,
    options: ['A', 'B', 'C'].map((letter, i) => ({ id: n * 10 + i + 1, content: `Opción ${n}${letter}` })),
    selected_option_id: null as number | null,
    is_flagged: false,
  }))

type Options = {
  status?: string
  limit?: number | null
  /** Seconds between `server_now` and the deadline once started. */
  deadlineIn?: number | null
  url?: string
  hostile?: boolean
  /** How many questions were saved (of the 3 asked). */
  generated?: number
  /** Return undefined for the default answer, a promise or an Error to change it. */
  handler?: (req: Req, server: Server) => unknown
  state?: unknown
}

function mount(options: Options = {}) {
  const deadline =
    options.deadlineIn === undefined || options.deadlineIn === null
      ? null
      : new Date(Date.parse(SERVER_NOW) + options.deadlineIn * 1000).toISOString()
  const status = options.status ?? 'in_progress'
  const server: Server = {
    practice: {
      id: 58,
      status,
      question_count: 3,
      generated_count: options.generated ?? 3,
      error_message: null,
      correction_mode: 'end',
      penalty_mode: 'standard',
      time_limit_seconds: options.limit === undefined ? null : options.limit,
      started_at: status === 'in_progress' ? SERVER_NOW : null,
      deadline_at: status === 'in_progress' ? deadline : null,
      server_now: SERVER_NOW,
      submit_reason: null,
      questions: questions().slice(0, options.generated ?? 3),
    },
    calls: [],
    count: (method, pattern) =>
      server.calls.filter((call) => call.method === method && pattern.test(call.path)).length,
    apply(req) {
      const { practice } = server
      const found = /\/questions\/(\d+)/.exec(req.path)
      const question = practice.questions.find((q) => q.question_id === Number(found?.[1]))

      if (req.method === 'GET' && req.path.endsWith('/review')) {
        return {
          id: 58,
          status: 'submitted',
          submit_reason: 'user',
          submitted_at: SERVER_NOW,
          penalty_mode: 'standard',
          option_count: 3,
          correct: 1,
          incorrect: 1,
          unanswered: 1,
          accuracy_percentage: 33.3,
          score: 1.7,
          questions: [],
        }
      }
      if (req.method === 'GET') {
        // Questions are shown only once the test is in progress.
        const shown = practice.status === 'in_progress' ? practice.questions : []

        return {
          ...practice,
          questions: options.hostile
            ? shown.map((q) => ({
                ...q,
                correct_option_id: 12,
                explanation: 'SECRETO-EXPLICACION',
                options: (q.options as Json[]).map((o) => ({ ...o, is_correct: true })),
              }))
            : shown,
        }
      }
      if (req.path.endsWith('/start')) {
        practice.status = 'in_progress'
        practice.started_at = SERVER_NOW
        practice.deadline_at = deadline

        return { id: 58, status: 'in_progress' }
      }
      if (req.path.endsWith('/submit')) {
        practice.status = 'submitted'

        return { id: 58, status: 'submitted' }
      }
      if (req.method === 'PUT' && question) {
        question.selected_option_id = req.body?.option_id as number | null

        return { question_id: question.question_id }
      }
      if (req.method === 'PATCH' && question) {
        question.is_flagged = req.body?.is_flagged as boolean

        return { question_id: question.question_id }
      }

      throw new Error(`unexpected call ${req.method} ${req.path}`)
    },
  }

  const api = (async (path: string, init: RequestInit = {}) => {
    const req: Req = {
      method: init.method ?? 'GET',
      path,
      body: typeof init.body === 'string' ? (JSON.parse(init.body) as Json) : undefined,
    }

    server.calls.push(req)

    const result = await options.handler?.(req, server)

    if (result instanceof Error) throw result

    // Nothing (or 'default') from the handler: the fake API answers as usual.
    return result === undefined || result === 'default' ? server.apply(req) : result
  }) as Api

  const [pathname, search = ''] = (options.url ?? '/tests/58').split('?')
  const router = createMemoryRouter(
    [
      { path: '/tests/:id', element: <PracticeScreen /> },
      { path: '/', element: <p>Inicio</p> },
    ],
    { initialEntries: [{ pathname, search: search ? `?${search}` : '', state: options.state }] },
  )
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(
    <QueryClientProvider client={queryClient}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )

  return { server, router, queryClient }
}

function deferred<T = unknown>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((ok) => {
    resolve = ok
  })

  return { promise, resolve }
}

const option = (name: string) => screen.getByRole('radio', { name }) as HTMLInputElement | HTMLButtonElement
const checked = (name: string) => option(name).getAttribute('aria-checked') === 'true'
const panel = () => screen.getByText(/contestadas ·/).textContent
const settle = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 20)) })

async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms)
    await vi.advanceTimersByTimeAsync(10)
  })
}

describe('Empezar', () => {
  const ready = { status: 'ready', limit: 2700 }

  test('a double click starts the test once, and then the first question appears', async () => {
    const { server } = mount(ready)
    const start = await screen.findByRole('button', { name: 'Empezar' })

    // Both clicks inside one act: React does not draw between them, so the
    // button is not disabled yet and only the guard stops the second one.
    act(() => {
      fireEvent.click(start)
      fireEvent.click(start)
    })

    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
    expect(server.count('POST', /\/start$/)).toBe(1)
  })

  test('a partial test starts with the questions there are', async () => {
    mount({ status: 'ready', generated: 2 })

    fireEvent.click(await screen.findByRole('button', { name: 'Empezar con las 2 que hay' }))
    expect(await screen.findByText('Pregunta 1 de 2')).toBeTruthy()
  })

  test('if the server says it was already started (409), it reads the test again and goes on', async () => {
    const { server } = mount({
      ...ready,
      handler: (req, s) => {
        if (req.path.endsWith('/start')) {
          s.apply(req) // somebody started it already
          return new ApiError(409, 'The test is not ready')
        }
      },
    })

    fireEvent.click(await screen.findByRole('button', { name: 'Empezar' }))

    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
    expect(server.count('POST', /\/start$/)).toBe(1)
  })

  test('a network failure says so and lets the user try again', async () => {
    let attempt = 0

    mount({
      ...ready,
      handler: (req) => {
        if (req.path.endsWith('/start') && attempt++ === 0) return new ApiError(0, 'No se puede conectar.')
        if (req.path.endsWith('/start')) return 'default'
      },
    })

    fireEvent.click(await screen.findByRole('button', { name: 'Empezar' }))

    expect((await screen.findByRole('alert')).textContent).toContain('No se ha podido empezar el test')
    fireEvent.click(screen.getByRole('button', { name: 'Empezar' }))
    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
  })
})

describe('Resolver: una pregunta', () => {
  test('shows the first question, its options and the panel', async () => {
    mount()

    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
    expect(screen.getByText('Pregunta 1 de 3')).toBeTruthy()
    expect(screen.getAllByRole('radio')).toHaveLength(3)
    expect(panel()).toBe('0 de 3 contestadas · 0 dudosas')
    expect(screen.getByRole('button', { name: /^Pregunta 1, actual, sin contestar/ })).toBeTruthy()
  })

  test('what the server already has is shown (reload): answers and doubts', async () => {
    // The server already has an answer and a doubt when the page is opened.
    mount({
      handler: (req, s) => {
        if (req.method === 'GET') {
          s.practice.questions[0].selected_option_id = 12
          s.practice.questions[1].is_flagged = true
        }
      },
    })

    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
    expect(checked('Opción 1B')).toBe(true)
    expect(panel()).toBe('1 de 3 contestadas · 1 dudosas')
  })

  test.each([
    ['?pregunta=3', 'Enunciado 3'],
    ['?pregunta=99', 'Enunciado 3'],
    ['?pregunta=abc', 'Enunciado 1'],
    ['?pregunta=0', 'Enunciado 1'],
    ['', 'Enunciado 1'],
  ])('the question comes from the address (%s)', async (search, statement) => {
    mount({ url: `/tests/58${search}` })

    expect(await screen.findByText(statement)).toBeTruthy()
  })

  test('going to the next question changes the address, so a reload comes back to it', async () => {
    const { router } = mount()

    await screen.findByText('Enunciado 1')
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }))

    expect(await screen.findByText('Enunciado 2')).toBeTruthy()
    expect(router.state.location.search).toBe('?pregunta=2')
    fireEvent.click(screen.getByRole('button', { name: 'Anterior' }))
    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
    // It replaces, it does not pile up history entries.
    expect(router.state.historyAction).toBe('REPLACE')
  })

  test('the panel jumps to a question', async () => {
    mount()
    await screen.findByText('Enunciado 1')

    fireEvent.click(screen.getByRole('button', { name: /^Pregunta 3,/ }))

    expect(await screen.findByText('Enunciado 3')).toBeTruthy()
  })

  test('a test with no questions says so instead of a blank page', async () => {
    mount({
      handler: (req, s) => {
        if (req.method === 'GET') s.practice.questions = []
      },
    })

    expect(await screen.findByText('Este test no tiene preguntas.')).toBeTruthy()
  })
})

describe('Resolver: guardar respuestas', () => {
  test('choosing an option shows it at once and saves it', async () => {
    const { server } = mount()

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1B'))

    expect(checked('Opción 1B')).toBe(true)
    await settle()
    expect(server.calls.filter((c) => c.method === 'PUT')).toEqual([
      { method: 'PUT', path: '/practices/58/questions/101/answer', body: { option_id: 12 } },
    ])
    expect(panel()).toBe('1 de 3 contestadas · 0 dudosas')
  })

  test('the first answer arriving after the second: B stays, B is what the server keeps', async () => {
    const first = deferred()
    const second = deferred()
    const gates = [first, second]
    let inFlight = 0
    let most = 0
    let puts = 0

    const { server } = mount({
      handler: async (req, s) => {
        if (req.method !== 'PUT') return undefined

        const gate = gates[puts++]

        inFlight += 1
        most = Math.max(most, inFlight)
        await gate.promise
        inFlight -= 1

        return s.apply(req)
      },
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    fireEvent.click(option('Opción 1B'))

    // The screen already shows B; only A has been sent.
    expect(checked('Opción 1B')).toBe(true)
    await settle()
    expect(puts).toBe(1)

    first.resolve(undefined) // the answer to A arrives after the choice of B
    await settle()
    expect(checked('Opción 1B')).toBe(true)
    expect(puts).toBe(2)

    second.resolve(undefined)
    await settle()

    expect(server.calls.filter((c) => c.method === 'PUT').map((c) => c.body?.option_id)).toEqual([11, 12])
    expect(server.practice.questions[0].selected_option_id).toBe(12)
    expect(checked('Opción 1B')).toBe(true)
    expect(most).toBe(1)
  })

  test('«Quitar respuesta» saves a blank', async () => {
    const { server } = mount()

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    await settle()
    fireEvent.click(screen.getByRole('button', { name: 'Quitar respuesta' }))
    await settle()

    expect(server.calls.filter((c) => c.method === 'PUT').map((c) => c.body)).toEqual([
      { option_id: 11 },
      { option_id: null },
    ])
    expect(panel()).toBe('0 de 3 contestadas · 0 dudosas')
  })

  test('if saving fails the answer goes back and the user is told; choosing again clears it', async () => {
    let fail = true

    const { server } = mount({
      handler: (req) => {
        if (req.method === 'PUT' && fail) return new ApiError(500, 'boom')
      },
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1B'))
    await settle()

    expect(checked('Opción 1B')).toBe(false)
    expect(screen.getByRole('alert').textContent).toContain('No se ha guardado tu respuesta en la pregunta 1')
    expect(panel()).toBe('0 de 3 contestadas · 0 dudosas')

    fail = false
    fireEvent.click(option('Opción 1B'))
    await settle()

    expect(screen.queryByRole('alert')).toBeNull()
    expect(checked('Opción 1B')).toBe(true)
    expect(server.practice.questions[0].selected_option_id).toBe(12)
  })

  test('«Marcar como dudosa» saves the doubt and the panel shows it', async () => {
    const { server } = mount()

    await screen.findByText('Enunciado 1')
    fireEvent.click(screen.getByRole('button', { name: 'Marcar como dudosa' }))
    await settle()

    expect(server.calls.filter((c) => c.method === 'PATCH')).toEqual([
      { method: 'PATCH', path: '/practices/58/questions/101', body: { is_flagged: true } },
    ])
    expect(panel()).toBe('0 de 3 contestadas · 1 dudosas')
    expect(screen.getByRole('button', { name: 'Quitar la duda' }).getAttribute('aria-pressed')).toBe('true')
  })

  test('a doubt that cannot be saved goes back and says so', async () => {
    mount({ handler: (req) => (req.method === 'PATCH' ? new ApiError(0, 'No se puede conectar.') : undefined) })

    await screen.findByText('Enunciado 1')
    fireEvent.click(screen.getByRole('button', { name: 'Marcar como dudosa' }))
    await settle()

    expect(screen.getByRole('alert').textContent).toContain('No se ha guardado la marca de duda en la pregunta 1')
    expect(panel()).toBe('0 de 3 contestadas · 0 dudosas')
  })

  test('a 409 reads the test again once and stops sending: no loop', async () => {
    const { server } = mount({
      handler: (req) => (req.method === 'PUT' ? new ApiError(409, 'The test is not in progress') : undefined),
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    await settle()
    // The test is still «in progress» for the server: the screen stays, and
    // nothing more is sent however much the user clicks.
    fireEvent.click(option('Opción 1B'))
    fireEvent.click(option('Opción 1C'))
    await settle()

    expect(server.count('PUT', /answer$/)).toBe(1)
    expect(server.count('GET', /\/practices\/58$/)).toBe(2) // the first read + one more
  })

  test('a 409 because the test was submitted moves the screen to «entregado»', async () => {
    mount({
      handler: (req, s) => {
        if (req.method === 'PUT') {
          s.practice.status = 'submitted'

          return new ApiError(409, 'The test is not in progress')
        }
      },
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))

    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
  })

  test('a 404 says the test does not exist, and does not ask again', async () => {
    const { server } = mount({
      handler: (req) => (req.method === 'PUT' ? new ApiError(404, 'Test not found') : undefined),
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))

    expect(await screen.findByText('Este test no existe.')).toBeTruthy()
    await settle()
    expect(server.count('GET', /\/practices\/58$/)).toBe(1)
  })
})

describe('Resolver: no solution before submitting', () => {
  test('the browser keeps no solution, not even a hidden one, when the server sends it', async () => {
    const { queryClient } = mount({ hostile: true })

    await screen.findByText('Enunciado 1')

    const state = JSON.stringify(queryClient.getQueryData(['practice', 58]))

    expect(state).not.toContain('SECRETO')
    expect(state).not.toContain('is_correct')
    expect(state).not.toContain('correct_option_id')
    expect(state).not.toContain('explanation')
    expect(document.body.innerHTML).not.toContain('SECRETO')
    expect(document.body.innerHTML).not.toContain('is_correct')
  })

  test('while the test is open the review (the only place with solutions) is never asked for', async () => {
    const { server, queryClient } = mount()

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    fireEvent.click(screen.getByRole('button', { name: 'Siguiente' }))
    await settle()

    expect(server.calls.filter((call) => call.path.endsWith('/review'))).toEqual([])
    expect(queryClient.getQueryState(['review-detail', 58])).toBeUndefined()
    expect(queryClient.getQueryState(['review', 58])).toBeUndefined()
  })

  test('after answering, still nothing: the answer from the server is not kept either', async () => {
    const { queryClient } = mount({ hostile: true })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    await settle()

    for (const [, data] of queryClient.getQueryCache().getAll().map((q) => [q.queryKey, q.state.data])) {
      expect(JSON.stringify(data) ?? '').not.toContain('SECRETO')
    }
  })
})

describe('Resolver: el reloj', () => {
  const timed = { limit: 600, deadlineIn: 120 }

  test('shows the time left from the server time and counts down', async () => {
    vi.useFakeTimers()
    // A computer whose clock is wrong by years changes nothing.
    vi.setSystemTime(new Date('1999-01-01T00:00:00Z'))
    mount(timed)

    await tick(0)
    expect(screen.getByRole('timer').textContent).toBe('02:00')

    await tick(30_000)
    expect(screen.getByRole('timer').textContent).toBe('01:30')
  })

  test('the clock has its own row, stuck to the top on a phone, outside the question card', async () => {
    mount(timed)

    await screen.findByText('Enunciado 1')

    const bar = screen.getByRole('timer').closest('div.sticky')!

    expect(bar).not.toBeNull()
    expect(bar.className).toContain('top-0')
    expect(bar.className).toContain('lg:static')
    // Not inside the card: a long statement scrolls and the clock stays.
    expect(screen.getByRole('timer').closest('[data-slot="card"]')).toBeNull()
  })

  test('the space of the clock does not change when it turns amber or red', async () => {
    vi.useFakeTimers()
    mount({ limit: 600, deadlineIn: 400 })

    await tick(0)

    const bar = screen.getByRole('timer').closest('div.sticky')!
    const normal = bar.className

    expect(bar.textContent).not.toContain('Poco tiempo')

    await tick(150_000) // 250 s left: amber, with a label
    expect(screen.getByRole('timer').closest('div.sticky')).toBe(bar)
    expect(bar.textContent).toContain('Poco tiempo')
    expect(bar.className).toBe(normal)

    await tick(200_000) // 50 s left: red
    expect(bar.textContent).toContain('Último minuto')
    expect(bar.className).toBe(normal)
    expect(bar.className).toContain('min-h-12')
  })

  test('a test with no limit has no clock', async () => {
    mount()

    await screen.findByText('Enunciado 1')
    expect(screen.queryByRole('timer')).toBeNull()
  })

  test('at zero it submits by itself, once, after the saves still in flight', async () => {
    vi.useFakeTimers()

    const gate = deferred()
    const order: string[] = []
    const { server } = mount({
      limit: 600,
      deadlineIn: 3,
      handler: async (req, s) => {
        if (req.method === 'PUT') {
          order.push('put-start')
          await gate.promise
          order.push('put-end')

          return s.apply(req)
        }
        if (req.path.endsWith('/submit')) order.push('submit')
      },
    })

    await tick(0)
    fireEvent.click(option('Opción 1A')) // a save in flight when the time ends
    await tick(5000)

    // Time is up, but the save has not answered: the submit waits for it.
    expect(screen.getByText(/Se ha acabado el tiempo/)).toBeTruthy()
    expect(server.count('POST', /\/submit$/)).toBe(0)

    gate.resolve(undefined)
    await tick(0)
    await tick(10_000)

    expect(order).toEqual(['put-start', 'put-end', 'submit'])
    expect(server.count('POST', /\/submit$/)).toBe(1)
  })

  test('if the network fails at zero it tries again until it gets through', async () => {
    vi.useFakeTimers()

    let attempts = 0
    const { server } = mount({
      limit: 600,
      deadlineIn: 2,
      handler: (req) => {
        if (req.path.endsWith('/submit') && attempts++ < 2) return new ApiError(0, 'No se puede conectar.')
        if (req.path.endsWith('/submit')) return 'default'
      },
    })

    await tick(0)
    await tick(4000) // the time ends
    expect(server.count('POST', /\/submit$/)).toBe(1)

    await tick(3000)
    expect(server.count('POST', /\/submit$/)).toBe(2)
    await tick(3000)
    expect(server.count('POST', /\/submit$/)).toBe(3)
    await tick(10_000)

    // It worked on the third: no more requests, and the screen moved on.
    expect(server.count('POST', /\/submit$/)).toBe(3)
    expect(screen.getByRole('heading', { name: 'Resultado' })).toBeTruthy()
  })

  test('if it never gets through it stops and offers to try again; it does not loop for ever', async () => {
    vi.useFakeTimers()

    const { server } = mount({
      limit: 600,
      deadlineIn: 1,
      handler: (req) => (req.path.endsWith('/submit') ? new ApiError(0, 'No se puede conectar.') : undefined),
    })

    await tick(0)
    await tick(2000)
    await tick(10 * 3000 + 1000)

    expect(server.count('POST', /\/submit$/)).toBe(10)
    // (The clock has its own alert region, so the text is what is looked for.)
    expect(screen.getByText(/No se ha podido entregar el test/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Reintentar la entrega' })).toBeTruthy()

    await tick(60_000)
    expect(server.count('POST', /\/submit$/)).toBe(10)
  })

  test('a 409 at zero reads the test again once and does not submit again', async () => {
    vi.useFakeTimers()

    const { server } = mount({
      limit: 600,
      deadlineIn: 1,
      handler: (req, s) => {
        if (req.path.endsWith('/submit')) {
          s.practice.status = 'submitted'

          return new ApiError(409, 'changed')
        }
      },
    })

    await tick(0)
    await tick(2000)
    await tick(20_000)

    expect(server.count('POST', /\/submit$/)).toBe(1)
    expect(screen.getByRole('heading', { name: 'Resultado' })).toBeTruthy()
  })

  test('a 404 at zero says the test does not exist', async () => {
    vi.useFakeTimers()

    mount({
      limit: 600,
      deadlineIn: 1,
      handler: (req) => (req.path.endsWith('/submit') ? new ApiError(404, 'Test not found') : undefined),
    })

    await tick(0)
    await tick(2000)

    expect(screen.getByText('Este test no existe.')).toBeTruthy()
  })
})

describe('Resolver: entregar', () => {
  test('the panel opens the dialog; the questions left blank are listed', async () => {
    mount()
    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    await settle()

    fireEvent.click(screen.getByRole('button', { name: 'Entregar' }))

    expect(await screen.findByText('¿Entregar el test?')).toBeTruthy()
    expect(screen.getByText('Sin contestar: 2')).toBeTruthy()
  })

  test('on the last question the card offers to review and submit', async () => {
    mount({ url: '/tests/58?pregunta=3' })

    fireEvent.click(await screen.findByRole('button', { name: 'Revisar y entregar' }))

    expect(await screen.findByText('¿Entregar el test?')).toBeTruthy()
  })

  test('«Seguir revisando» submits nothing', async () => {
    const { server } = mount()

    await screen.findByText('Enunciado 1')
    fireEvent.click(screen.getByRole('button', { name: 'Entregar' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Seguir revisando' }))
    await settle()

    expect(server.count('POST', /\/submit$/)).toBe(0)
  })

  test('confirming twice in a row submits once, after the pending saves', async () => {
    const gate = deferred()
    const order: string[] = []
    const { server } = mount({
      handler: async (req, s) => {
        if (req.method === 'PUT') {
          order.push('put-start')
          await gate.promise
          order.push('put-end')

          return s.apply(req)
        }
        if (req.path.endsWith('/submit')) order.push('submit')
      },
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(option('Opción 1A'))
    fireEvent.click(screen.getByRole('button', { name: 'Entregar' }))

    const confirm = await screen.findByRole('button', { name: 'Entregar test' })

    act(() => {
      fireEvent.click(confirm)
      fireEvent.click(confirm)
    })
    await settle()

    expect(screen.getByText('Entregando el test…')).toBeTruthy()
    expect(server.count('POST', /\/submit$/)).toBe(0) // waiting for the save

    gate.resolve(undefined)
    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
    expect(order).toEqual(['put-start', 'put-end', 'submit'])
    expect(server.count('POST', /\/submit$/)).toBe(1)
  })

  test('a failed submit is shown, with a way to try again that works', async () => {
    let attempts = 0

    mount({
      handler: (req) => {
        if (req.path.endsWith('/submit') && attempts++ === 0) return new ApiError(0, 'No se puede conectar.')
        if (req.path.endsWith('/submit')) return 'default'
      },
    })

    await screen.findByText('Enunciado 1')
    fireEvent.click(screen.getByRole('button', { name: 'Entregar' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Entregar test' }))

    expect((await screen.findByRole('alert')).textContent).toContain('No se ha podido entregar el test')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar la entrega' }))

    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
  })
})
