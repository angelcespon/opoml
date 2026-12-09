// What the user is told when estimating or creating a test fails. The two
// refusals that carry data (422 and 429) say how to fix the request.

import { ApiError } from '@/lib/api'
import { describeError } from '@/library/errors'

export type Failure =
  | { kind: 'too-many'; message: string; max: number }
  | { kind: 'limit'; message: string; remaining: number }
  | { kind: 'other'; message: string }

function number(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : null
}

const KNOWN: [RegExp, string][] = [
  [/no processed content/i, 'Lo que has elegido aún no tiene contenido procesado.'],
  [/not ready yet/i, 'Alguno de los documentos todavía se está procesando.'],
  [/already used with different data/i, 'La petición ha cambiado. Inténtalo de nuevo.'],
  [/document not found|folder not found/i, 'Ya no existe alguno de los documentos o carpetas elegidos.'],
]

export function describeFailure(error: unknown): Failure {
  if (error instanceof ApiError && typeof error.detail === 'object' && error.detail) {
    const detail = error.detail as Record<string, unknown>

    if (error.status === 422 && number(detail.max_questions) !== null) {
      const max = number(detail.max_questions)!

      return {
        kind: 'too-many',
        max,
        message:
          max === 0
            ? 'El contenido elegido no permite generar preguntas ahora.'
            : `El contenido solo permite ${max} ${max === 1 ? 'pregunta' : 'preguntas'}.`,
      }
    }

    if (error.status === 429 && number(detail.remaining) !== null) {
      const remaining = number(detail.remaining)!

      return {
        kind: 'limit',
        remaining,
        message:
          remaining === 0
            ? 'Hoy has agotado tu límite de preguntas. Mañana tendrás más.'
            : `Hoy solo te ${remaining === 1 ? 'queda 1 pregunta' : `quedan ${remaining} preguntas`}.`,
      }
    }
  }

  if (error instanceof ApiError && typeof error.detail === 'string') {
    const found = KNOWN.find(([pattern]) => pattern.test(error.detail as string))

    if (found) return { kind: 'other', message: found[1] }
  }

  return { kind: 'other', message: describeError(error) }
}
