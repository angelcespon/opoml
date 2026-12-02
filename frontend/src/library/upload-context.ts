// The types and the hook of the upload queue; the provider is in UploadQueue.

import { createContext, useContext } from 'react'

import { MAX_UPLOAD_MB } from './errors'

export type UploadState = 'waiting' | 'uploading' | 'done' | 'error'

export type Upload = {
  key: number
  file: File
  folderId: number | null
  state: UploadState
  message?: string // why it failed
  note?: string // done, with a warning
  retryable: boolean // false if the file was never sent (not a PDF, too big)
  attempt: number // 0, then +1 per retry: tells one try from the next
}

export type Uploads = {
  items: Upload[]
  active: boolean
  add: (files: File[], folderId: number | null) => void
  retry: (key: number) => void
  dismiss: (key: number) => void
}

export const UploadsContext = createContext<Uploads | null>(null)

export function useUploads(): Uploads {
  const uploads = useContext(UploadsContext)

  if (!uploads) throw new Error('useUploads needs an UploadQueueProvider')

  return uploads
}

/** Why a file is not even tried, or null. */
export function problemWith(file: File): string | null {
  const isPdf =
    file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')

  if (!isPdf) return 'No es un PDF.'
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return `Supera los ${MAX_UPLOAD_MB} MB.`

  return null
}
