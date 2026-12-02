// Submitting a test: wait for what is still being saved, then ask the server.
//
// The server's submit is idempotent (a second one returns the stored result),
// so it is safe to repeat it after an answer that never came.

import { ApiError } from '@/lib/api'

export type SubmitOutcome =
  | { kind: 'done' }
  | { kind: 'missing' } // 404: no such test (for this user)
  | { kind: 'changed' } // 409: the test is not in the state we thought
  | { kind: 'failed'; error: unknown }

type Options = {
  /** Resolves when no answer is still being saved. */
  settle: () => Promise<void>
  send: () => Promise<unknown>
  /** How many times to try while the network fails. */
  attempts: number
  delayMs: number
  sleep?: (ms: number) => Promise<void>
}

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

/** A failure that may go away by itself: no answer, or a server error. */
const mayPass = (error: unknown) =>
  error instanceof ApiError && (error.status === 0 || error.status >= 500)

export async function submitWithRetry({
  settle,
  send,
  attempts,
  delayMs,
  sleep = wait,
}: Options): Promise<SubmitOutcome> {
  await settle()

  for (let attempt = 1; ; attempt += 1) {
    try {
      await send()

      return { kind: 'done' }
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) return { kind: 'missing' }
      // No loop: the state changed under us, the caller reads it again.
      if (error instanceof ApiError && error.status === 409) return { kind: 'changed' }
      if (!mayPass(error) || attempt >= attempts) return { kind: 'failed', error }

      await sleep(delayMs)
    }
  }
}
