// /tests/:id/revision: every question of a submitted test with the answer
// given, the right one, the explanation and where it comes from.

import { Link, useParams, useSearchParams } from 'react-router'

import { ReviewedQuestion } from '@/components/test/ReviewedQuestion'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { describeError } from '@/library/errors'

import { useReview } from './queries'
import { EMPTY_TEXT, FILTER_LABELS, FILTERS, applyFilter, countFor, parseFilter } from './review'

const link = 'flex min-h-11 w-fit items-center font-medium underline'

export function ReviewScreen() {
  const { id } = useParams()
  const valid = id !== undefined && /^[1-9]\d{0,9}$/.test(id)

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">Revisión</h1>
      {valid ? (
        <Loaded id={Number(id)} />
      ) : (
        <>
          <p>Este test no existe.</p>
          <Link to="/" className={link}>
            Ir a Inicio
          </Link>
        </>
      )}
    </div>
  )
}

function Loaded({ id }: { id: number }) {
  const review = useReview(id)
  const [params, setParams] = useSearchParams()
  const filter = parseFilter(params.get('filtro'))
  const back = (
    <Link to={`/tests/${id}`} className={link}>
      Volver al resultado
    </Link>
  )

  if (review.isPending) return <p role="status">Cargando la revisión…</p>

  if (!review.data) {
    const error = review.error
    const missing = error instanceof ApiError && error.status === 404
    // 409: it is not submitted yet; the answers must not be shown.
    const early = error instanceof ApiError && error.status === 409

    return (
      <>
        {missing ? (
          <p>Este test no existe.</p>
        ) : early ? (
          <p>Todavía no has entregado este test: la revisión estará disponible al entregarlo.</p>
        ) : (
          <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
            <p>No se ha podido cargar la revisión. {describeError(error)}</p>
            <Button variant="outline" onClick={() => void review.refetch()}>
              Reintentar
            </Button>
          </div>
        )}
        {missing || early ? (
          <Link to={early ? `/tests/${id}` : '/'} className={link}>
            {early ? 'Ir al test' : 'Ir a Inicio'}
          </Link>
        ) : (
          back
        )}
      </>
    )
  }

  const questions = review.data
  const shown = applyFilter(questions, filter)

  return (
    <>
      <div role="group" aria-label="Filtrar preguntas" className="flex flex-wrap gap-2">
        {FILTERS.map((name) => (
          <Button
            key={name}
            variant={name === filter ? 'default' : 'outline'}
            aria-pressed={name === filter}
            // Replaces: the filter is part of the address, not of the history.
            onClick={() => setParams(name === 'todas' ? {} : { filtro: name }, { replace: true })}
          >
            {FILTER_LABELS[name]} ({countFor(questions, name)})
          </Button>
        ))}
      </div>

      {shown.length === 0 ? (
        <p>{EMPTY_TEXT[filter]}</p>
      ) : (
        <ol className="flex flex-col gap-4">
          {shown.map((question) => (
            <li key={question.question_id}>
              <ReviewedQuestion
                flagged={question.is_flagged}
                position={question.position}
                statement={question.statement}
                options={question.options}
                selectedId={question.selected_option_id}
                correctId={question.correct_option_id}
                explanation={question.explanation}
                sources={question.sources}
              />
            </li>
          ))}
        </ol>
      )}
      {back}
    </>
  )
}
