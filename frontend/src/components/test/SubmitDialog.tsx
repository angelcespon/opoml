import { useRef } from 'react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

import type { PanelItem } from './QuestionPanel'

function Numbers({
  title,
  indexes,
  onGoTo,
}: {
  title: string
  indexes: number[]
  onGoTo: (index: number) => void
}) {
  if (indexes.length === 0) return null

  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-medium">
        {title}: {indexes.length}
      </h3>
      <ul className="flex flex-wrap gap-2">
        {indexes.map((index) => (
          <li key={index}>
            <Button
              variant="outline"
              size="icon"
              aria-label={`Ir a la pregunta ${index + 1}`}
              onClick={() => onGoTo(index)}
            >
              {index + 1}
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  items: PanelItem[]
  onGoTo: (index: number) => void
  onConfirm: () => void
}

/** Nothing is submitted without passing through here. */
export function SubmitDialog({
  open,
  onOpenChange,
  items,
  onGoTo,
  onConfirm,
}: Props) {
  const indexes = (wanted: (item: PanelItem) => boolean) =>
    items.flatMap((item, index) => (wanted(item) ? [index] : []))
  const keepReviewing = useRef<HTMLButtonElement>(null)
  const unanswered = indexes((item) => !item.answered)
  const flagged = indexes((item) => item.flagged)

  function goTo(index: number) {
    onOpenChange(false)
    onGoTo(index)
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showCloseButton={false}
        // Focus starts on the safe choice, not on the first number.
        onOpenAutoFocus={(event) => {
          event.preventDefault()
          keepReviewing.current?.focus()
        }}
      >
        <DialogHeader>
          <DialogTitle>¿Entregar el test?</DialogTitle>
          <DialogDescription>
            Después de entregar no podrás cambiar tus respuestas.
          </DialogDescription>
        </DialogHeader>
        {unanswered.length === 0 && <p>Has contestado todas las preguntas.</p>}
        <Numbers title="Sin contestar" indexes={unanswered} onGoTo={goTo} />
        <Numbers title="Dudosas" indexes={flagged} onGoTo={goTo} />
        <DialogFooter>
          <Button
            ref={keepReviewing}
            variant="outline"
            onClick={() => onOpenChange(false)}
          >
            Seguir revisando
          </Button>
          <Button onClick={onConfirm}>Entregar test</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
