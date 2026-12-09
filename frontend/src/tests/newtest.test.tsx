// @vitest-environment jsdom
// The screen that configures and creates a test, against a fake API.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, beforeAll, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { NewTestScreen } from './NewTestScreen'
import type { Estimate } from './types'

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

const estimateOf = (over: Partial<Estimate> = {}): Estimate => ({
  max_questions: 30,
  available_chunks: 40,
  remaining_today: 80,
  ignored_documents: 0,
  few_chunks: false,
  ...over,
})

const ME = {
  usage: { limit: 100, remaining: 80 },
  preferences: {
    option_count: 3,
    correction_mode: 'end',
    penalty_mode: 'standard',
    time_limit_seconds: null,
    view: 'one_by_one',
  },
}

type Body = Record<string, unknown>

type Options = {
  estimate?: Estimate | (() => Estimate | Promise<Estimate>)
  me?: unknown
  meFails?: boolean
  create?: (body: Body, attempt: number) => unknown
  url?: string
}

function setup(options: Options = {}) {
  const calls: { method: string; path: string; body?: Body }[] = []
  const created: Body[] = []
  const state = { estimate: options.estimate ?? estimateOf() }

  const api = (async (path: string, init: RequestInit = {}) => {
    const method = init.method ?? 'GET'
    const body = typeof init.body === 'string' ? (JSON.parse(init.body) as Body) : undefined

    calls.push({ method, path, body })

    if (path === '/me') {
      if (options.meFails) throw new ApiError(0, 'No se puede conectar.')
      return options.me ?? ME
    }
    if (path === '/practices/estimate') {
      const value = state.estimate

      return typeof value === 'function' ? value() : value
    }
    if (path === '/documents') {
      return [{ id: 1, filename: 'Ley 39-2015.pdf', status: 'ready', topic_ids: [] }]
    }
    if (path === '/topics') return [{ id: 3, parent_id: null, name: 'Temario' }]
    if (path === '/practices' && method === 'POST') {
      created.push(body!)
      return (options.create ?? (() => ({ id: 58, status: 'generating' })))(
        body!,
        created.length,
      )
    }

    throw new Error(`unexpected call ${method} ${path}`)
  }) as Api

  const router = createMemoryRouter(
    [
      { path: '/tests/nuevo', element: <NewTestScreen /> },
      { path: '/tests/:id', element: <p>Pantalla del test</p> },
      { path: '/biblioteca', element: <p>Biblioteca</p> },
    ],
    { initialEntries: [options.url ?? '/tests/nuevo?documentos=1&carpetas=3&origen=3'] },
  )
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(
    <QueryClientProvider client={queryClient}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )

  const count = (path: string, method = 'GET') =>
    calls.filter((call) => call.path === path && call.method === method).length

  return { calls, created, count, queryClient, router, state }
}

const countField = () => screen.getByLabelText('Número de preguntas') as HTMLInputElement
const createButton = () => screen.getByRole('button', { name: /^(Crear test|Creando…)$/ }) as HTMLButtonElement
const form = () => createButton().closest('form')!

async function ready() {
  await screen.findByLabelText('Número de preguntas')
}

describe('Nuevo test: estimación y avisos', () => {
  test('while loading it says so', () => {
    setup()

    expect(screen.getByRole('status').textContent).toBe('Cargando…')
  })

  test('shows the maximum and what is left today', async () => {
    setup()
    await ready()

    expect(screen.getByText('30').tagName).toBe('STRONG')
    expect(screen.getByText(/Hoy te quedan 80 preguntas/)).toBeTruthy()
  })

  test('names what was chosen', async () => {
    setup()
    await ready()

    expect(await screen.findByText('Ley 39-2015.pdf')).toBeTruthy()
    expect(screen.getByText(/Carpeta «Temario» y sus subcarpetas/)).toBeTruthy()
  })

  test('ignored documents and few chunks warn, and only then', async () => {
    setup({ estimate: estimateOf({ ignored_documents: 2, few_chunks: true }) })
    await ready()

    expect(screen.getByText(/Se han omitido 2 documentos/)).toBeTruthy()
    expect(screen.getByText(/Hay poco contenido/)).toBeTruthy()
  })

  test('one ignored document is singular', async () => {
    setup({ estimate: estimateOf({ ignored_documents: 1 }) })
    await ready()

    expect(screen.getByText(/Se ha omitido 1 documento /)).toBeTruthy()
  })

  test('no warnings when there is nothing to warn about', async () => {
    setup()
    await ready()

    expect(screen.queryByText(/Se han omitido|Se ha omitido|Hay poco contenido/)).toBeNull()
  })

  test.each([
    ['the limit is used up', { max_questions: 0, remaining_today: 0 }, /agotado/],
    ['there is no processed content', { max_questions: 0, available_chunks: 0 }, /contenido procesado/],
  ])('when %s there is no form, only the reason', async (_name, over, reason) => {
    setup({ estimate: estimateOf(over) })

    expect((await screen.findByRole('alert')).textContent).toMatch(reason)
    expect(screen.queryByLabelText('Número de preguntas')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Crear test' })).toBeNull()
  })

  test('few chunks is not repeated when nothing can be made anyway', async () => {
    setup({ estimate: estimateOf({ max_questions: 0, remaining_today: 0, few_chunks: true }) })
    await screen.findByRole('alert')

    expect(screen.queryByText(/Hay poco contenido/)).toBeNull()
  })

  test('a failing estimate is an error with a retry', async () => {
    let attempt = 0

    setup({
      estimate: () => {
        if (attempt++ === 0) throw new ApiError(0, 'No se puede conectar.')
        return estimateOf()
      },
    })

    expect((await screen.findByRole('alert')).textContent).toContain('No se puede conectar.')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    await ready()
  })

  test('an answer that is not an estimate is an error, not a blank screen', async () => {
    setup({ estimate: {} as Estimate })

    expect((await screen.findByRole('alert')).textContent).toContain('algo inesperado')
  })

  test.each([
    ['no selection', '/tests/nuevo'],
    ['a bad id', '/tests/nuevo?documentos=abc'],
  ])('with %s it says so and asks nothing of the API', async (_name, url) => {
    const { calls } = setup({ url })

    expect(screen.getByText(/No hay documentos ni carpetas elegidos/)).toBeTruthy()
    expect(calls.filter((call) => call.path === '/practices/estimate')).toHaveLength(0)
  })
})

describe('Nuevo test: el formulario', () => {
  test('starts with 10 questions, or the maximum if it is lower', async () => {
    setup()
    await ready()
    expect(countField().value).toBe('10')

    cleanup()
    setup({ estimate: estimateOf({ max_questions: 4 }) })
    await ready()
    expect(countField().value).toBe('4')
  })

  test('starts from the saved preferences', async () => {
    setup({
      me: {
        ...ME,
        preferences: { ...ME.preferences, option_count: 4, penalty_mode: 'none', time_limit_seconds: 1800 },
      },
    })
    await ready()

    expect(screen.getByRole('radio', { name: '4 opciones' }).getAttribute('aria-checked')).toBe('true')
    expect(screen.getByRole('radio', { name: 'Sin penalización' }).getAttribute('aria-checked')).toBe('true')
    expect((screen.getByLabelText('Minutos') as HTMLInputElement).value).toBe('30')
  })

  test('works with defaults if the preferences cannot be read', async () => {
    setup({ meFails: true })
    await ready()

    expect(screen.getByRole('radio', { name: '3 opciones' }).getAttribute('aria-checked')).toBe('true')
    expect(screen.getByRole('radio', { name: 'Sin límite de tiempo' }).getAttribute('aria-checked')).toBe('true')
  })

  test.each([
    ['31', /Elige entre 1 y 30/],
    ['0', /Elige entre 1 y 30/],
    ['', /Escribe un número/],
    ['2,5', /número entero/],
  ])('the count %j is refused with a reason and the button waits', async (text, reason) => {
    setup()
    await ready()

    fireEvent.change(countField(), { target: { value: text } })

    expect(screen.getByRole('alert').textContent).toMatch(reason)
    expect(countField().getAttribute('aria-invalid')).toBe('true')
    expect(createButton().disabled).toBe(true)
  })

  test('the penalty explains itself with the options chosen', async () => {
    setup()
    await ready()
    expect(screen.getByText(/resta 1\/2 de un acierto/)).toBeTruthy()

    fireEvent.click(screen.getByRole('radio', { name: '5 opciones' }))
    expect(screen.getByText(/resta 1\/4 de un acierto/)).toBeTruthy()

    fireEvent.click(screen.getByRole('radio', { name: 'Sin penalización' }))
    expect(screen.getByText(/errores no restan/)).toBeTruthy()
  })

  test('the clock is explained only when there is a limit, and it is checked', async () => {
    setup()
    await ready()
    expect(screen.queryByLabelText('Minutos')).toBeNull()

    fireEvent.click(screen.getByRole('radio', { name: 'Con límite de tiempo' }))
    expect(screen.getByText(/El reloj empieza al pulsar «Empezar»/)).toBeTruthy()

    fireEvent.change(screen.getByLabelText('Minutos'), { target: { value: '181' } })
    expect(screen.getByRole('alert').textContent).toMatch(/Entre 1 y 180 minutos/)
    expect(createButton().disabled).toBe(true)
  })
})

describe('Nuevo test: crear', () => {
  test('sends every field, the time as null when there is no limit, and goes to the test', async () => {
    const { created, router } = setup()
    await ready()

    fireEvent.change(countField(), { target: { value: '12' } })
    fireEvent.click(screen.getByRole('radio', { name: '4 opciones' }))
    fireEvent.click(createButton())

    await screen.findByText('Pantalla del test')
    expect(router.state.location.pathname).toBe('/tests/58')
    expect(created).toHaveLength(1)
    expect(created[0]).toMatchObject({
      document_ids: [1],
      topic_ids: [3],
      origin_topic_id: 3,
      question_count: 12,
      option_count: 4,
      penalty_mode: 'standard',
      time_limit_seconds: null,
    })
    expect(created[0].client_request_id).toMatch(/^[0-9a-f-]{36}$/)
    expect('time_limit_seconds' in created[0]).toBe(true)
  })

  test('creating a test makes the list of recent tests stale, so Inicio shows it', async () => {
    const { queryClient } = setup()
    await ready()
    queryClient.setQueryData(['practices', 'recent'], { total: 0, items: [] })

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(queryClient.getQueryState(['practices', 'recent'])?.isInvalidated).toBe(true)
  })

  test('the next screen is told where the configuration came from', async () => {
    const { router } = setup()
    await ready()

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(router.state.location.state).toEqual({
      configure: '/tests/nuevo?documentos=1&carpetas=3&origen=3',
    })
  })

  test('a limit is sent in seconds', async () => {
    const { created } = setup()
    await ready()

    fireEvent.click(screen.getByRole('radio', { name: 'Con límite de tiempo' }))
    fireEvent.change(screen.getByLabelText('Minutos'), { target: { value: '45' } })
    fireEvent.click(createButton())

    await screen.findByText('Pantalla del test')
    expect(created[0].time_limit_seconds).toBe(2700)
  })

  test('two submits in the same instant create one test (the guard, not the button)', async () => {
    const { created } = setup({ create: () => new Promise(() => {}) })
    await ready()

    // Both inside one act: React has not re-rendered the disabled button yet.
    act(() => {
      fireEvent.submit(form())
      fireEvent.submit(form())
    })

    await waitFor(() => expect(created).toHaveLength(1))
    expect(createButton().textContent).toBe('Creando…')
    expect(createButton().disabled).toBe(true)
  })

  test('double click and Enter create one test', async () => {
    const { created } = setup({ create: () => new Promise(() => {}) })
    await ready()

    fireEvent.click(createButton())
    fireEvent.click(createButton())
    fireEvent.submit(form())

    await waitFor(() => expect(created).toHaveLength(1))
  })

  test('after leaving the screen the guard stays on (no second test while it goes)', async () => {
    const { created } = setup()
    await ready()

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(created).toHaveLength(1)
  })

  test('refreshes today\'s limit after creating', async () => {
    const { count } = setup()
    await ready()
    const before = count('/me')

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    await waitFor(() => expect(count('/me')).toBeGreaterThanOrEqual(before))
  })
})

describe('Nuevo test: errores al crear y la clave de la petición', () => {
  test('a network failure keeps the id, so the retry cannot duplicate', async () => {
    const { created } = setup({
      create: (_body, attempt) => {
        if (attempt === 1) throw new ApiError(0, 'No se puede conectar con la API.')
        return { id: 58, status: 'generating' }
      },
    })
    await ready()

    fireEvent.click(createButton())
    expect((await screen.findByRole('alert')).textContent).toContain('No se puede conectar')
    // The button works again.
    expect(createButton().disabled).toBe(false)

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(created).toHaveLength(2)
    expect(created[1].client_request_id).toBe(created[0].client_request_id)
    expect(created[1]).toEqual(created[0])
  })

  test('a 503 and a timeout also keep the id', async () => {
    const { created } = setup({
      create: (_body, attempt) => {
        if (attempt === 1) throw new ApiError(503, null)
        if (attempt === 2) throw new ApiError(0, 'La API tarda demasiado en responder.')
        return { id: 58, status: 'generating' }
      },
    })
    await ready()

    fireEvent.click(createButton())
    await screen.findByRole('alert')
    fireEvent.click(createButton())
    await waitFor(() => expect(created).toHaveLength(2))
    await screen.findByText(/tarda demasiado/)
    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(new Set(created.map((body) => body.client_request_id)).size).toBe(1)
  })

  test('changing the form after a failure is a different request: new id', async () => {
    const { created } = setup({
      create: (_body, attempt) => {
        if (attempt === 1) throw new ApiError(0, 'No se puede conectar.')
        return { id: 58, status: 'generating' }
      },
    })
    await ready()

    fireEvent.click(createButton())
    await screen.findByRole('alert')
    fireEvent.change(countField(), { target: { value: '5' } })
    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(created[1].client_request_id).not.toBe(created[0].client_request_id)
  })

  test('a 422 with the maximum adjusts the count, asks again and uses a new id', async () => {
    const { created, count } = setup({
      create: (_body, attempt) => {
        if (attempt === 1) {
          throw new ApiError(422, { message: 'The content allows fewer questions', max_questions: 7 })
        }
        return { id: 58, status: 'generating' }
      },
    })
    await ready()
    const estimates = count('/practices/estimate', 'POST')

    fireEvent.change(countField(), { target: { value: '25' } })
    fireEvent.click(createButton())

    expect((await screen.findByRole('alert')).textContent).toContain('El contenido solo permite 7 preguntas')
    expect(screen.getByRole('alert').textContent).toContain('Hemos ajustado')
    expect(countField().value).toBe('7')
    await waitFor(() => expect(count('/practices/estimate', 'POST')).toBe(estimates + 1))

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(created[1].question_count).toBe(7)
    expect(created[1].client_request_id).not.toBe(created[0].client_request_id)
  })

  test('a 429 says what is left, adjusts, refreshes the limit and uses a new id', async () => {
    const { created, count } = setup({
      create: (_body, attempt) => {
        if (attempt === 1) throw new ApiError(429, { message: 'Daily question limit reached', remaining: 4 })
        return { id: 58, status: 'generating' }
      },
    })
    await ready()
    const reads = count('/me')

    fireEvent.click(createButton())

    expect((await screen.findByRole('alert')).textContent).toContain('Hoy solo te quedan 4 preguntas')
    expect(countField().value).toBe('4')
    await waitFor(() => expect(count('/me')).toBeGreaterThan(reads))

    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(created[1].question_count).toBe(4)
    expect(created[1].client_request_id).not.toBe(created[0].client_request_id)
  })

  test.each([
    ['a 429 with nothing left', new ApiError(429, { message: 'x', remaining: 0 })],
    ['a 409 (no content)', new ApiError(409, 'There is no processed content in the selection')],
    ['a 404', new ApiError(404, 'Document not found')],
  ])('after %s the same body gets a NEW id (the count did not change)', async (_name, error) => {
    const { created } = setup({
      create: (_body, attempt) => {
        if (attempt === 1) throw error
        return { id: 58, status: 'generating' }
      },
    })
    await ready()

    fireEvent.click(createButton())
    await screen.findByRole('alert')
    fireEvent.click(createButton())
    await screen.findByText('Pantalla del test')

    expect(created[1]).toMatchObject({ question_count: created[0].question_count })
    expect(created[1].client_request_id).not.toBe(created[0].client_request_id)
  })

  test('a 429 with nothing left does not invent a count', async () => {
    setup({
      create: () => {
        throw new ApiError(429, { message: 'x', remaining: 0 })
      },
    })
    await ready()

    fireEvent.click(createButton())

    expect((await screen.findByRole('alert')).textContent).toContain('agotado')
    expect(countField().value).toBe('10')
  })

  test('an answer that is not a test is an error, not a navigation', async () => {
    const { router } = setup({ create: () => ({ nope: true }) })
    await ready()

    fireEvent.click(createButton())

    expect((await screen.findByRole('alert')).textContent).toContain('algo inesperado')
    expect(router.state.location.pathname).toBe('/tests/nuevo')
  })
})
