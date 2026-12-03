// Reads GET /practices/{id}/review into the result, field by field. Only the
// summary is kept here: the questions (with their solutions) are another
// screen's business.

import type { Result } from './types'

type Raw = Record<string, unknown>

const whole = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null

const finite = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) ? value : null

export function readResult(value: unknown): Result | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null

  const raw = value as Raw
  const id = whole(raw.id)
  const correct = whole(raw.correct)
  const incorrect = whole(raw.incorrect)
  const unanswered = whole(raw.unanswered)
  const options = whole(raw.option_count)
  const accuracy = finite(raw.accuracy_percentage)
  const score = finite(raw.score)

  if (id === null || correct === null || incorrect === null || unanswered === null) return null
  if (options === null || accuracy === null || score === null) return null
  if (raw.status !== 'submitted') return null
  if (raw.submit_reason !== 'user' && raw.submit_reason !== 'timeout') return null
  if (typeof raw.submitted_at !== 'string' || typeof raw.penalty_mode !== 'string') return null

  return {
    id,
    submit_reason: raw.submit_reason,
    submitted_at: raw.submitted_at,
    penalty_mode: raw.penalty_mode,
    option_count: options,
    correct,
    incorrect,
    unanswered,
    accuracy_percentage: accuracy,
    score,
  }
}
