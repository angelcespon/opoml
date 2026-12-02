// /biblioteca?carpeta=ID: folders, documents and uploads. The open folder is
// in the URL, so the browser's back button goes up and a link can be shared.

import { useEffect, useState } from 'react'
import { ChevronRight, Folder, FolderPlus, ListChecks, Pencil, Trash2 } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { Button } from '@/components/ui/button'
import { selectionPath } from '@/tests/selection'

import { ConfirmDialog, NameDialog, PickFolderDialog } from './Dialogs'
import { DocumentRow } from './DocumentRow'
import { describeError } from './errors'
import { useDocuments, useLibraryActions, useTopics } from './queries'
import {
  canCreateInside,
  childrenOf,
  descendantCount,
  documentsIn,
  folderOptions,
  MAX_DEPTH,
  pathTo,
} from './tree'
import type { DocumentItem } from './types'
import { UploadButton, UploadPanel } from './UploadPanel'

type Dialog =
  | { kind: 'newFolder' }
  | { kind: 'renameFolder' }
  | { kind: 'deleteFolder' }
  | { kind: 'renameDocument'; item: DocumentItem }
  | { kind: 'deleteDocument'; item: DocumentItem }
  | { kind: 'addToFolder'; item: DocumentItem }

/** How long «Deshacer» is offered. */
const UNDO_MS = 8000

type Undo = { folderId: number; documentId: number; name: string }

const href = (id: number | null) =>
  id === null ? '/biblioteca' : `/biblioteca?carpeta=${id}`

function Problem({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
      <p className="flex-1">{message}</p>
      <Button variant="outline" onClick={onRetry}>
        Reintentar
      </Button>
    </div>
  )
}

export function LibraryScreen() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const topics = useTopics()
  const documents = useDocuments()
  const actions = useLibraryActions()
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [undo, setUndo] = useState<Undo | null>(null)
  const [selection, setSelection] = useState<{ folderId: number | null; ids: number[] }>({
    folderId: null,
    ids: [],
  })

  // The offer to undo lasts a few seconds, then it goes away on its own.
  useEffect(() => {
    if (!undo) return

    const timer = setTimeout(() => setUndo(null), UNDO_MS)

    return () => clearTimeout(timer)
  }, [undo])

  const raw = params.get('carpeta')
  const wanted = raw === null ? null : /^\d+$/.test(raw) ? Number(raw) : NaN

  if (topics.isPending || documents.isPending) {
    return <p role="status">Cargando…</p>
  }

  if (topics.isError || documents.isError) {
    return (
      <Problem
        message={describeError(topics.error ?? documents.error)}
        onRetry={() => {
          void topics.refetch()
          void documents.refetch()
        }}
      />
    )
  }

  const folders = topics.data
  const path = wanted === null ? [] : Number.isNaN(wanted) ? null : pathTo(folders, wanted)

  if (path === null) {
    return (
      <div className="flex flex-col gap-3">
        <h1 className="text-2xl font-semibold">Biblioteca</h1>
        <p>Esa carpeta no existe. Quizá se borró.</p>
        <Link to={href(null)} className="font-medium underline">
          Ver todos mis documentos
        </Link>
      </div>
    )
  }

  const current = path.at(-1) ?? null
  const currentId = current?.id ?? null
  const subfolders = childrenOf(folders, currentId)
  const shown = documentsIn(documents.data, currentId)
  const close = () => setDialog(null)

  // The choice belongs to the folder where it was made: in another folder it
  // starts empty, so nothing is selected out of sight.
  const chosen = new Set(
    selection.folderId === currentId
      ? selection.ids.filter((id) => documents.data.some((item) => item.id === id && item.status === 'ready'))
      : [],
  )

  function toggle(id: number) {
    const next = new Set(chosen)

    if (!next.delete(id)) next.add(id)
    setSelection({ folderId: currentId, ids: [...next] })
  }

  const linkedIds = (item: DocumentItem) => new Set(item.topic_ids)

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-3">
        <h1 className="text-2xl font-semibold">Biblioteca</h1>
        <nav aria-label="Ruta de carpetas">
          <ol className="flex flex-wrap items-center gap-1">
            <li>
              <Link to={href(null)} className="flex min-h-11 items-center rounded-md px-2 font-medium hover:bg-muted">
                Todos mis documentos
              </Link>
            </li>
            {path.map((folder, index) => (
              <li key={folder.id} className="flex items-center gap-1">
                <ChevronRight aria-hidden className="size-4 text-muted-foreground" />
                {index === path.length - 1 ? (
                  <span aria-current="page" className="px-2 font-semibold wrap-anywhere">
                    {folder.name}
                  </span>
                ) : (
                  <Link to={href(folder.id)} className="flex min-h-11 items-center rounded-md px-2 hover:bg-muted wrap-anywhere">
                    {folder.name}
                  </Link>
                )}
              </li>
            ))}
          </ol>
        </nav>
      </div>

      <div className="flex flex-wrap gap-2">
        <UploadButton folderId={currentId} />
        {canCreateInside(folders, currentId) && (
          <Button variant="outline" onClick={() => setDialog({ kind: 'newFolder' })}>
            <FolderPlus aria-hidden /> Nueva carpeta
          </Button>
        )}
        {current && (
          <>
            <Button
              variant="outline"
              onClick={() =>
                navigate(selectionPath({ topicIds: [current.id], originTopicId: current.id }))
              }
            >
              <ListChecks aria-hidden /> Crear test de esta carpeta
            </Button>
            <Button variant="outline" onClick={() => setDialog({ kind: 'renameFolder' })}>
              <Pencil aria-hidden /> Renombrar carpeta
            </Button>
            <Button variant="outline" className="text-destructive" onClick={() => setDialog({ kind: 'deleteFolder' })}>
              <Trash2 aria-hidden /> Eliminar carpeta
            </Button>
          </>
        )}
      </div>
      {!canCreateInside(folders, currentId) && (
        <p className="text-sm text-muted-foreground">
          Las carpetas pueden tener como máximo {MAX_DEPTH} niveles.
        </p>
      )}

      <UploadPanel />

      {notice && (
        <p role="alert" className="rounded-lg bg-destructive-soft p-4 text-destructive">
          {notice}
        </p>
      )}

      {undo && (
        <div role="status" className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card p-4">
          <p className="min-w-0 flex-1 basis-56 wrap-anywhere">
            «{undo.name}» ya no está en esa carpeta. El documento se conserva.
          </p>
          <Button
            variant="outline"
            onClick={() => {
              const { folderId, documentId } = undo

              setUndo(null)
              actions
                .addToFolder(folderId, documentId)
                .catch((error) => setNotice(describeError(error)))
            }}
          >
            Deshacer
          </Button>
        </div>
      )}

      {subfolders.length > 0 && (
        <section aria-label="Carpetas">
          <ul className="grid gap-2 sm:grid-cols-2">
            {subfolders.map((folder) => (
              <li key={folder.id}>
                <Link
                  to={href(folder.id)}
                  className="flex min-h-11 items-center gap-3 rounded-lg border border-border bg-card p-4 font-medium hover:bg-muted"
                >
                  <Folder aria-hidden className="size-5 shrink-0 text-muted-foreground" />
                  <span className="wrap-anywhere">{folder.name}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {chosen.size > 0 && (
        <div role="status" className="flex flex-wrap items-center gap-3 rounded-lg border border-primary bg-accent p-4 text-accent-foreground">
          <p className="flex-1 basis-48 font-medium">
            {chosen.size} {chosen.size === 1 ? 'documento elegido' : 'documentos elegidos'}
          </p>
          <Button
            onClick={() =>
              navigate(
                selectionPath({ documentIds: [...chosen], originTopicId: currentId }),
              )
            }
          >
            Crear test con estos
          </Button>
          <Button
            variant="outline"
            onClick={() => setSelection({ folderId: currentId, ids: [] })}
          >
            Quitar selección
          </Button>
        </div>
      )}

      <section aria-label="Documentos" className="flex flex-col gap-2">
        {shown.length === 0 ? (
          <p className="text-muted-foreground">
            {current
              ? 'Esta carpeta no tiene documentos todavía. Sube un PDF o añade uno que ya tengas.'
              : 'Aún no has subido ningún documento. Empieza subiendo un PDF.'}
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {shown.map((item) => (
              <DocumentRow
                key={item.id}
                item={item}
                inFolder={current !== null}
                selected={chosen.has(item.id)}
                onToggleSelected={() => toggle(item.id)}
                onRename={() => setDialog({ kind: 'renameDocument', item })}
                onAddToFolder={() => setDialog({ kind: 'addToFolder', item })}
                onDelete={() => setDialog({ kind: 'deleteDocument', item })}
                onRemoveFromFolder={() => {
                  const folderId = currentId as number

                  setNotice(null)
                  actions
                    .removeFromFolder(folderId, item.id)
                    .then(() =>
                      setUndo({ folderId, documentId: item.id, name: item.filename }),
                    )
                    .catch((error) => setNotice(describeError(error)))
                }}
              />
            ))}
          </ul>
        )}
      </section>

      {dialog?.kind === 'newFolder' && (
        <NameDialog
          title="Nueva carpeta"
          description={
            current
              ? `Se creará dentro de «${current.name}».`
              : 'Se creará en el nivel superior.'
          }
          label="Nombre de la carpeta"
          submitLabel="Crear"
          maxLength={100}
          onSubmit={(name) => actions.createFolder(name, currentId)}
          onClose={close}
        />
      )}
      {dialog?.kind === 'renameFolder' && current && (
        <NameDialog
          title="Renombrar carpeta"
          description="El nombre no puede repetirse dentro de la misma carpeta."
          label="Nombre de la carpeta"
          initial={current.name}
          submitLabel="Guardar"
          maxLength={100}
          onSubmit={(name) => actions.renameFolder(current.id, name)}
          onClose={close}
        />
      )}
      {dialog?.kind === 'deleteFolder' && current && (
        <ConfirmDialog
          title={`¿Eliminar la carpeta «${current.name}»?`}
          description={`Se eliminarán la carpeta${
            descendantCount(folders, current.id) > 0
              ? ` y sus ${descendantCount(folders, current.id)} subcarpetas`
              : ''
          }. Los documentos no se borran: siguen en «Todos mis documentos».`}
          confirmLabel="Eliminar carpeta"
          onConfirm={() =>
            actions.deleteFolder(current.id, () =>
              navigate(href(current.parent_id)),
            )
          }
          onClose={close}
        />
      )}
      {dialog?.kind === 'renameDocument' && (
        <NameDialog
          title="Renombrar documento"
          description="El nombre se usa para identificar el documento en tus tests."
          label="Nombre del documento"
          initial={dialog.item.filename}
          submitLabel="Guardar"
          maxLength={255}
          onSubmit={(name) => actions.renameDocument(dialog.item.id, name)}
          onClose={close}
        />
      )}
      {dialog?.kind === 'deleteDocument' && (
        <ConfirmDialog
          title={`¿Eliminar «${dialog.item.filename}»?`}
          description="Se eliminarán el PDF y todo su contenido procesado, de todas las carpetas. Las preguntas que ya aparecieron en tus tests se conservan en tu historial con su explicación y sus referencias de página. Para borrarlo todo, elimina tu cuenta."
          confirmLabel="Eliminar documento"
          onConfirm={() => actions.deleteDocument(dialog.item.id)}
          onClose={close}
        />
      )}
      {dialog?.kind === 'addToFolder' && (
        <PickFolderDialog
          title="Añadir a otra carpeta"
          options={folderOptions(folders).filter(
            (option) => !linkedIds(dialog.item).has(option.id),
          )}
          onSubmit={(folderId) => actions.addToFolder(folderId, dialog.item.id)}
          onClose={close}
        />
      )}
    </div>
  )
}
