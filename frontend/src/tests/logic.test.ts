import { describe, expect, test } from 'vitest'

import { ApiError } from '@/lib/api'

import { describeFailure } from './errors'
import {
  blockedReason,
  buildBody,
  defaultCount,
  initialSettings,
  parseCount,
  parseMinutes,
  penaltyHint,
} from './form'
import { newRequestId, RequestIds } from './request-id'
import { parseSelection, selectionKey, selectionPath } from './selection'
import type { Estimate } from './types'

const params = (query: string) => new URLSearchParams(query)

describe('the selection in the URL', () => {
  test('reads documents, folders and the origin', () => {
    expect(parseSelection(params('documentos=1,2&carpetas=3&origen=3'))).toEqual({
      documentIds: [1, 2],
      topicIds: [3],
      originTopicId: 3,
    })
  })

  test('documents alone or folders alone are enough', () => {
    expect(parseSelection(params('documentos=5'))?.topicIds).toEqual([])
    expect(parseSelection(params('carpetas=5'))?.documentIds).toEqual([])
  })

  test('repeated ids count once', () => {
    expect(parseSelection(params('documentos=2,2,1'))?.documentIds).toEqual([2, 1])
  })

  test.each([
    ['nothing', ''],
    ['empty lists', 'documentos=&carpetas='],
    ['a word', 'documentos=uno'],
    ['zero', 'documentos=0'],
    ['negative', 'documentos=-1'],
    ['a decimal', 'documentos=1.5'],
    ['a hole', 'documentos=1,,2'],
    ['too large', 'documentos=12345678901'],
    ['a bad origin', 'documentos=1&origen=x'],
  ])('refuses %s', (_name, query) => {
    expect(parseSelection(params(query))).toBeNull()
  })

  test('refuses more than 100 ids of one kind (the API would)', () => {
    const many = Array.from({ length: 101 }, (_, i) => i + 1).join(',')

    expect(parseSelection(params(`documentos=${many}`))).toBeNull()
  })

  test('the path can be read back', () => {
    const selection = { documentIds: [4, 9], topicIds: [2], originTopicId: 2 }

    expect(parseSelection(new URL(selectionPath(selection), 'http://x').searchParams)).toEqual(
      selection,
    )
  })

  test('the query key does not depend on the order', () => {
    const a = { documentIds: [2, 1], topicIds: [], originTopicId: null }
    const b = { documentIds: [1, 2], topicIds: [], originTopicId: 9 }

    expect(selectionKey(a)).toBe(selectionKey(b))
  })
})

describe('the form', () => {
  test('starts from the saved preferences', () => {
    expect(
      initialSettings({
        option_count: 5,
        correction_mode: 'end',
        penalty_mode: 'none',
        time_limit_seconds: 2700,
        view: 'one_by_one',
      }),
    ).toEqual({ optionCount: 5, penalty: 'none', limited: true, minutes: '45' })
  })

  test('without preferences: 3 options, standard penalty, no limit', () => {
    expect(initialSettings(undefined)).toMatchObject({
      optionCount: 3,
      penalty: 'standard',
      limited: false,
    })
  })

  test('a custom penalty is shown as the standard one, like the server does', () => {
    expect(
      initialSettings({
        option_count: 3,
        correction_mode: 'end',
        penalty_mode: 'custom',
        time_limit_seconds: null,
        view: 'one_by_one',
      }).penalty,
    ).toBe('standard')
  })

  test('a saved limit that is not whole minutes rounds up, within 1 to 180', () => {
    const minutes = (seconds: number) =>
      initialSettings({
        option_count: 3,
        correction_mode: 'end',
        penalty_mode: 'standard',
        time_limit_seconds: seconds,
        view: 'one_by_one',
      }).minutes

    expect(minutes(90)).toBe('2')
    expect(minutes(1)).toBe('1')
    expect(minutes(10800)).toBe('180')
  })

  test('asks for 10 questions, or fewer if that is all there is', () => {
    expect(defaultCount(50)).toBe(10)
    expect(defaultCount(4)).toBe(4)
  })

  test.each([
    ['1', 10, true],
    ['10', 10, true],
    [' 7 ', 10, true],
    ['0', 10, false],
    ['11', 10, false],
    ['', 10, false],
    ['1.5', 10, false],
    ['-3', 10, false],
    ['diez', 10, false],
    ['1e1', 10, false],
  ])('the count %j with a maximum of %i is ok: %s', (text, max, ok) => {
    expect(parseCount(text, max).ok).toBe(ok)
  })

  test('the minutes go from 1 to 180', () => {
    expect(parseMinutes('1').ok).toBe(true)
    expect(parseMinutes('180').ok).toBe(true)
    expect(parseMinutes('0').ok).toBe(false)
    expect(parseMinutes('181').ok).toBe(false)
    expect(parseMinutes('45,5').ok).toBe(false)
  })

  test('the penalty says what an error costs with n options', () => {
    expect(penaltyHint(3)).toContain('1/2')
    expect(penaltyHint(4)).toContain('1/3')
    expect(penaltyHint(5)).toContain('1/4')
  })

  const selection = { documentIds: [1], topicIds: [], originTopicId: null }
  const settings = { optionCount: 4 as const, penalty: 'none' as const, limited: true, minutes: '30' }

  test('the body has every field, the time in seconds', () => {
    expect(buildBody(selection, { count: 12, settings, minutes: 30 }, 'id-1')).toEqual({
      document_ids: [1],
      topic_ids: [],
      question_count: 12,
      option_count: 4,
      penalty_mode: 'none',
      time_limit_seconds: 1800,
      client_request_id: 'id-1',
    })
  })

  test('"no limit" is an explicit null, never left out', () => {
    const body = buildBody(
      selection,
      { count: 1, settings: { ...settings, limited: false }, minutes: null },
      'id',
    )

    expect('time_limit_seconds' in body).toBe(true)
    expect(body.time_limit_seconds).toBeNull()
  })

  test('the origin folder is sent only when there is one', () => {
    const none = buildBody(selection, { count: 1, settings, minutes: 30 }, 'i')
    const some = buildBody(
      { ...selection, originTopicId: 7 },
      { count: 1, settings, minutes: 30 },
      'i',
    )

    expect('origin_topic_id' in none).toBe(false)
    expect(some.origin_topic_id).toBe(7)
  })

  const estimate = (over: Partial<Estimate>): Estimate => ({
    max_questions: 5,
    available_chunks: 20,
    remaining_today: 50,
    ignored_documents: 0,
    few_chunks: false,
    ...over,
  })

  test('nothing is blocked while some question can be made', () => {
    expect(blockedReason(estimate({}))).toBeNull()
  })

  test('the reason for a zero maximum is told apart', () => {
    expect(blockedReason(estimate({ max_questions: 0, remaining_today: 0 }))).toContain('agotado')
    expect(blockedReason(estimate({ max_questions: 0, available_chunks: 0 }))).toContain(
      'procesado',
    )
    expect(blockedReason(estimate({ max_questions: 0 }))).toContain('ninguna pregunta')
  })
})

describe('the request id', () => {
  test('is a version 4 UUID, with and without crypto.randomUUID', () => {
    const v4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

    expect(newRequestId()).toMatch(v4)

    const real = crypto.randomUUID

    // @ts-expect-error: simulating an insecure page (plain http)
    crypto.randomUUID = undefined
    try {
      const ids = new Set(Array.from({ length: 50 }, newRequestId))

      expect(ids.size).toBe(50)
      for (const id of ids) expect(id).toMatch(v4)
    } finally {
      crypto.randomUUID = real
    }
  })

  test('the same request keeps its id; another body gets a new one', () => {
    const ids = new RequestIds()
    const first = ids.idFor('{"n":1}')

    expect(ids.idFor('{"n":1}')).toBe(first)
    expect(ids.idFor('{"n":2}')).not.toBe(first)
  })

  test.each([
    [400], [404], [409], [422], [429],
  ])('after a %i the next try gets a new id', (status) => {
    const ids = new RequestIds()
    const first = ids.idFor('body')

    ids.answered(status)
    expect(ids.idFor('body')).not.toBe(first)
  })

  test.each([[0], [500], [502], [503]])(
    'after status %i (no answer, or the server failed) the id is kept',
    (status) => {
      const ids = new RequestIds()
      const first = ids.idFor('body')

      ids.answered(status)
      expect(ids.idFor('body')).toBe(first)
    },
  )
})

describe('what the user is told', () => {
  test('a 422 with the maximum says how many fit', () => {
    const failure = describeFailure(
      new ApiError(422, { message: 'The content allows fewer questions', max_questions: 7 }),
    )

    expect(failure).toMatchObject({ kind: 'too-many', max: 7 })
    expect(failure.message).toContain('7 preguntas')
  })

  test('singular and zero are told properly', () => {
    expect(
      describeFailure(new ApiError(422, { max_questions: 1 })).message,
    ).toContain('1 pregunta.')
    expect(describeFailure(new ApiError(429, { remaining: 1 })).message).toContain('queda 1 pregunta')
    expect(describeFailure(new ApiError(429, { remaining: 0 })).message).toContain('agotado')
  })

  test('a 429 with what is left says it', () => {
    const failure = describeFailure(new ApiError(429, { message: 'x', remaining: 12 }))

    expect(failure).toMatchObject({ kind: 'limit', remaining: 12 })
    expect(failure.message).toContain('12 preguntas')
  })

  test.each([
    ['no data', new ApiError(422, null)],
    ['a list (a validation error)', new ApiError(422, [{ msg: 'bad' }])],
    ['a wrong type', new ApiError(429, { remaining: 'many' })],
    ['a negative', new ApiError(429, { remaining: -1 })],
  ])('a 4xx with %s is a plain message', (_name, error) => {
    expect(describeFailure(error).kind).toBe('other')
  })

  test('known 409 and 404 texts come in Spanish', () => {
    expect(
      describeFailure(new ApiError(409, 'There is no processed content in the selection')).message,
    ).toContain('contenido procesado')
    expect(describeFailure(new ApiError(409, 'The document is not ready yet')).message).toContain(
      'procesando',
    )
    expect(describeFailure(new ApiError(404, 'Document not found')).message).toContain('Ya no existe')
  })

  test('a network failure keeps the message it already has', () => {
    expect(describeFailure(new ApiError(0, 'No se puede conectar con la API.')).message).toBe(
      'No se puede conectar con la API.',
    )
  })

  test('our own Spanish messages are kept even when they have no accents', () => {
    for (const status of [0, 200]) {
      expect(
        describeFailure(new ApiError(status, 'La API ha respondido algo inesperado.')).message,
      ).toBe('La API ha respondido algo inesperado.')
    }
  })

  test('anything else is generic', () => {
    expect(describeFailure(new Error('boom')).kind).toBe('other')
  })
})
