// /tests/:id: a test that is being generated, or is ready, or failed. Solving
// it and its result are other screens.

import { Loader2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router'

import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { ApiError } from '@/lib/api'
import { describeError } from '@/library/errors'

import { describeLimit, STALL_MS, viewOf } from './practice-state'
import { usePractice } from './queries'
import { DeleteButton } from './DeleteButton'
import { ResultScreen } from './ResultScreen'
import { Solver } from './Solver'
import { StartButton } from './StartButton'
import type { Practice } from './types'

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

/** Says «it is slow» after a while without progress. It is keyed by the number
 * of questions done, so every advance starts the wait again. */
function StallNote() {
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), STALL_MS)

    return () => clearTimeout(timer)
  }, [])

  if (!slow) return null

  return (
    <p className="rounded-lg bg-warning-soft p-3 text-warning">
      Está tardando más de lo normal. Puedes seguir esperando o salir: el servidor lo
      reintenta solo y el test te esperará.
    </p>
  )
}

function Settings({ practice }: { practice: Practice }) {
  return (
    <ul className="flex flex-col gap-1 text-muted-foreground">
      <li>{describeLimit(practice.time_limit_seconds)}</li>
      <li>{practice.penalty_mode === 'none' ? 'Sin penalización' : 'Con penalización'}</li>
    </ul>
  )
}

function Links({ configure }: { configure?: string }) {
  const link =
    'flex min-h-11 w-fit items-center font-medium underline'

  return (
    <div className="flex flex-wrap gap-x-6">
      {configure && (
        <Link to={configure} className={link}>
          Volver a configurar
        </Link>
      )}
      <Link to="/" className={link}>
        Ir a Inicio
      </Link>
      <Link to="/biblioteca" className={link}>
        Ir a la biblioteca
      </Link>
    </div>
  )
}

export function PracticeScreen() {
  const { id } = useParams()
  const location = useLocation()
  const valid = id !== undefined && /^[1-9]\d{0,9}$/.test(id)
  // The configuration the test came from, to go back to it.
  const configure =
    typeof (location.state as { configure?: unknown } | null)?.configure === 'string'
      ? (location.state as { configure: string }).configure
      : undefined

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">Tu test</h1>
      {valid ? (
        <Loaded id={Number(id)} configure={configure} />
      ) : (
        <>
          <p>Este test no existe.</p>
          <Links />
        </>
      )}
    </div>
  )
}

function Loaded({ id, configure }: { id: number; configure?: string }) {
  const practice = usePractice(id)

  if (practice.isPending) return <p role="status">Cargando…</p>

  if (!practice.data) {
    const missing = practice.error instanceof ApiError && practice.error.status === 404

    return (
      <>
        {missing ? (
          <p>Este test no existe.</p>
        ) : (
          <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
            <p>No se ha podido cargar el test. {describeError(practice.error)}</p>
            <Button variant="outline" onClick={() => void practice.refetch()}>
              Reintentar
            </Button>
          </div>
        )}
        <Links />
      </>
    )
  }

  const data = practice.data
  const view = viewOf(data)

  return (
    <>
      {/* The last answer stays on screen if an update fails; it says so. */}
      {practice.isError && (
        <p role="status" className="rounded-lg bg-warning-soft p-3 text-warning">
          No se puede actualizar ahora mismo. Lo seguiremos intentando.
        </p>
      )}

      {view.kind === 'generating' && (
        <section aria-label="Generando el test" className="flex flex-col gap-3">
          <p className="flex items-center gap-2 text-lg">
            <Loader2 aria-hidden className="size-5 animate-spin motion-reduce:animate-none" />
            Generando tu test…
          </p>
          <Progress
            aria-label="Preguntas listas"
            value={view.total > 0 ? Math.round((view.done / view.total) * 100) : 0}
          />
          <p aria-live="polite" className="tabular-nums">
            {view.done} de {view.total} {view.total === 1 ? 'lista' : 'listas'}
          </p>
          <p className="text-muted-foreground">
            Puedes salir de esta pantalla: el test seguirá generándose y te esperará.
          </p>
          <StallNote key={view.done} />
          <Links />
        </section>
      )}

      {view.kind === 'ready' && (
        <section aria-label="Test listo" className="flex flex-col gap-3">
          <p className="text-lg">
            Tu test está listo: <strong>{plural(view.done, 'pregunta', 'preguntas')}</strong>.
          </p>
          <Settings practice={data} />
          <p className="text-muted-foreground">
            {data.time_limit_seconds === null
              ? 'Puedes empezar cuando quieras.'
              : `El reloj de ${describeLimit(data.time_limit_seconds)} no corre hasta que pulses «Empezar».`}
          </p>
          <StartButton id={data.id}>Empezar</StartButton>
          <Links configure={configure} />
          <DeleteButton id={data.id} generated={view.done} />
        </section>
      )}

      {view.kind === 'partial' && (
        <section aria-label="Test parcial" className="flex flex-col gap-3">
          <p className="text-lg">
            Se han generado{' '}
            <strong>
              {view.done} de {view.total}
            </strong>{' '}
            preguntas.
          </p>
          <p>
            No ha salido el test completo con ese contenido. Las{' '}
            {view.total - view.done} que faltan no cuentan para tu límite de hoy.
          </p>
          <Settings practice={data} />
          <p className="text-muted-foreground">
            Puedes empezar con las {view.done} que hay
            {data.time_limit_seconds === null
              ? ''
              : ` (el reloj de ${describeLimit(data.time_limit_seconds)} empieza al pulsar)`}{' '}
            o volver a configurar el test, por ejemplo con más contenido o menos preguntas.
          </p>
          <StartButton id={data.id}>{`Empezar con las ${view.done} que hay`}</StartButton>
          <Links configure={configure} />
          <DeleteButton id={data.id} generated={view.done} />
        </section>
      )}

      {view.kind === 'failed' && (
        <section aria-label="Test fallido" className="flex flex-col gap-3">
          <p role="alert" className="rounded-lg bg-destructive-soft p-3 text-destructive">
            No se ha podido generar el test. No se te ha descontado ninguna pregunta.
          </p>
          <p className="text-muted-foreground">
            Puedes volver a intentarlo, quizá con más contenido.
          </p>
          <Links configure={configure} />
          <DeleteButton id={data.id} generated={0} />
        </section>
      )}

      {view.kind === 'in_progress' && <Solver practice={data} receivedAt={practice.dataUpdatedAt} />}

      {view.kind === 'submitted' && <ResultScreen id={data.id} />}
    </>
  )
}
