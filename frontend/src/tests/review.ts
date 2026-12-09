// The filters of the review: all, wrong, blank, doubtful.

import type { ReviewQuestion } from './types'

export const FILTERS = ['todas', 'falladas', 'en-blanco', 'dudosas'] as const

export type Filter = (typeof FILTERS)[number]

export const FILTER_LABELS: Record<Filter, string> = {
  todas: 'Todas',
  falladas: 'Falladas',
  'en-blanco': 'En blanco',
  dudosas: 'Dudosas',
}

/** ?filtro=falladas, and «todas» for anything else. */
export function parseFilter(param: string | null): Filter {
  return FILTERS.find((filter) => filter === param) ?? 'todas'
}

const MATCHES: Record<Filter, (question: ReviewQuestion) => boolean> = {
  todas: () => true,
  falladas: (question) => question.is_correct === false,
  'en-blanco': (question) => question.selected_option_id === null,
  dudosas: (question) => question.is_flagged,
}

export function applyFilter(questions: ReviewQuestion[], filter: Filter): ReviewQuestion[] {
  return questions.filter(MATCHES[filter])
}

export function countFor(questions: ReviewQuestion[], filter: Filter): number {
  return applyFilter(questions, filter).length
}

export const EMPTY_TEXT: Record<Filter, string> = {
  todas: 'Este test no tiene preguntas.',
  falladas: 'No has fallado ninguna pregunta.',
  'en-blanco': 'No dejaste ninguna pregunta en blanco.',
  dudosas: 'No marcaste ninguna pregunta como dudosa.',
}
