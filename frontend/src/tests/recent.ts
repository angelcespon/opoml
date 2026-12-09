// How a test of the list is described.

import type { HistoryItem } from './types'

const number = new Intl.NumberFormat('es-ES', { maximumFractionDigits: 2 })

export type Tone = 'normal' | 'working' | 'problem'

/** The status of a test in words, and how to colour it. */
export function describeItem(item: HistoryItem): { label: string; tone: Tone } {
  const done = item.question_count
  const asked = item.requested_question_count

  switch (item.status) {
    case 'generating':
      return { label: `Generando… ${done} de ${asked}`, tone: 'working' }
    case 'failed':
      return { label: 'No se pudo generar', tone: 'problem' }
    case 'ready':
      return done < asked
        ? { label: `Parcial: ${done} de ${asked} preguntas`, tone: 'normal' }
        : { label: `Listo · ${done} ${done === 1 ? 'pregunta' : 'preguntas'}`, tone: 'normal' }
    case 'in_progress':
      return { label: 'En curso', tone: 'normal' }
    case 'submitted': {
      const timeout = item.submit_reason === 'timeout' ? ' · tiempo agotado' : ''

      return item.score === null
        ? { label: `Entregado${timeout}`, tone: 'normal' }
        : { label: `Entregado · nota ${number.format(item.score)}${timeout}`, tone: 'normal' }
    }
  }
}

/** «Ley 39-2015, Ley 40-2015», or a fallback if the documents are gone. */
export function describeDocuments(names: string[]): string {
  return names.length === 0 ? 'Test sin documentos' : names.join(', ')
}

const when = new Intl.DateTimeFormat('es-ES', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
})

export function describeDate(iso: string): string {
  const date = new Date(iso)

  return Number.isNaN(date.getTime()) ? '' : when.format(date)
}
