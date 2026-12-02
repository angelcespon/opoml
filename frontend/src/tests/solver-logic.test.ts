// The rules under the solving screen: the save queue, the submit with retries,
// the clock and what the browser keeps of a test.

import { describe, expect, test, vi } from 'vitest'

import { ApiError } from '@/lib/api'

import { remainingSeconds } from './clock'
import { questionIndex } from './practice-state'
import { readPractice } from './practice-parse'
import { SaveQueue } from './save-queue'
import { submitWithRetry } from './submit'

function deferred<T = void>() {
  let resolve!: (value: T) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<T>((ok, no) => {
    resolve = ok
    reject = no
  })

  return { promise, resolve, reject }
}

/** Lets pending promises run. */
const flush = () => new Promise((resolve) => setTimeout(resolve, 0))

describe('SaveQueue', () => {
  test('a second choice waits for the first request: the server hears them in order', async () => {
    const first = deferred()
    const second = deferred()
    const sent: (number | null)[] = []
    let inFlight = 0
    let most = 0
    const answers = [first, second]
    const queue = new SaveQueue<number | null>(async (_key, value) => {
      sent.push(value)
      inFlight += 1
      most = Math.max(most, inFlight)
      await answers[sent.length - 1].promise
      inFlight -= 1
    })

    queue.set(1, 10, null)
    queue.set(1, 20, null)
    await flush()

    // Only A has been sent; B waits, and the screen already shows B.
    expect(sent).toEqual([10])
    expect(queue.value(1, null)).toBe(20)

    // The answer to A arrives AFTER the user chose B: B is sent only now.
    first.resolve()
    await flush()
    expect(sent).toEqual([10, 20])

    second.resolve()
    await queue.settled()
    expect(queue.value(1, null)).toBe(20)
    expect(most).toBe(1)
  })

  test('choices made while one travels collapse into the last', async () => {
    const gate = deferred()
    const sent: (number | null)[] = []
    const queue = new SaveQueue<number | null>(async (_key, value) => {
      sent.push(value)
      if (sent.length === 1) await gate.promise
    })

    queue.set(1, 10, null)
    queue.set(1, 20, null)
    queue.set(1, 30, null)
    gate.resolve()
    await queue.settled()

    expect(sent).toEqual([10, 30])
  })

  test('going back to what the server has sends nothing extra', async () => {
    const gate = deferred()
    const sent: (number | null)[] = []
    const queue = new SaveQueue<number | null>(async (_key, value) => {
      sent.push(value)
      await gate.promise
    })

    queue.set(1, 10, null) // A travels
    queue.set(1, null, null) // the user takes it back
    gate.resolve()
    await queue.settled()

    // A was sent, then null to undo it: the server ends as the user sees it.
    expect(sent).toEqual([10, null])
  })

  test('different questions do not wait for each other', async () => {
    const gate = deferred()
    const sent: number[] = []
    const queue = new SaveQueue<number | null>(async (key) => {
      sent.push(key)
      await gate.promise
    })

    queue.set(1, 10, null)
    queue.set(2, 20, null)
    await flush()

    expect(sent).toEqual([1, 2])
    gate.resolve()
    await queue.settled()
  })

  test('a failure goes back to what the server has and marks the question until it is touched again', async () => {
    const errors: unknown[] = []
    let fail = true
    const queue = new SaveQueue<number | null>(
      async () => {
        if (fail) throw new ApiError(500, 'boom')
      },
      (_key, error) => errors.push(error),
    )

    queue.set(1, 10, null)
    await queue.settled()

    expect(queue.value(1, null)).toBeNull()
    expect(queue.failedKeys()).toEqual([1])
    expect(errors).toHaveLength(1)

    fail = false
    queue.set(1, 10, null)
    await queue.settled()

    expect(queue.failedKeys()).toEqual([])
    expect(queue.value(1, null)).toBe(10)
  })

  test('if the user chose something else while a request failed, that choice is sent next', async () => {
    const first = deferred()
    const sent: (number | null)[] = []
    const queue = new SaveQueue<number | null>(async (_key, value) => {
      sent.push(value)
      if (sent.length === 1) await first.promise
    })

    queue.set(1, 10, null)
    queue.set(1, 20, null)
    first.reject(new ApiError(0, 'no network'))
    await queue.settled()

    expect(sent).toEqual([10, 20])
    expect(queue.failedKeys()).toEqual([])
    expect(queue.value(1, null)).toBe(20)
  })

  test('halting stops everything: no retries, nothing new is sent', async () => {
    const sent: number[] = []
    const queue: SaveQueue<number | null> = new SaveQueue<number | null>(
      async (key) => {
        sent.push(key)
        throw new ApiError(409, 'The test is not in progress')
      },
      () => queue.halt(),
    )

    queue.set(1, 10, null)
    await queue.settled()
    queue.set(1, 20, null)
    queue.set(2, 30, null)
    await flush()

    expect(sent).toEqual([1])
  })

  test('settled waits for what is in flight, and is immediate when idle', async () => {
    const gate = deferred()
    const queue = new SaveQueue<number | null>(() => gate.promise)

    await queue.settled()
    queue.set(1, 10, null)

    let done = false

    void queue.settled().then(() => {
      done = true
    })
    await flush()
    expect(done).toBe(false)

    gate.resolve()
    await flush()
    expect(done).toBe(true)
  })

  test('tells its listeners when something changes', async () => {
    const queue = new SaveQueue<boolean>(async () => {})
    const listener = vi.fn()
    const before = queue.getVersion()

    queue.subscribe(listener)
    queue.set(1, true, false)
    await queue.settled()

    expect(listener).toHaveBeenCalled()
    expect(queue.getVersion()).toBeGreaterThan(before)
  })
})

describe('submitWithRetry', () => {
  const base = { attempts: 3, delayMs: 3000 }

  test('waits for the saves before asking the server', async () => {
    const log: string[] = []
    const outcome = await submitWithRetry({
      ...base,
      settle: async () => {
        log.push('settled')
      },
      send: async () => {
        log.push('sent')
      },
    })

    expect(outcome).toEqual({ kind: 'done' })
    expect(log).toEqual(['settled', 'sent'])
  })

  test('a network failure is tried again after the delay, then it works', async () => {
    const send = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(0, 'no network'))
      .mockRejectedValueOnce(new ApiError(503, 'busy'))
      .mockResolvedValueOnce({})
    const sleep = vi.fn().mockResolvedValue(undefined)

    const outcome = await submitWithRetry({ ...base, settle: async () => {}, send, sleep })

    expect(outcome).toEqual({ kind: 'done' })
    expect(send).toHaveBeenCalledTimes(3)
    expect(sleep).toHaveBeenCalledTimes(2)
    expect(sleep).toHaveBeenCalledWith(3000)
  })

  test('it gives up after the attempts it was given', async () => {
    const error = new ApiError(0, 'no network')
    const send = vi.fn().mockRejectedValue(error)
    const sleep = vi.fn().mockResolvedValue(undefined)

    const outcome = await submitWithRetry({ ...base, settle: async () => {}, send, sleep })

    expect(outcome).toEqual({ kind: 'failed', error })
    expect(send).toHaveBeenCalledTimes(3)
    expect(sleep).toHaveBeenCalledTimes(2) // no wait after the last one
  })

  test.each([
    [404, 'missing'],
    [409, 'changed'],
  ] as const)('a %i is final: it says %s and is not tried again', async (status, kind) => {
    const send = vi.fn().mockRejectedValue(new ApiError(status, 'x'))
    const sleep = vi.fn()

    const outcome = await submitWithRetry({ ...base, settle: async () => {}, send, sleep })

    expect(outcome).toEqual({ kind })
    expect(send).toHaveBeenCalledTimes(1)
    expect(sleep).not.toHaveBeenCalled()
  })

  test.each([[422], [400], [403]])('a %i is not retried either', async (status) => {
    const send = vi.fn().mockRejectedValue(new ApiError(status, 'x'))

    const outcome = await submitWithRetry({ ...base, settle: async () => {}, send })

    expect(outcome.kind).toBe('failed')
    expect(send).toHaveBeenCalledTimes(1)
  })

  test('an error that is not from the API is not retried', async () => {
    const send = vi.fn().mockRejectedValue(new TypeError('bug'))

    expect((await submitWithRetry({ ...base, settle: async () => {}, send })).kind).toBe('failed')
    expect(send).toHaveBeenCalledTimes(1)
  })
})

describe('remainingSeconds', () => {
  const SERVER = '2026-12-02T10:00:00Z'
  const DEADLINE = '2026-12-02T10:02:00Z'

  test('counts from the server time, adding only what passed in this browser', () => {
    expect(remainingSeconds(DEADLINE, SERVER, 5_000, 5_000)).toBe(120)
    expect(remainingSeconds(DEADLINE, SERVER, 5_000, 35_000)).toBe(90)
  })

  test('the clock of the user does not matter, only the time elapsed', () => {
    // The same 30 s elapsed, in a browser whose clock says 1999 or 2040.
    const in1999 = Date.UTC(1999, 0, 1)
    const in2040 = Date.UTC(2040, 0, 1)

    expect(remainingSeconds(DEADLINE, SERVER, in1999, in1999 + 30_000)).toBe(90)
    expect(remainingSeconds(DEADLINE, SERVER, in2040, in2040 + 30_000)).toBe(90)
  })

  test('is rounded up, and reaches zero and below', () => {
    expect(remainingSeconds(DEADLINE, SERVER, 0, 119_500)).toBe(1)
    expect(remainingSeconds(DEADLINE, SERVER, 0, 120_000)).toBe(0)
    expect(remainingSeconds(DEADLINE, SERVER, 0, 130_000)).toBe(-10)
  })

  test('no deadline, no countdown; unreadable dates, no countdown', () => {
    expect(remainingSeconds(null, SERVER, 0, 1)).toBeNull()
    expect(remainingSeconds('mañana', SERVER, 0, 1)).toBeNull()
    expect(remainingSeconds(DEADLINE, '', 0, 1)).toBeNull()
  })
})

describe('questionIndex (?pregunta=)', () => {
  test.each([
    ['3', 5, 2],
    ['1', 5, 0],
    ['5', 5, 4],
    ['99', 5, 4], // past the end: the last one
    [null, 5, 0],
    ['0', 5, 0],
    ['-2', 5, 0],
    ['abc', 5, 0],
    ['2.5', 5, 0],
    ['', 5, 0],
  ])('%j of %i is index %i', (param, total, expected) => {
    expect(questionIndex(param, total)).toBe(expected)
  })
})

describe('readPractice keeps no solution', () => {
  const raw = (extra: Record<string, unknown> = {}) => ({
    id: 58,
    status: 'in_progress',
    question_count: 2,
    generated_count: 2,
    error_message: null,
    correction_mode: 'end',
    penalty_mode: 'standard',
    time_limit_seconds: 600,
    started_at: '2026-12-02T10:00:00Z',
    deadline_at: '2026-12-02T10:10:00Z',
    server_now: '2026-12-02T10:00:05Z',
    submit_reason: null,
    questions: [
      {
        question_id: 7,
        position: 2,
        statement: 'Segunda',
        options: [{ id: 71, content: 'a', is_correct: true }],
        selected_option_id: null,
        is_flagged: false,
        correct_option_id: 71,
        explanation: 'SECRETO',
        sources: [{ quote: 'SECRETO' }],
      },
      {
        question_id: 6,
        position: 1,
        statement: 'Primera',
        options: [{ id: 61, content: 'b' }],
        selected_option_id: 61,
        is_flagged: true,
      },
    ],
    ...extra,
  })

  test('drops any field that is not on the list, at every level, even a hidden one', () => {
    const practice = readPractice(raw({ solution: 'SECRETO', answer_key: [1, 2] }))
    const text = JSON.stringify(practice)

    expect(practice).not.toBeNull()
    expect(text).not.toContain('SECRETO')
    expect(text).not.toContain('is_correct')
    expect(text).not.toContain('correct_option_id')
    expect(text).not.toContain('explanation')
    expect(text).not.toContain('sources')
    expect(text).not.toContain('answer_key')
  })

  test('keeps what the screen needs, in position order', () => {
    const practice = readPractice(raw())!

    expect(practice.questions.map((q) => q.position)).toEqual([1, 2])
    expect(practice.questions[0]).toEqual({
      question_id: 6,
      position: 1,
      statement: 'Primera',
      options: [{ id: 61, content: 'b' }],
      selected_option_id: 61,
      is_flagged: true,
    })
    expect(practice.deadline_at).toBe('2026-12-02T10:10:00Z')
  })

  test.each([
    ['null', null],
    ['a list', []],
    ['text', '<html></html>'],
    ['no questions list', { ...raw(), questions: undefined }],
    ['an unknown status', raw({ status: 'weird' })],
    ['a question with no statement', raw({ questions: [{ question_id: 1, position: 1, options: [], selected_option_id: null, is_flagged: false }] })],
    ['an option with no content', raw({ questions: [{ question_id: 1, position: 1, statement: 's', options: [{ id: 1 }], selected_option_id: null, is_flagged: false }] })],
    ['a flag that is not a boolean', raw({ questions: [{ question_id: 1, position: 1, statement: 's', options: [], selected_option_id: null, is_flagged: 'yes' }] })],
    ['a selection that is not a number', raw({ questions: [{ question_id: 1, position: 1, statement: 's', options: [], selected_option_id: 'x', is_flagged: false }] })],
  ])('%s is not a test', (_name, value) => {
    expect(readPractice(value)).toBeNull()
  })
})
