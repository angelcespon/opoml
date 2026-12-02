import { FolderMinus, FolderPlus, Loader2, Pencil, Trash2 } from 'lucide-react'

import { DocumentName } from '@/components/DocumentName'
import { Button } from '@/components/ui/button'

import type { DocumentItem } from './types'

function Status({ item }: { item: DocumentItem }) {
  if (item.status === 'processing') {
    return (
      <p className="flex items-center gap-2 text-warning">
        <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
        Procesando…
      </p>
    )
  }

  if (item.status === 'failed') {
    return (
      <p className="text-destructive">
        No se ha podido procesar.
        {item.error_message ? ` ${item.error_message}` : ''}
      </p>
    )
  }

  const pages = item.page_count ? `${item.page_count} páginas · ` : ''

  return (
    <p className="text-sm text-muted-foreground">
      {pages}
      {item.question_count} preguntas
    </p>
  )
}

type Props = {
  item: DocumentItem
  /** Set inside a folder: offers «Quitar de esta carpeta». */
  inFolder: boolean
  onRename: () => void
  onAddToFolder: () => void
  onRemoveFromFolder: () => void
  onDelete: () => void
}

export function DocumentRow({
  item,
  inFolder,
  onRename,
  onAddToFolder,
  onRemoveFromFolder,
  onDelete,
}: Props) {
  const name = item.filename

  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-card p-4">
      <div className="min-w-0 flex-1 basis-56">
        <DocumentName name={name} />
        <Status item={item} />
      </div>
      <div className="flex gap-1">
        <Button variant="ghost" size="icon" aria-label={`Renombrar ${name}`} title="Renombrar" onClick={onRename}>
          <Pencil aria-hidden />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Añadir ${name} a otra carpeta`}
          title="Añadir a otra carpeta"
          onClick={onAddToFolder}
        >
          <FolderPlus aria-hidden />
        </Button>
        {inFolder && (
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Quitar ${name} de esta carpeta`}
            title="Quitar de esta carpeta (el documento se conserva)"
            onClick={onRemoveFromFolder}
          >
            <FolderMinus aria-hidden />
          </Button>
        )}
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Eliminar ${name}`}
          title="Eliminar el documento de todas partes"
          className="text-destructive"
          onClick={onDelete}
        >
          <Trash2 aria-hidden />
        </Button>
      </div>
    </li>
  )
}
