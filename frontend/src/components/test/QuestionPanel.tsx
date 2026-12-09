import { ChevronDown, Flag } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'

export type PanelItem = { answered: boolean; flagged: boolean }

function describe(item: PanelItem, current: boolean) {
  return [
    current ? 'actual' : '',
    item.answered ? 'contestada' : 'sin contestar',
    item.flagged ? 'dudosa' : '',
  ]
    .filter(Boolean)
    .join(', ')
}

function style(item: PanelItem, current: boolean) {
  const base = item.flagged
    ? 'border-warning bg-warning-soft text-warning'
    : item.answered
      ? 'border-primary bg-primary text-primary-foreground'
      : 'border-input bg-card text-muted-foreground'

  return current ? `${base} ring-3 ring-ring` : base
}

type Props = {
  items: PanelItem[]
  current: number
  onSelect: (index: number) => void
  onSubmit: () => void
  /** Whether it starts open on small screens (always open on large ones). */
  defaultOpen?: boolean
}

export function QuestionPanel({
  items,
  current,
  onSelect,
  onSubmit,
  defaultOpen = false,
}: Props) {
  const [open, setOpen] = useState(defaultOpen)
  const answered = items.filter((item) => item.answered).length
  const flagged = items.filter((item) => item.flagged).length

  return (
    <Card>
      <CardContent className="flex flex-col gap-4">
        <h2 className="font-semibold">
          <button
            type="button"
            className="flex w-full items-center justify-between gap-3 rounded-md text-left focus-visible:ring-3 focus-visible:ring-ring lg:pointer-events-none"
            aria-expanded={open}
            aria-controls="question-panel"
            onClick={() => setOpen(!open)}
          >
            <span>
              Panel de preguntas
              <span className="block text-sm font-normal text-muted-foreground">
                {answered} de {items.length} contestadas · {flagged} dudosas
              </span>
            </span>
            <ChevronDown
              aria-hidden
              className={`size-5 shrink-0 transition-transform lg:hidden ${open ? 'rotate-180' : ''}`}
            />
          </button>
        </h2>
        <div
          id="question-panel"
          className={`flex-col gap-4 lg:flex ${open ? 'flex' : 'hidden'}`}
        >
          <ol className="grid grid-cols-5 justify-items-center gap-2">
            {items.map((item, index) => (
              <li key={index}>
                <button
                  type="button"
                  aria-label={`Pregunta ${index + 1}, ${describe(item, index === current)}`}
                  aria-current={index === current ? 'step' : undefined}
                  className={`relative flex size-11 items-center justify-center rounded-md border text-sm font-medium tabular-nums transition-opacity hover:opacity-80 focus-visible:ring-3 focus-visible:ring-ring ${style(item, index === current)}`}
                  onClick={() => onSelect(index)}
                >
                  {index + 1}
                  {item.flagged && (
                    <Flag aria-hidden className="absolute top-1 right-1 size-2.5" />
                  )}
                </button>
              </li>
            ))}
          </ol>
        </div>
        {/* Outside the collapsible part: always within reach on a phone. */}
        <Button variant="secondary" onClick={onSubmit}>
          Entregar
        </Button>
      </CardContent>
    </Card>
  )
}
