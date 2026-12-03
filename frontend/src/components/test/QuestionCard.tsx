import { Eraser, Flag } from 'lucide-react'
import type { ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group'

export type Option = { id: number; content: string }

type Props = {
  index: number
  total: number
  statement: string
  options: Option[]
  selectedId: number | null
  flagged: boolean
  timer?: ReactNode
  onSelect: (optionId: number | null) => void
  onFlag: () => void
  onGoTo: (index: number) => void
  onReview: () => void
}

export function QuestionCard({
  index,
  total,
  statement,
  options,
  selectedId,
  flagged,
  timer,
  onSelect,
  onFlag,
  onGoTo,
  onReview,
}: Props) {
  const last = index === total - 1

  return (
    <Card className="shadow-card">
      <CardHeader className="gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted-foreground tabular-nums">
            Pregunta {index + 1} de {total}
          </p>
          {timer}
        </div>
        {/* text-pretty: the base style balances every h2 (right for short
            titles), which cuts a long statement well before the card's edge. */}
        <h2 id="question" className="max-w-reading text-lg font-medium text-pretty">
          {statement}
        </h2>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <RadioGroup
          value={selectedId === null ? '' : String(selectedId)}
          onValueChange={(value) => onSelect(Number(value))}
          aria-labelledby="question"
          className="gap-3"
        >
          {options.map((option) => (
            <Label
              key={option.id}
              className="flex cursor-pointer items-start gap-3 rounded-lg border border-input p-4 text-lg font-normal transition-colors hover:bg-muted has-data-[state=checked]:border-primary has-data-[state=checked]:bg-accent has-data-[state=checked]:text-accent-foreground"
            >
              <RadioGroupItem value={String(option.id)} className="mt-1.5" />
              <span className="max-w-reading">{option.content}</span>
            </Label>
          ))}
        </RadioGroup>

        <div className="flex flex-wrap justify-between gap-3">
          <Button
            variant="outline"
            disabled={selectedId === null}
            onClick={() => onSelect(null)}
          >
            <Eraser aria-hidden />
            Quitar respuesta
          </Button>
          <Button variant="outline" aria-pressed={flagged} onClick={onFlag}>
            <Flag aria-hidden />
            {flagged ? 'Quitar la duda' : 'Marcar como dudosa'}
          </Button>
        </div>
        <div className="flex justify-between gap-3 border-t border-border pt-4">
          <Button
            variant="secondary"
            disabled={index === 0}
            onClick={() => onGoTo(index - 1)}
          >
            Anterior
          </Button>
          {last ? (
            <Button onClick={onReview}>Revisar y entregar</Button>
          ) : (
            <Button onClick={() => onGoTo(index + 1)}>Siguiente</Button>
          )}
        </div>
      </CardContent>
    </Card>
  )
}
