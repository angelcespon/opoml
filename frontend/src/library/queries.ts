// Reading and changing the library through the API.

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'

import { useApi } from '@/lib/api-context'

import type { DocumentItem, Topic } from './types'

/** How often the list is read again while a document is being processed. */
export const POLL_MS = 3000

export function useTopics() {
  const api = useApi()

  return useQuery({ queryKey: ['topics'], queryFn: () => api<Topic[]>('/topics') })
}

/**
 * The polling lives in the query: it runs only while this hook is mounted
 * (so, only on the screen that uses it), only while some document is still
 * processing, and not while the tab is hidden.
 */
export function useDocuments() {
  const api = useApi()

  return useQuery({
    queryKey: ['documents'],
    queryFn: () => api<DocumentItem[]>('/documents'),
    refetchInterval: (query) =>
      query.state.data?.some((item) => item.status === 'processing')
        ? POLL_MS
        : false,
  })
}

export function useLibraryActions() {
  const api = useApi()
  const queryClient = useQueryClient()

  return useMemo(() => {
    const json = (method: string, body: unknown) => ({
      method,
      body: JSON.stringify(body),
    })
    const refresh = (...keys: ('topics' | 'documents')[]) =>
      Promise.all(keys.map((key) => queryClient.invalidateQueries({ queryKey: [key] })))

    return {
      async createFolder(name: string, parentId: number | null) {
        await api('/topics', json('POST', { name, parent_id: parentId }))
        await refresh('topics')
      },
      async renameFolder(id: number, name: string) {
        await api(`/topics/${id}`, json('PATCH', { name }))
        await refresh('topics')
      },
      /** `afterDelete` runs before the lists are read again, so the screen can
       * leave the folder first instead of flashing «it does not exist». */
      async deleteFolder(id: number, afterDelete?: () => void) {
        await api(`/topics/${id}`, { method: 'DELETE' })
        afterDelete?.()
        // The documents stay, but they are no longer in those folders.
        await refresh('topics', 'documents')
      },
      async renameDocument(id: number, filename: string) {
        await api(`/documents/${id}`, json('PATCH', { filename }))
        await refresh('documents')
      },
      async deleteDocument(id: number) {
        await api(`/documents/${id}`, { method: 'DELETE' })
        await refresh('documents')
      },
      async addToFolder(folderId: number, documentId: number) {
        await api(`/topics/${folderId}/documents/${documentId}`, { method: 'PUT' })
        await refresh('documents')
      },
      async removeFromFolder(folderId: number, documentId: number) {
        await api(`/topics/${folderId}/documents/${documentId}`, { method: 'DELETE' })
        await refresh('documents')
      },
    }
  }, [api, queryClient])
}
