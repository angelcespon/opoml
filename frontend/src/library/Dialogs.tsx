// The dialogs of the library: ask for a name, confirm, pick a folder. Each
// shows the API's refusal at the field and stays open until it works.

import { useState, type FormEvent, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import { describeError } from './errors'

type Shell = {
  title: string
  description?: ReactNode
  onClose: () => void
}

function useAction(action: () => Promise<void>, onClose: () => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function run(event?: FormEvent) {
    event?.preventDefault()
    if (busy) return // a double click must not send it twice

    setBusy(true)
    setError(null)

    try {
      await action()
      onClose()
    } catch (problem) {
      setError(describeError(problem))
      setBusy(false)
    }
  }

  return { busy, error, run }
}

export function NameDialog({
  title,
  description,
  label,
  initial = '',
  submitLabel,
  maxLength,
  onSubmit,
  onClose,
}: Omit<Shell, 'description'> & {
  description: string
  label: string
  initial?: string
  submitLabel: string
  maxLength: number
  onSubmit: (name: string) => Promise<void>
}) {
  const [name, setName] = useState(initial)
  const trimmed = name.trim()
  const { busy, error, run } = useAction(() => onSubmit(trimmed), onClose)

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent>
        <form onSubmit={run} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>{description}</DialogDescription>
          </DialogHeader>
          <div className="flex flex-col gap-2">
            <Label htmlFor="library-name">{label}</Label>
            <Input
              id="library-name"
              value={name}
              maxLength={maxLength}
              autoComplete="off"
              aria-invalid={error ? true : undefined}
              aria-describedby={error ? 'library-name-error' : undefined}
              onChange={(event) => setName(event.target.value)}
            />
            {error && (
              <p id="library-name-error" role="alert" className="text-destructive">
                {error}
              </p>
            )}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              Cancelar
            </Button>
            <Button type="submit" disabled={busy || trimmed === '' || trimmed === initial}>
              {submitLabel}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function ConfirmDialog({
  title,
  description,
  confirmLabel,
  onConfirm,
  onClose,
}: Shell & { confirmLabel: string; onConfirm: () => Promise<void> }) {
  const { busy, error, run } = useAction(onConfirm, onClose)

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        {error && (
          <p role="alert" className="text-destructive">
            {error}
          </p>
        )}
        <DialogFooter>
          {/* The safe choice comes first and takes the focus. */}
          <Button variant="outline" onClick={onClose} disabled={busy} autoFocus>
            Cancelar
          </Button>
          <Button variant="destructive" onClick={() => void run()} disabled={busy}>
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function PickFolderDialog({
  title,
  options,
  onSubmit,
  onClose,
}: Shell & {
  options: { id: number; label: string }[]
  onSubmit: (folderId: number) => Promise<void>
}) {
  const [chosen, setChosen] = useState<number | null>(null)
  const { busy, error, run } = useAction(
    () => onSubmit(chosen as number),
    onClose,
  )

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <DialogContent>
        <form onSubmit={run} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>
              El documento aparecerá también en esa carpeta; no se copia.
            </DialogDescription>
          </DialogHeader>
          {options.length === 0 ? (
            <p>No quedan carpetas a las que añadirlo.</p>
          ) : (
            <div className="flex flex-col gap-2">
              <Label htmlFor="library-folder">Carpeta</Label>
              <select
                id="library-folder"
                value={chosen ?? ''}
                onChange={(event) => setChosen(Number(event.target.value) || null)}
                className="h-11 rounded-md border border-input bg-background px-3 md:h-10"
              >
                <option value="">Elige una carpeta</option>
                {options.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.label}
                  </option>
                ))}
              </select>
            </div>
          )}
          {error && (
            <p role="alert" className="text-destructive">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={busy}>
              Cancelar
            </Button>
            <Button type="submit" disabled={busy || chosen === null}>
              Añadir
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
