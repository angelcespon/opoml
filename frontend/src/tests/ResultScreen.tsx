// The result of a submitted test: its mark and how it was made.

import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { ApiError } from '@/lib/api'
import { describeError } from '@/library/errors'

import { useResult } from './queries'
import { describeMark, describeReason, formatPercentage, formatScore, totalOf } from './result'

const link = 'flex min-h-11 w-fit items-center font-medium underline'

function Count({ label, value }: { label: string; value: number }) {
  return (
    <div className="flex flex-col">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-2xl font-semibold tabular-nums">{value}</dd>
    </div>
  )
}

export function ResultScreen({ id }: { id: number }) {
  const result = useResult(id)

  if (result.isPending) return <p role="status">Cargando el resultado…</p>

  if (!result.data) {
    const missing = result.error instanceof ApiError && result.error.status === 404

    return (
      <>
        {missing ? (
          <p>Este test no existe.</p>
        ) : (
          <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
            <p>No se ha podido cargar el resultado. {describeError(result.error)}</p>
            <Button variant="outline" onClick={() => void result.refetch()}>
              Reintentar
            </Button>
          </div>
        )}
        <Link to="/" className={link}>
          Ir a Inicio
        </Link>
      </>
    )
  }

  const data = result.data

  return (
    <section aria-label="Resultado" className="flex flex-col gap-4">
      <h2 className="text-xl font-semibold">Resultado</h2>
      {data.submit_reason === 'timeout' && (
        <p role="status" className="rounded-lg bg-warning-soft p-3 text-warning">
          {describeReason(data.submit_reason)}
        </p>
      )}
      <Card>
        <CardContent className="flex flex-col gap-4">
          <p className="flex flex-col">
            <span className="text-sm text-muted-foreground">Nota (sobre 10)</span>
            <strong className="text-4xl tabular-nums">{formatScore(data.score)}</strong>
          </p>
          <dl className="grid grid-cols-3 gap-4">
            <Count label="Aciertos" value={data.correct} />
            <Count label="Errores" value={data.incorrect} />
            <Count label="En blanco" value={data.unanswered} />
          </dl>
          <p>
            Acertaste el <strong>{formatPercentage(data.accuracy_percentage)}</strong> de las{' '}
            {totalOf(data)} preguntas.
          </p>
          <p className="text-muted-foreground">{describeMark(data)}</p>
          {data.submit_reason === 'user' && (
            <p className="text-muted-foreground">{describeReason(data.submit_reason)}</p>
          )}
        </CardContent>
      </Card>
      <div className="flex flex-wrap gap-x-6">
        <Link to={`/tests/${id}/revision`} className={link}>
          Revisar las respuestas
        </Link>
        <Link to="/" className={link}>
          Ir a Inicio
        </Link>
        <Link to="/biblioteca" className={link}>
          Ir a la biblioteca
        </Link>
      </div>
    </section>
  )
}
