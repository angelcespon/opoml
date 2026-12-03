// @vitest-environment jsdom
// The review of a submitted test: its questions with the solution, and the
// filters. The solution is only ever asked for after the test is submitted.

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter } from 'react-router'
import { RouterProvider } from 'react-router/dom'
import { afterEach, describe, expect, test } from 'vitest'

import { ApiError, type Api } from '@/lib/api'
import { ApiContext } from '@/lib/api-context'

import { ReviewScreen } from './ReviewScreen'
import { applyFilter, countFor, parseFilter } from './review'
import { readReviewQuestions } from './review-parse'
import type { ReviewQuestion } from './types'

afterEach(cleanup)

const question = (over: Record<string, unknown> = {}) => ({
  question_id: 1,
  position: 1,
  statement: 'Enunciado 1',
  options: [
    { id: 11, content: 'Opción 1A' },
    { id: 12, content: 'Opción 1B' },
    { id: 13, content: 'Opción 1C' },
  ],
  selected_option_id: 12,
  correct_option_id: 12,
  is_correct: true,
  is_flagged: false,
  explanation: 'Explicación 1',
  sources: [{ document_name: 'Ley 39-2015.pdf', page_numbers: [4, 5], quote: 'Cita 1' }],
  ...over,
})

const QUESTIONS = [
  question(),
  question({
    question_id: 2,
    position: 2,
    statement: 'Enunciado 2',
    options: [{ id: 21, content: 'Opción 2A' }, { id: 22, content: 'Opción 2B' }],
    selected_option_id: 21,
    correct_option_id: 22,
    is_correct: false,
    explanation: 'Explicación 2',
    sources: [],
  }),
  question({
    question_id: 3,
    position: 3,
    statement: 'Enunciado 3',
    options: [{ id: 31, content: 'Opción 3A' }, { id: 33, content: 'Opción 3C' }],
    selected_option_id: null,
    correct_option_id: 33,
    is_correct: null,
    is_flagged: true,
    explanation: 'Explicación 3',
    sources: [],
  }),
]

const reviewOf = (questions: unknown[] = QUESTIONS, over: Record<string, unknown> = {}) => ({
  id: 58,
  status: 'submitted',
  submit_reason: 'user',
  submitted_at: '2026-12-02T10:30:00Z',
  penalty_mode: 'standard',
  option_count: 3,
  correct: 1,
  incorrect: 1,
  unanswered: 1,
  accuracy_percentage: 33.3,
  score: 1.7,
  questions,
  ...over,
})

describe('readReviewQuestions', () => {
  test('keeps what the review shows and nothing else', () => {
    const questions = readReviewQuestions(
      reviewOf([question({ secret_field: 'EXTRA', options: [{ id: 12, content: 'x', is_correct: true, hidden: 'EXTRA' }] })]),
    )

    expect(questions).toHaveLength(1)
    expect(JSON.stringify(questions)).not.toContain('EXTRA')
    expect(questions![0].correct_option_id).toBe(12)
  })

  test('a review of a test that is not submitted is never read', () => {
    expect(readReviewQuestions(reviewOf(QUESTIONS, { status: 'in_progress' }))).toBeNull()
  })

  test('keeps the position order', () => {
    const questions = readReviewQuestions(reviewOf([QUESTIONS[2], QUESTIONS[0], QUESTIONS[1]]))

    expect(questions!.map((q) => q.position)).toEqual([1, 2, 3])
  })

  test.each([
    ['null', null],
    ['a list', []],
    ['no questions', { status: 'submitted' }],
    ['no explanation', reviewOf([question({ explanation: undefined })])],
    ['a correct option that is not among those shown', reviewOf([question({ correct_option_id: 99 })])],
    ['a verdict that is not true, false or null', reviewOf([question({ is_correct: 'yes' })])],
    ['a flag that is not a boolean', reviewOf([question({ is_flagged: 1 })])],
    ['a source with no quote', reviewOf([question({ sources: [{ document_name: 'a', page_numbers: [1] }] })])],
    ['a source with a page that is not a number', reviewOf([question({ sources: [{ document_name: 'a', page_numbers: ['1'], quote: 'q' }] })])],
    ['an option with no content', reviewOf([question({ options: [{ id: 12 }] })])],
    ['a selection that is not a number', reviewOf([question({ selected_option_id: 'x' })])],
  ])('%s is not a review', (_name, value) => {
    expect(readReviewQuestions(value)).toBeNull()
  })
})

describe('the filters', () => {
  const questions = readReviewQuestions(reviewOf())!

  test.each([
    ['todas', [1, 2, 3]],
    ['falladas', [2]], // wrong: a blank one is not wrong
    ['en-blanco', [3]],
    ['dudosas', [3]],
  ] as const)('%s', (filter, positions) => {
    expect(applyFilter(questions, filter).map((q: ReviewQuestion) => q.position)).toEqual(positions)
    expect(countFor(questions, filter)).toBe(positions.length)
  })

  test.each([
    ['falladas', 'falladas'],
    ['en-blanco', 'en-blanco'],
    ['dudosas', 'dudosas'],
    ['todas', 'todas'],
    [null, 'todas'],
    ['', 'todas'],
    ['hackeado', 'todas'],
    ['FALLADAS', 'todas'],
  ])('?filtro=%s is %s', (param, expected) => {
    expect(parseFilter(param)).toBe(expected)
  })
})

function mount(answer: (attempt: number) => unknown, url = '/tests/58/revision') {
  const calls: string[] = []
  let attempt = 0
  const api = (async (path: string) => {
    calls.push(path)

    const result = await answer(attempt++)

    if (result instanceof Error) throw result

    return result
  }) as Api
  const router = createMemoryRouter(
    [
      { path: '/tests/:id/revision', element: <ReviewScreen /> },
      { path: '/tests/:id', element: <p>Resultado</p> },
      { path: '/', element: <p>Inicio</p> },
    ],
    { initialEntries: [url] },
  )

  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ApiContext.Provider value={api}>
        <RouterProvider router={router} />
      </ApiContext.Provider>
    </QueryClientProvider>,
  )

  return { calls, router }
}

const positions = () =>
  screen.queryAllByText(/^Pregunta \d+$/).map((node) => node.textContent)

describe('Revisión', () => {
  test('says it is loading', () => {
    mount(() => new Promise(() => {}))

    expect(screen.getByRole('status').textContent).toBe('Cargando la revisión…')
  })

  test('shows every question with the answer, the right one, the explanation and the source', async () => {
    const { calls } = mount(() => reviewOf())

    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
    expect(calls).toEqual(['/practices/58/review'])
    expect(positions()).toEqual(['Pregunta 1', 'Pregunta 2', 'Pregunta 3'])
    expect(screen.getByText('Explicación 1')).toBeTruthy()
    expect(screen.getByText(/Cita 1/)).toBeTruthy()
    expect(screen.getByText(/Ley 39-2015\.pdf · páginas 4, 5/)).toBeTruthy()
    expect(screen.getByText('Correcta')).toBeTruthy()
    expect(screen.getByText('Incorrecta')).toBeTruthy()
    expect(screen.getByText('Sin contestar')).toBeTruthy()
    // The wrong one points at the right answer too.
    expect(screen.getByText('Respuesta correcta (la tuya)')).toBeTruthy()
    expect(screen.getByText('Tu respuesta')).toBeTruthy()
  })

  test('says which questions were marked as doubtful', async () => {
    mount(() => reviewOf())

    await screen.findByText('Enunciado 1')

    const notes = screen.getAllByText('Marcaste esta pregunta como dudosa.')

    expect(notes).toHaveLength(1)
    // Inside the card of question 3, the doubtful one.
    expect(within(notes[0].closest('[data-slot="card"]') as HTMLElement).getByText('Pregunta 3')).toBeTruthy()
  })

  test('the filters show their counts and keep only what they say', async () => {
    mount(() => reviewOf())
    await screen.findByText('Enunciado 1')

    const group = screen.getByRole('group', { name: 'Filtrar preguntas' })

    expect(within(group).getAllByRole('button').map((b) => b.textContent)).toEqual([
      'Todas (3)',
      'Falladas (1)',
      'En blanco (1)',
      'Dudosas (1)',
    ])

    fireEvent.click(screen.getByRole('button', { name: 'Falladas (1)' }))
    expect(positions()).toEqual(['Pregunta 2'])
    expect(screen.getByRole('button', { name: 'Falladas (1)' }).getAttribute('aria-pressed')).toBe('true')

    fireEvent.click(screen.getByRole('button', { name: 'En blanco (1)' }))
    expect(positions()).toEqual(['Pregunta 3'])

    fireEvent.click(screen.getByRole('button', { name: 'Todas (3)' }))
    expect(positions()).toHaveLength(3)
  })

  test('the filter is in the address, and replaces: it does not pile up history', async () => {
    const { router } = mount(() => reviewOf())

    await screen.findByText('Enunciado 1')
    fireEvent.click(screen.getByRole('button', { name: 'Dudosas (1)' }))

    expect(router.state.location.search).toBe('?filtro=dudosas')
    expect(router.state.historyAction).toBe('REPLACE')
    fireEvent.click(screen.getByRole('button', { name: 'Todas (3)' }))
    expect(router.state.location.search).toBe('')
  })

  test('a filter in the address is applied on opening; a wrong one is «todas»', async () => {
    mount(() => reviewOf(), '/tests/58/revision?filtro=falladas')
    expect(await screen.findByText('Enunciado 2')).toBeTruthy()
    expect(positions()).toEqual(['Pregunta 2'])
    cleanup()

    mount(() => reviewOf(), '/tests/58/revision?filtro=otra-cosa')
    await screen.findByText('Enunciado 1')
    expect(positions()).toHaveLength(3)
  })

  test.each([
    ['falladas', 'No has fallado ninguna pregunta.'],
    ['en-blanco', 'No dejaste ninguna pregunta en blanco.'],
    ['dudosas', 'No marcaste ninguna pregunta como dudosa.'],
  ])('a filter with nothing says so (%s)', async (filter, text) => {
    mount(() => reviewOf([question()]), `/tests/58/revision?filtro=${filter}`)

    expect(await screen.findByText(text)).toBeTruthy()
  })

  test('a test with no questions says so', async () => {
    mount(() => reviewOf([]))

    expect(await screen.findByText('Este test no tiene preguntas.')).toBeTruthy()
  })

  test('there is a way back to the result, at least 44 px high', async () => {
    mount(() => reviewOf())
    await screen.findByText('Enunciado 1')

    const back = screen.getByRole('link', { name: 'Volver al resultado' })

    expect(back.getAttribute('href')).toBe('/tests/58')
    expect(back.className).toContain('min-h-11')
  })

  test('a test not submitted yet (409) shows no question and sends to the test', async () => {
    mount(() => new ApiError(409, 'The test has not been submitted'))

    expect(await screen.findByText(/Todavía no has entregado este test/)).toBeTruthy()
    expect(screen.queryByText(/Explicación/)).toBeNull()
    expect(screen.getByRole('link', { name: 'Ir al test' }).getAttribute('href')).toBe('/tests/58')
  })

  test('a 404 says the test does not exist, with no retry', async () => {
    mount(() => new ApiError(404, 'Test not found'))

    expect(await screen.findByText('Este test no existe.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Reintentar' })).toBeNull()
  })

  test('a failure is an error with a retry that works', async () => {
    mount((attempt) => (attempt === 0 ? new ApiError(0, 'No se puede conectar.') : reviewOf()))

    expect((await screen.findByRole('alert')).textContent).toContain('No se ha podido cargar la revisión')
    fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }))
    expect(await screen.findByText('Enunciado 1')).toBeTruthy()
  })

  test('an answer that is not a review is an error, not a blank screen', async () => {
    mount(() => ({ nope: true }))

    expect((await screen.findByRole('alert')).textContent).toContain('algo inesperado')
  })

  test.each(['abc', '0', '-1', '1.5', '99999999999'])('a bad id (%s) does not even ask the API', (id) => {
    const { calls } = mount(() => reviewOf(), `/tests/${id}/revision`)

    expect(screen.getByText('Este test no existe.')).toBeTruthy()
    expect(calls).toHaveLength(0)
  })
})
