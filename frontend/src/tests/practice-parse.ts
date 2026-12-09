// Reads GET /practices/{id} into a Practice, field by field. Anything not
// listed here is dropped on purpose: before a test is submitted the browser
// must hold no solution, not even a hidden one, so the state is built from a
// list of allowed fields instead of keeping whatever the server sent.

import type { Practice, Question } from './types'

const STATUSES = ['generating', 'ready', 'in_progress', 'submitted', 'failed']

type Raw = Record<string, unknown>

const isObject = (value: unknown): value is Raw =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const text = (value: unknown): string | null => (typeof value === 'string' ? value : null)

const whole = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) ? value : null

function readQuestion(value: unknown): Question | null {
  if (!isObject(value) || !Array.isArray(value.options)) return null

  const id = whole(value.question_id)
  const position = whole(value.position)
  const statement = text(value.statement)
  const selected = value.selected_option_id === null ? null : whole(value.selected_option_id)
  const options: Question['options'] = []

  if (id === null || position === null || statement === null) return null
  if (typeof value.is_flagged !== 'boolean') return null
  if (value.selected_option_id !== null && selected === null) return null

  for (const option of value.options) {
    if (!isObject(option)) return null

    const optionId = whole(option.id)
    const content = text(option.content)

    if (optionId === null || content === null) return null
    options.push({ id: optionId, content })
  }

  return {
    question_id: id,
    position,
    statement,
    options,
    selected_option_id: selected,
    is_flagged: value.is_flagged,
  }
}

export function readPractice(value: unknown): Practice | null {
  if (!isObject(value) || !Array.isArray(value.questions)) return null

  const id = whole(value.id)
  const status = text(value.status)

  if (id === null || status === null || !STATUSES.includes(status)) return null

  const asked = whole(value.question_count)
  const generated = whole(value.generated_count)

  if (asked === null || generated === null) return null

  const questions: Question[] = []

  for (const raw of value.questions) {
    const question = readQuestion(raw)

    if (!question) return null
    questions.push(question)
  }

  return {
    id,
    status: status as Practice['status'],
    question_count: asked,
    generated_count: generated,
    error_message: text(value.error_message),
    correction_mode: text(value.correction_mode) ?? 'end',
    penalty_mode: text(value.penalty_mode) ?? 'standard',
    time_limit_seconds: whole(value.time_limit_seconds),
    started_at: text(value.started_at),
    deadline_at: text(value.deadline_at),
    server_now: text(value.server_now) ?? '',
    submit_reason: text(value.submit_reason),
    questions: questions.sort((a, b) => a.position - b.position),
  }
}
