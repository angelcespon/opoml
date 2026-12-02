// The documents and folders of a new test travel in the URL:
//   /tests/nuevo?documentos=1,2&carpetas=3&origen=3
// so the screen survives a reload and a shared link, and is validated here.

import type { Selection } from './types'

/** The API accepts at most this many ids of each kind. */
export const MAX_IDS = 100

function ids(raw: string | null): number[] | null {
  if (raw === null || raw === '') return []

  const parts = raw.split(',')

  if (!parts.every((part) => /^[1-9]\d{0,9}$/.test(part))) return null

  return [...new Set(parts.map(Number))]
}

/** The selection in the URL, or null if it is empty or not valid. */
export function parseSelection(params: URLSearchParams): Selection | null {
  const documentIds = ids(params.get('documentos'))
  const topicIds = ids(params.get('carpetas'))
  const origin = params.get('origen')

  if (documentIds === null || topicIds === null) return null
  if (documentIds.length + topicIds.length === 0) return null
  if (documentIds.length > MAX_IDS || topicIds.length > MAX_IDS) return null
  if (origin !== null && !/^[1-9]\d{0,9}$/.test(origin)) return null

  return {
    documentIds,
    topicIds,
    originTopicId: origin === null ? null : Number(origin),
  }
}

export function selectionPath(selection: Partial<Selection>): string {
  const params = new URLSearchParams()

  if (selection.documentIds?.length) {
    params.set('documentos', selection.documentIds.join(','))
  }
  if (selection.topicIds?.length) params.set('carpetas', selection.topicIds.join(','))
  if (selection.originTopicId) params.set('origen', String(selection.originTopicId))

  return `/tests/nuevo?${params}`
}

/** A stable text for the selection, to key the estimate query. */
export function selectionKey(selection: Selection): string {
  return JSON.stringify([
    [...selection.documentIds].sort((a, b) => a - b),
    [...selection.topicIds].sort((a, b) => a - b),
  ])
}
