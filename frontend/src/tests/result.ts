// How a result is told.

import { penaltyHint } from './form'
import type { Result } from './types'

const oneDecimal = new Intl.NumberFormat('es-ES', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
})

/** «6,0»: the mark out of 10 (it can be negative with a penalty). */
export function formatScore(score: number): string {
  // «-0,0» would be confusing.
  return oneDecimal.format(Object.is(score, -0) || Math.abs(score) < 0.05 ? 0 : score)
}

export function formatPercentage(value: number): string {
  return `${oneDecimal.format(value)} %`
}

export function describeReason(reason: Result['submit_reason']): string {
  return reason === 'timeout' ? 'Se acabó el tiempo y el test se entregó solo.' : 'Entregaste el test tú.'
}

/** What the mark means, so that it can be checked by hand. */
export function describeMark(result: Result): string {
  if (result.penalty_mode === 'none') return 'Sin penalización: los errores no restan.'

  return penaltyHint(result.option_count)
}

export function totalOf(result: Result): number {
  return result.correct + result.incorrect + result.unanswered
}
