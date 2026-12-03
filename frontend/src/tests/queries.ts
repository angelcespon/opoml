// Reading and creating tests through the API.

import { useQuery } from '@tanstack/react-query'

import { ApiError } from '@/lib/api'
import { useApi } from '@/lib/api-context'

import { readPractice } from './practice-parse'
import { readResult } from './result-parse'
import { readReviewQuestions } from './review-parse'
import { selectionKey } from './selection'
import type { Estimate, HistoryItem, Selection } from './types'

/** How often a test being generated is read again. */
export const PRACTICE_POLL_MS = 2000

const STATUSES = ['generating', 'ready', 'in_progress', 'submitted', 'failed']

const RECENT = 5

function isHistory(value: unknown): value is { total: number; items: HistoryItem[] } {
  const history = value as { total?: unknown; items?: unknown } | null

  return (
    typeof history?.total === 'number' &&
    Array.isArray(history.items) &&
    history.items.every(
      (item: Partial<HistoryItem> | null) =>
        typeof item?.id === 'number' &&
        STATUSES.includes(item.status as string) &&
        typeof item.question_count === 'number' &&
        typeof item.requested_question_count === 'number' &&
        Array.isArray(item.document_names),
    )
  )
}

/**
 * The latest tests, for Inicio. While one is being generated the list is read
 * again every few seconds (only while Inicio is open), so its progress moves
 * and it turns «Listo» by itself.
 */
export function useRecentTests() {
  const api = useApi()

  return useQuery({
    // Under «practices»: creating a test refreshes it.
    queryKey: ['practices', 'recent'],
    queryFn: async () => {
      const answer = await api<unknown>(`/practices?limit=${RECENT}`)

      if (!isHistory(answer)) {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      return answer
    },
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => item.status === 'generating')
        ? PRACTICE_POLL_MS
        : false,
  })
}

/**
 * A test and, while it is being generated, its progress. The polling lives in
 * the query: it runs only while the screen that uses it is open, only while
 * the status is «generating» and not while the tab is hidden.
 */
export function usePractice(id: number) {
  const api = useApi()

  return useQuery({
    queryKey: ['practice', id],
    queryFn: async () => {
      // Built from the allowed fields only: no solution can be kept in the state.
      const practice = readPractice(await api<unknown>(`/practices/${id}`))

      if (!practice) {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      return practice
    },
    refetchInterval: (query) =>
      query.state.data?.status === 'generating' ? PRACTICE_POLL_MS : false,
  })
}

/**
 * The result of a submitted test. Asking for it also grades a test whose time
 * ran out and nobody submitted (the server does it on this read), so a test
 * that expired while the user was away opens here with its mark. It never
 * changes afterwards: it is not read again by itself.
 */
export function useResult(id: number) {
  const api = useApi()

  return useQuery({
    queryKey: ['review', id],
    queryFn: async () => {
      const result = readResult(await api<unknown>(`/practices/${id}/review`))

      if (!result) {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      return result
    },
    staleTime: Infinity,
  })
}

/**
 * The questions of a submitted test with their solutions, for the review.
 * It is its own query, read only when the review is opened, so the result
 * screen keeps no solution. The server sends it only for a submitted test
 * (409 otherwise).
 */
export function useReview(id: number) {
  const api = useApi()

  return useQuery({
    queryKey: ['review-detail', id],
    queryFn: async () => {
      const questions = readReviewQuestions(await api<unknown>(`/practices/${id}/review`))

      if (!questions) {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      return questions
    },
    staleTime: Infinity,
  })
}

function isEstimate(value: unknown): value is Estimate {
  const estimate = value as Estimate | null

  return (
    typeof estimate?.max_questions === 'number' &&
    typeof estimate.available_chunks === 'number' &&
    typeof estimate.remaining_today === 'number' &&
    typeof estimate.ignored_documents === 'number' &&
    typeof estimate.few_chunks === 'boolean'
  )
}

/**
 * How many questions this selection allows right now. It is a POST that only
 * reads, so it is a query. It is read again when the window gets the focus
 * (the daily limit may have moved) and after a 422 or a 429.
 */
export function useEstimate(selection: Selection) {
  const api = useApi()

  return useQuery({
    queryKey: ['estimate', selectionKey(selection)],
    queryFn: async () => {
      const answer = await api<unknown>('/practices/estimate', {
        method: 'POST',
        body: JSON.stringify({
          document_ids: selection.documentIds,
          topic_ids: selection.topicIds,
        }),
      })

      if (!isEstimate(answer)) {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      return answer
    },
  })
}
