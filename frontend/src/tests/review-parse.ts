// Reads the questions of GET /practices/{id}/review, field by field. This is
// the only place where the browser keeps a solution, and the server only sends
// it for a submitted test.

import type { ReviewQuestion, ReviewSource } from './types'

type Raw = Record<string, unknown>

const isObject = (value: unknown): value is Raw =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const whole = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) ? value : null

function readSource(value: unknown): ReviewSource | null {
  if (!isObject(value) || !Array.isArray(value.page_numbers)) return null
  if (typeof value.document_name !== 'string' || typeof value.quote !== 'string') return null

  const pages = value.page_numbers.map(whole)

  if (pages.some((page) => page === null)) return null

  return {
    document_name: value.document_name,
    page_numbers: pages as number[],
    quote: value.quote,
  }
}

function readQuestion(value: unknown): ReviewQuestion | null {
  if (!isObject(value) || !Array.isArray(value.options) || !Array.isArray(value.sources)) return null

  const id = whole(value.question_id)
  const position = whole(value.position)
  const correct = whole(value.correct_option_id)
  const selected = value.selected_option_id === null ? null : whole(value.selected_option_id)

  if (id === null || position === null || correct === null) return null
  if (typeof value.statement !== 'string' || typeof value.explanation !== 'string') return null
  if (typeof value.is_flagged !== 'boolean') return null
  if (value.selected_option_id !== null && selected === null) return null
  if (value.is_correct !== null && typeof value.is_correct !== 'boolean') return null

  const options: ReviewQuestion['options'] = []

  for (const option of value.options) {
    if (!isObject(option)) return null

    const optionId = whole(option.id)

    if (optionId === null || typeof option.content !== 'string') return null
    options.push({ id: optionId, content: option.content })
  }

  const sources: ReviewSource[] = []

  for (const raw of value.sources) {
    const source = readSource(raw)

    if (!source) return null
    sources.push(source)
  }

  // The correct option must be one of those shown: a review that points at an
  // option that is not there cannot be drawn.
  if (!options.some((option) => option.id === correct)) return null

  return {
    question_id: id,
    position,
    statement: value.statement,
    options,
    selected_option_id: selected,
    correct_option_id: correct,
    is_correct: value.is_correct,
    is_flagged: value.is_flagged,
    explanation: value.explanation,
    sources,
  }
}

export function readReviewQuestions(value: unknown): ReviewQuestion[] | null {
  if (!isObject(value) || !Array.isArray(value.questions)) return null
  if (value.status !== 'submitted') return null

  const questions: ReviewQuestion[] = []

  for (const raw of value.questions) {
    const question = readQuestion(raw)

    if (!question) return null
    questions.push(question)
  }

  return questions.sort((a, b) => a.position - b.position)
}
