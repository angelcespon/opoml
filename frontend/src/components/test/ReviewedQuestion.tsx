// A graded question. The solution reaches the browser only in the review of a
// submitted test.

import { Check, Flag, Minus, X } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader } from '@/components/ui/card'

import type { Option } from './QuestionCard'

export type Source = {
  document_name: string
  page_numbers: number[]
  quote: string
}

type Props = {
  position: number
  statement: string
  options: Option[]
  selectedId: number | null
  correctId: number
  explanation: string
  sources: Source[]
  /** The user marked it as doubtful while solving. */
  flagged?: boolean
}

function Verdict({ selectedId, correct }: {
  selectedId: number | null
  correct: boolean
}) {
  if (selectedId === null) {
    return (
      <Badge variant="secondary">
        <Minus aria-hidden /> Sin contestar
      </Badge>
    )
  }

  return correct ? (
    <Badge className="bg-success-soft text-success">
      <Check aria-hidden /> Correcta
    </Badge>
  ) : (
    <Badge className="bg-destructive-soft text-destructive">
      <X aria-hidden /> Incorrecta
    </Badge>
  )
}

function ReviewedOption({ option, chosen, correct }: {
  option: Option
  chosen: boolean
  correct: boolean
}) {
  const [box, label, tone, Icon] = correct
    ? [
        'border-success bg-success-soft',
        chosen ? 'Respuesta correcta (la tuya)' : 'Respuesta correcta',
        'text-success',
        Check,
      ] as const
    : chosen
      ? [
          'border-destructive bg-destructive-soft',
          'Tu respuesta',
          'text-destructive',
          X,
        ] as const
      : ['border-border text-muted-foreground', '', '', null] as const

  return (
    <li className={`flex gap-3 rounded-lg border p-4 text-lg ${box}`}>
      {/* The empty box keeps the text of every option aligned. */}
      <span className="mt-1.5 size-5 shrink-0">
        {Icon && <Icon aria-hidden className={`size-5 ${tone}`} />}
      </span>
      <span>
        {label && (
          <span className={`block text-sm font-medium ${tone}`}>{label}</span>
        )}
        {option.content}
      </span>
    </li>
  )
}

export function ReviewedQuestion({
  position,
  statement,
  options,
  selectedId,
  correctId,
  explanation,
  sources,
  flagged = false,
}: Props) {
  return (
    <Card>
      <CardHeader className="gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-muted-foreground">Pregunta {position}</p>
          <Verdict selectedId={selectedId} correct={selectedId === correctId} />
        </div>
        {flagged && (
          <p className="flex items-center gap-2 text-sm text-warning">
            <Flag aria-hidden className="size-4 shrink-0" />
            Marcaste esta pregunta como dudosa.
          </p>
        )}
        {/* text-pretty: the base style balances every h3, which cuts a long
            statement well before the card's edge. */}
        <h3 className="max-w-reading text-lg font-medium text-pretty">{statement}</h3>
      </CardHeader>
      <CardContent className="flex max-w-reading flex-col gap-3">
        <ul className="flex flex-col gap-3">
          {options.map((option) => (
            <ReviewedOption
              key={option.id}
              option={option}
              chosen={option.id === selectedId}
              correct={option.id === correctId}
            />
          ))}
        </ul>
        <h4 className="mt-2 text-base font-semibold">Explicación</h4>
        <p className="text-lg">{explanation}</p>
        {sources.map((source) => (
          <blockquote
            key={source.quote}
            className="border-l-4 border-border pl-4 text-sm break-words text-muted-foreground"
          >
            «{source.quote}»
            <footer className="mt-1">
              {source.document_name} ·{' '}
              {source.page_numbers.length === 1 ? 'página' : 'páginas'}{' '}
              {source.page_numbers.join(', ')}
            </footer>
          </blockquote>
        ))}
      </CardContent>
    </Card>
  )
}
