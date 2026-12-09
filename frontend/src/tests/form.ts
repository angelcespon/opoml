// The rules of the configuration form, apart from the screen so they can be
// tested one by one.

import type { Preferences } from '@/lib/me'

import type { CreateBody, Estimate, Selection } from './types'

/** Asked by default, if the content allows it. */
export const DEFAULT_COUNT = 10
/** 3 hours: the API's limit of 10 800 s. */
export const MAX_MINUTES = 180

export type OptionCount = 3 | 4 | 5
export type Penalty = 'none' | 'standard'

export type Settings = {
  optionCount: OptionCount
  penalty: Penalty
  limited: boolean
  minutes: string
}

/** The user's saved preferences, or sensible defaults. */
export function initialSettings(preferences?: Preferences): Settings {
  const count = preferences?.option_count
  const seconds = preferences?.time_limit_seconds ?? null

  return {
    optionCount: count === 4 || count === 5 ? count : 3,
    // «custom» does not exist yet in the web (the server treats it as standard).
    penalty: preferences?.penalty_mode === 'none' ? 'none' : 'standard',
    limited: seconds !== null,
    minutes:
      seconds === null
        ? '45'
        : String(Math.min(MAX_MINUTES, Math.max(1, Math.ceil(seconds / 60)))),
  }
}

/** Why nothing can be created, or null if something can. */
export function blockedReason(estimate: Estimate): string | null {
  if (estimate.max_questions > 0) return null

  if (estimate.remaining_today === 0) {
    return 'Hoy has agotado tu límite de preguntas. Mañana tendrás más.'
  }
  if (estimate.available_chunks === 0) {
    return 'Lo que has elegido aún no tiene contenido procesado. Espera a que terminen de procesarse los documentos.'
  }

  return 'Con lo elegido no se puede generar ninguna pregunta ahora.'
}

export function defaultCount(max: number): number {
  return Math.min(DEFAULT_COUNT, max)
}

type Parsed = { ok: true; value: number } | { ok: false; message: string }

function parseWhole(text: string, min: number, max: number, rangeMessage: string): Parsed {
  const trimmed = text.trim()

  if (trimmed === '') return { ok: false, message: 'Escribe un número.' }
  if (!/^\d+$/.test(trimmed)) return { ok: false, message: 'Escribe un número entero.' }

  const value = Number(trimmed)

  return value < min || value > max
    ? { ok: false, message: rangeMessage }
    : { ok: true, value }
}

export function parseCount(text: string, max: number): Parsed {
  return parseWhole(text, 1, max, `Elige entre 1 y ${max} preguntas.`)
}

export function parseMinutes(text: string): Parsed {
  return parseWhole(text, 1, MAX_MINUTES, `Entre 1 y ${MAX_MINUTES} minutos.`)
}

/** What each mistake costs with n options, in words. */
export function penaltyHint(optionCount: number): string {
  return `Cada error resta 1/${optionCount - 1} de un acierto. Las preguntas en blanco no restan.`
}

type Values = { count: number; settings: Settings; minutes: number | null }

/** The body of POST /practices. Every field is explicit, the time included. */
export function buildBody(
  selection: Selection,
  { count, settings, minutes }: Values,
  requestId: string,
): CreateBody {
  return {
    document_ids: selection.documentIds,
    topic_ids: selection.topicIds,
    ...(selection.originTopicId ? { origin_topic_id: selection.originTopicId } : {}),
    question_count: count,
    option_count: settings.optionCount,
    penalty_mode: settings.penalty,
    // Left out would mean "the profile's"; null is "no limit".
    time_limit_seconds: settings.limited && minutes !== null ? minutes * 60 : null,
    client_request_id: requestId,
  }
}
