// Which screen a test is in, from what GET /practices/{id} says. A pure
// function so every case can be tested without the screen.

import type { Practice } from './types'

export type View =
  | { kind: 'generating'; done: number; total: number }
  // Every question asked for was saved.
  | { kind: 'ready'; done: number }
  // Some were saved, not all: the user decides what to do.
  | { kind: 'partial'; done: number; total: number }
  | { kind: 'failed' }
  // Later steps (solving, result) own these two.
  | { kind: 'in_progress' }
  | { kind: 'submitted' }

export function viewOf(practice: Practice): View {
  const done = practice.generated_count
  const total = practice.question_count

  switch (practice.status) {
    case 'generating':
      return { kind: 'generating', done, total }
    case 'ready':
      // «Ready» with no question cannot happen (with none the test fails),
      // but an empty test must never be offered to start.
      if (done === 0) return { kind: 'failed' }

      return done < total ? { kind: 'partial', done, total } : { kind: 'ready', done }
    case 'failed':
      return { kind: 'failed' }
    case 'in_progress':
      return { kind: 'in_progress' }
    case 'submitted':
      return { kind: 'submitted' }
  }
}

/** «45 minutos», «1 hora y 30 minutos»… */
export function describeLimit(seconds: number | null): string {
  if (seconds === null) return 'Sin límite de tiempo'

  const minutes = Math.ceil(seconds / 60)
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  const unit = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

  if (hours === 0) return unit(minutes, 'minuto', 'minutos')
  if (rest === 0) return unit(hours, 'hora', 'horas')

  return `${unit(hours, 'hora', 'horas')} y ${unit(rest, 'minuto', 'minutos')}`
}

/** The question in the address (?pregunta=3), kept inside the real range, so
 * reloading the page comes back to the same place. Anything else is the first. */
export function questionIndex(param: string | null, total: number): number {
  if (!/^[1-9]\d{0,5}$/.test(param ?? '')) return 0

  return Math.min(Number(param), total) - 1
}

/** How long to wait without progress before saying it is slow. */
export const STALL_MS = 90_000
