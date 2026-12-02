// Reading and creating tests through the API.

import { useQuery } from '@tanstack/react-query'

import { ApiError } from '@/lib/api'
import { useApi } from '@/lib/api-context'

import { selectionKey } from './selection'
import type { Estimate, Selection } from './types'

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
