// PDFs go up one after another, each with its own state and error. The queue
// lives above the screens, so leaving the library does not cancel it; signing
// out does.

import { useQueryClient } from '@tanstack/react-query'
import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  type ReactNode,
} from 'react'

import { useApi } from '@/lib/api-context'

import { describeError } from './errors'
import type { DocumentItem } from './types'
import { problemWith, UploadsContext, type Upload, type Uploads } from './upload-context'

type Action =
  | { type: 'add'; items: Upload[] }
  | { type: 'start'; key: number }
  | { type: 'finish'; key: number; state: 'done' | 'error'; message?: string; note?: string }
  | { type: 'retry'; key: number }
  | { type: 'dismiss'; key: number }

function reduce(items: Upload[], action: Action): Upload[] {
  const change = (key: number, patch: Partial<Upload>) =>
    items.map((item) => (item.key === key ? { ...item, ...patch } : item))

  switch (action.type) {
    case 'add':
      return [...items, ...action.items]
    case 'start':
      return change(action.key, { state: 'uploading' })
    case 'finish':
      return change(action.key, {
        state: action.state,
        message: action.message,
        note: action.note,
      })
    case 'retry':
      return items.map((item) =>
        item.key === action.key
          ? { ...item, state: 'waiting', message: undefined, attempt: item.attempt + 1 }
          : item,
      )
    case 'dismiss':
      return items.filter((item) => item.key !== action.key)
  }
}

const TEN_MINUTES = 10 * 60 * 1000

export function UploadQueueProvider({ children }: { children: ReactNode }) {
  const api = useApi()
  const queryClient = useQueryClient()
  const [items, dispatch] = useReducer(reduce, [])
  const nextKey = useRef(1)
  const started = useRef(new Set<string>())
  const active = items.some(
    (item) => item.state === 'waiting' || item.state === 'uploading',
  )

  const add = useCallback((files: File[], folderId: number | null) => {
    dispatch({
      type: 'add',
      items: files.map((file) => {
        const problem = problemWith(file)

        return {
          key: nextKey.current++,
          file,
          folderId,
          state: problem ? 'error' : 'waiting',
          message: problem ?? undefined,
          retryable: !problem,
          attempt: 0,
        }
      }),
    })
  }, [])

  // The queue belongs to the signed-in session: when this provider goes away
  // (signing out takes the layout off the screen) the upload in progress is
  // aborted and the rest never starts. A new session starts with an empty
  // queue because the state dies with the component.
  const life = useRef<AbortController | null>(null)

  useEffect(() => {
    life.current = new AbortController()

    return () => life.current?.abort()
  }, [])

  // One at a time: the next one starts when none is uploading.
  useEffect(() => {
    if (items.some((item) => item.state === 'uploading')) return

    const next = items.find((item) => item.state === 'waiting')
    if (!next) return

    // React may run an effect twice with the same data (StrictMode): this
    // makes sure each try of each file is sent only once.
    const id = `${next.key}:${next.attempt}`

    if (started.current.has(id)) return

    started.current.add(id)
    dispatch({ type: 'start', key: next.key })

    const queueSignal = life.current!.signal
    // This upload stops when the queue is cancelled or after ten minutes.
    const own = new AbortController()
    const cancel = () => own.abort(queueSignal.reason)
    const timer = setTimeout(
      () => own.abort(new DOMException('Too slow', 'TimeoutError')),
      TEN_MINUTES,
    )

    queueSignal.addEventListener('abort', cancel)

    void (async () => {
      let created: DocumentItem

      try {
        const body = new FormData()
        body.append('file', next.file)
        created = await api<DocumentItem>('/documents', {
          method: 'POST',
          body,
          signal: own.signal,
        })
      } catch (error) {
        if (!queueSignal.aborted) {
          dispatch({ type: 'finish', key: next.key, state: 'error', message: describeError(error) })
        }
        return
      } finally {
        clearTimeout(timer)
        queueSignal.removeEventListener('abort', cancel)
      }

      // Signed out while the file was on its way: nothing else is sent.
      if (queueSignal.aborted) return

      let note: string | undefined

      if (next.folderId !== null) {
        try {
          await api(`/topics/${next.folderId}/documents/${created.id}`, { method: 'PUT' })
        } catch (error) {
          note = `Subido, pero no se ha podido añadir a la carpeta. ${describeError(error)}`
        }
      }

      dispatch({ type: 'finish', key: next.key, state: 'done', note })
      void queryClient.invalidateQueries({ queryKey: ['documents'] })
    })()
  }, [items, api, queryClient])

  // Closing the tab would cut the upload that is going on.
  useEffect(() => {
    if (!active) return

    const warn = (event: BeforeUnloadEvent) => event.preventDefault()

    window.addEventListener('beforeunload', warn)

    return () => window.removeEventListener('beforeunload', warn)
  }, [active])

  const value = useMemo<Uploads>(
    () => ({
      items,
      active,
      add,
      retry: (key) => dispatch({ type: 'retry', key }),
      dismiss: (key) => dispatch({ type: 'dismiss', key }),
    }),
    [items, active, add],
  )

  return <UploadsContext.Provider value={value}>{children}</UploadsContext.Provider>
}
