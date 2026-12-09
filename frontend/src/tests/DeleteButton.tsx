import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { ApiError } from '@/lib/api'
import { useApi } from '@/lib/api-context'
import { describeError } from '@/library/errors'

type Props = {
  id: number
  /** Questions already generated: they keep counting for today's limit. */
  generated: number
}

/** «Borrar test»: only offered for a test that has not been started. Asks first;
 * the server decides (and refuses a test that has started in the meantime). */
export function DeleteButton({ id, generated }: Props) {
  const api = useApi()
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const cancel = useRef<HTMLButtonElement>(null)
  // A ref, not state: a second click in the same instant must find it set.
  const sending = useRef(false)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [refused, setRefused] = useState(false)

  function openDialog() {
    setProblem(null)
    setRefused(false)
    setOpen(true)
  }

  async function remove() {
    if (sending.current) return

    sending.current = true
    setBusy(true)
    setProblem(null)

    try {
      await api(`/practices/${id}`, { method: 'DELETE' })
    } catch (error) {
      const status = error instanceof ApiError ? error.status : null

      // 404: it is already gone, which is what was wanted.
      if (status !== 404) {
        if (status === 409) {
          // It has started, or cannot go: close and show what it really is.
          setOpen(false)
          setRefused(true)
          await queryClient.invalidateQueries({ queryKey: ['practice', id] })
        } else {
          setProblem(describeError(error))
        }

        sending.current = false
        setBusy(false)

        return
      }
    }

    navigate('/')
    queryClient.removeQueries({ queryKey: ['practice', id] })
    void queryClient.invalidateQueries({ queryKey: ['practices'] })
  }

  return (
    <div className="flex flex-col items-start gap-3">
      {refused && (
        <p role="status" className="rounded-lg bg-warning-soft p-3 text-warning">
          Este test ya no se puede borrar.
        </p>
      )}
      <Button variant="outline" onClick={openDialog}>
        Borrar test
      </Button>
      <Dialog open={open} onOpenChange={(next) => !busy && setOpen(next)}>
        <DialogContent
          showCloseButton={false}
          // Focus starts on the safe choice, not on the one that deletes.
          onOpenAutoFocus={(event) => {
            event.preventDefault()
            cancel.current?.focus()
          }}
        >
          <DialogHeader>
            <DialogTitle>¿Borrar este test?</DialogTitle>
            <DialogDescription>
              {generated > 0
                ? 'Las preguntas ya generadas siguen contando para tu límite de hoy. El test desaparece de tu historial.'
                : 'No se te descontó nada. El test desaparece de tu historial.'}
            </DialogDescription>
          </DialogHeader>
          {problem && (
            <p role="alert" className="rounded-lg bg-destructive-soft p-3 text-destructive">
              No se ha podido borrar el test. {problem}
            </p>
          )}
          <DialogFooter>
            <Button
              ref={cancel}
              variant="outline"
              disabled={busy}
              onClick={() => setOpen(false)}
            >
              Cancelar
            </Button>
            <Button variant="destructive" disabled={busy} onClick={() => void remove()}>
              {busy ? 'Borrando…' : 'Borrar test'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
