// @vitest-environment jsdom
// The result of a submitted test, and how a test whose time ran out opens.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, describe, expect, test, vi } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { PracticeScreen } from './PracticeScreen'
import { readResult } from './result-parse'
import { describeMark, formatPercentage, formatScore, totalOf } from './result'
import type { Result } from './types'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const reviewOf = (over: Record<string, unknown> = {}) => ({
  id: 58,
  status: 'submitted',
  submit_reason: 'user',
  submitted_at: '2026-12-02T10:30:00Z',
  penalty_mode: 'standard',
  option_count: 3,
  correct: 21,
  incorrect: 6,
  unanswered: 3,
  accuracy_percentage: 70,
  score: 6,
  questions: [],
  ...over,
})

const practiceOf = (over: Record<string, unknown> = {}) => ({
  id: 58,
  status: 'submitted',
  question_count: 30,
  generated_count: 30,
  error_message: null,
  correction_mode: 'end',
  penalty_mode: 'standard',
  time_limit_seconds: 1800,
  started_at: '2026-12-02T10:00:00Z',
  deadline_at: '2026-12-02T10:30:00Z',
  server_now: '2026-12-02T11:00:00Z',
  submit_reason: 'timeout',
  questions: [],
  ...over,
})

describe('how a result is told', () => {
  test.each([
    [6, '6,0'],
    [7.25, '7,3'],
    [10, '10,0'],
    [0, '0,0'],
    [-0.3, '-0,3'],
    [-0.01, '0,0'], // never «-0,0»
    [-0, '0,0'],
  ])('a mark of %f reads %s', (score, text) => {
    expect(formatScore(score)).toBe(text)
  })

  test('the percentage and the total', () => {
    expect(formatPercentage(70)).toBe('70,0 %')
    expect(totalOf({ correct: 21, incorrect: 6, unanswered: 3 } as Result)).toBe(30)
  })

  test('says how the mark is made, from the penalty and the options', () => {
    expect(describeMark({ penalty_mode: 'standard', option_count: 3 } as Result)).toContain('1/2')
    expect(describeMark({ penalty_mode: 'standard', option_count: 5 } as Result)).toContain('1/4')
    expect(describeMark({ penalty_mode: 'none', option_count: 4 } as Result)).toContain('Sin penalización')
  })
})

describe('readResult', () => {
  test('keeps the summary and nothing else, not even the questions with their solutions', () => {
    const result = readResult(
      reviewOf({
        questions: [{ question_id: 1, correct_option_id: 3, explanation: 'SECRETO', sources: [] }],
        extra: 'SECRETO',
      }),
    )

    expect(result).toEqual({
      id: 58,
      submit_reason: 'user',
      submitted_at: '2026-12-02T10:30:00Z',
      penalty_mode: 'standard',
      option_count: 3,
      correct: 21,
      incorrect: 6,
      unanswered: 3,
      accuracy_percentage: 70,
      score: 6,
    })
    expect(JSON.stringify(result)).not.toContain('SECRETO')
  })

  test.each([
    ['null', null],
    ['a list', []],
    ['text', 'x'],
    ['a test not submitted', reviewOf({ status: 'in_progress' })],
    ['an unknown reason', reviewOf({ submit_reason: 'magic' })],
    ['no reason', reviewOf({ submit_reason: null })],
    ['negative counts', reviewOf({ correct: -1 })],
    ['fractional counts', reviewOf({ incorrect: 1.5 })],
    ['a mark that is not a number', reviewOf({ score: '6' })],
    ['a mark that is not finite', reviewOf({ score: Number.POSITIVE_INFINITY })],
    ['no date', reviewOf({ submitted_at: undefined })],
  ])('%s is not a result', (_name, value) => {
    expect(readResult(value)).toBeNull()
  })

  test('a negative mark is allowed (a penalty can take it below zero)', () => {
    expect(readResult(reviewOf({ score: -1.5 }))?.score).toBe(-1.5)
  })
})

type Handler = (path: string, attempt: number) => unknown

function mount(handler: Handler, url = '/tests/58') {
  const calls: { method: string; path: string }[] = []
  const attempts = new Map<string, number>()
  const api = (async (path: string, init: RequestInit = {}) => {
    calls.push({ method: init.method ?? 'GET', path })

    const attempt = (attempts.get(path) ?? 0) + 1

    attempts.set(path, attempt)

    const result = await handler(path, attempt)

    if (result instanceof Error) throw result

    return result
  }) as Api
  const router = createMemoryRouter([
    { path: '/tests/:id', element: <PracticeScreen /> },
    { path: '/', element: <p>Inicio</p> },
  ], { initialEntries: [url] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })

  render(
    <QueryClientProvider client={queryClient}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )

  const count = (pattern: RegExp) => calls.filter((call) => pattern.test(call.path)).length

  return { calls, count, queryClient }
}

const served = (review: unknown, practice: unknown = practiceOf()): Handler => (path) =>
  path.endsWith('/review') ? review : practice

describe('Resultado', () => {
  test('shows the mark, the counts, the percentage and how it was made', async () => {
    mount(served(reviewOf({ submit_reason: 'user' })))

    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
    expect(screen.getByText('6,0')).toBeTruthy()
    expect(screen.getByText('Nota (sobre 10)')).toBeTruthy()
    expect(screen.getByText('Aciertos').nextElementSibling?.textContent).toBe('21')
    expect(screen.getByText('Errores').nextElementSibling?.textContent).toBe('6')
    expect(screen.getByText('En blanco').nextElementSibling?.textContent).toBe('3')
    expect(screen.getByText('70,0 %').tagName).toBe('STRONG')
    expect(screen.getByText(/de las\s+30 preguntas/)).toBeTruthy()
    expect(screen.getByText(/Cada error resta 1\/2/)).toBeTruthy()
    expect(screen.getByText('Entregaste el test tú.')).toBeTruthy()
    expect(screen.queryByText(/Se acabó el tiempo/)).toBeNull()
  })

  test('without penalty it says the errors do not subtract', async () => {
    mount(served(reviewOf({ penalty_mode: 'none', score: 7 })))

    expect(await screen.findByText(/Sin penalización: los errores no restan/)).toBeTruthy()
  })

  test('has a link to the review and ways out', async () => {
    mount(served(reviewOf()))
    await screen.findByRole('heading', { name: 'Resultado' })

    expect(screen.getByRole('link', { name: 'Revisar las respuestas' }).getAttribute('href')).toBe('/tests/58/revision')
    expect(screen.getByRole('link', { name: 'Ir a Inicio' }).getAttribute('href')).toBe('/')
    expect(screen.getByRole('link', { name: 'Ir a la biblioteca' }).getAttribute('href')).toBe('/biblioteca')
    for (const link of screen.getAllByRole('link')) expect(link.className).toContain('min-h-11')
  })

  test('says it is loading', () => {
    mount(() => new Promise(() => {}))

    expect(screen.getByRole('status').textContent).toBe('Cargando…')
  })

  test('a test whose time ran out while the user was away opens in the result', async () => {
    // The server already says «submitted» (it works that out when it reads),
    // and grades it when the review is asked for.
    const { count, calls } = mount(
      served(reviewOf({ submit_reason: 'timeout', score: 4.5, correct: 15, incorrect: 6, unanswered: 9 })),
    )

    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
    expect(screen.getByText('Se acabó el tiempo y el test se entregó solo.')).toBeTruthy()
    expect(screen.getByText('4,5')).toBeTruthy()
    // It went straight to the result: no questions, no answers, no submit.
    expect(count(/\/review$/)).toBe(1)
    expect(calls.filter((call) => call.method !== 'GET')).toEqual([])
    expect(screen.queryByRole('radio')).toBeNull()
    expect(screen.queryByRole('timer')).toBeNull()
  })

  test('the result is read once: it never changes, so it is not asked again by itself', async () => {
    vi.useFakeTimers()

    const { count } = mount(served(reviewOf()))

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10)
    })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(120_000)
    })

    expect(screen.getByRole('heading', { name: 'Resultado' })).toBeTruthy()
    expect(count(/\/review$/)).toBe(1)
  })

  test('a 404 says the test does not exist', async () => {
    mount((path) => (path.endsWith('/review') ? new ApiError(404, 'Test not found') : practiceOf()))

    expect(await screen.findByText('Este test no existe.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull()
  })

  test('a failure is an error with a retry that works', async () => {
    mount((path, attempt) =>
      path.endsWith('/review')
        ? attempt === 1
          ? new ApiError(0, 'No se puede conectar.')
          : reviewOf()
        : practiceOf(),
    )

    expect((await screen.findByRole('alert')).textContent).toContain('No se ha podido cargar el resultado')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
  })

  test('a 409 (not submitted yet) is an error with a retry, not a blank screen', async () => {
    mount((path, attempt) =>
      path.endsWith('/review')
        ? attempt === 1
          ? new ApiError(409, 'The test has not been submitted')
          : reviewOf()
        : practiceOf(),
    )

    expect((await screen.findByRole('alert')).textContent).toContain('No se ha podido cargar el resultado')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByRole('heading', { name: 'Resultado' })).toBeTruthy()
  })

  test('an answer that is not a result is an error', async () => {
    mount(served({ nope: true }))

    expect((await screen.findByRole('alert')).textContent).toContain('algo inesperado')
  })

  test('the review, with its solutions, never stays in the state: only the summary', async () => {
    const { queryClient } = mount(
      served(reviewOf({ questions: [{ question_id: 1, correct_option_id: 3, explanation: 'SECRETO' }] })),
    )

    await screen.findByRole('heading', { name: 'Resultado' })

    expect(JSON.stringify(queryClient.getQueryData(['review', 58]))).not.toContain('SECRETO')
    expect(document.body.innerHTML).not.toContain('SECRETO')
  })
})
