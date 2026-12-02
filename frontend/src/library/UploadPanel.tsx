import { useRef } from 'react'
import { Upload as UploadIcon, X } from 'lucide-react'

import { Button } from '@/components/ui/button'

import { MAX_UPLOAD_MB } from './errors'
import { useUploads, type Upload } from './upload-context'

const LABEL: Record<Upload['state'], string> = {
  waiting: 'En cola',
  uploading: 'Subiendo…',
  done: 'Subido',
  error: 'Error',
}

export function UploadButton({ folderId }: { folderId: number | null }) {
  const { add } = useUploads()
  const input = useRef<HTMLInputElement>(null)

  return (
    <>
      <input
        ref={input}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        className="sr-only"
        tabIndex={-1}
        aria-label="Elegir PDF"
        onChange={(event) => {
          add(Array.from(event.target.files ?? []), folderId)
          event.target.value = '' // the same file can be chosen again
        }}
      />
      <Button onClick={() => input.current?.click()}>
        <UploadIcon aria-hidden /> Subir PDF
      </Button>
    </>
  )
}

export function UploadPanel() {
  const { items, retry, dismiss } = useUploads()

  if (items.length === 0) return null

  return (
    <section aria-label="Subidas" className="flex flex-col gap-2 rounded-lg border border-border bg-card p-4">
      <h2 className="font-medium">Subidas</h2>
      <p className="text-sm text-muted-foreground">
        Máximo {MAX_UPLOAD_MB} MB por PDF. Se suben uno tras otro; no cierres la pestaña hasta que terminen.
      </p>
      <ul className="flex flex-col divide-y divide-border">
        {items.map((item) => (
          <li key={item.key} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 first:pt-0 last:pb-0">
            <div className="min-w-0 flex-1 basis-56">
              <p className="line-clamp-2 wrap-anywhere">{item.file.name}</p>
              <p
                role={item.state === 'error' ? 'alert' : undefined}
                className={
                  item.state === 'error' || item.note
                    ? 'text-sm text-destructive'
                    : 'text-sm text-muted-foreground'
                }
              >
                {LABEL[item.state]}
                {item.message ? `: ${item.message}` : ''}
                {item.note ? `. ${item.note}` : ''}
              </p>
            </div>
            {item.state === 'error' && item.retryable && (
              <Button variant="outline" size="sm" onClick={() => retry(item.key)}>
                Reintentar
              </Button>
            )}
            {(item.state === 'done' || item.state === 'error') && (
              <Button
                variant="ghost"
                size="icon"
                aria-label={`Quitar ${item.file.name} de la lista`}
                onClick={() => dismiss(item.key)}
              >
                <X aria-hidden />
              </Button>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
