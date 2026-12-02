// /tests/nuevo?documentos=1,2&carpetas=3&origen=3: choose how the test is and
// create it. The selection comes from the library through the URL.

import { useQueryClient } from '@tanstack/react-query'
import { useMemo, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { RadioGroup } from '@/components/ui/radio-group'
import { ApiError } from '@/lib/api'
import { useApi } from '@/lib/api-context'
import { useMe } from '@/lib/me'
import { useDocuments, useTopics } from '@/library/queries'

import { Choice } from './Choice'
import { describeFailure, type Failure } from './errors'
import { EstimateNotice } from './EstimateNotice'
import {
  blockedReason,
  buildBody,
  defaultCount,
  initialSettings,
  MAX_MINUTES,
  parseCount,
  parseMinutes,
  penaltyHint,
  type OptionCount,
  type Penalty,
  type Settings,
} from './form'
import { useEstimate } from './queries'
import { RequestIds } from './request-id'
import { parseSelection } from './selection'
import type { PracticeCreated, Selection } from './types'

function BackToLibrary() {
  return (
    <Link to="/biblioteca" className="flex min-h-11 w-fit items-center font-medium underline">
      Volver a la biblioteca
    </Link>
  )
}

function SelectionSummary({ selection }: { selection: Selection }) {
  const documents = useDocuments()
  const topics = useTopics()

  const documentNames = selection.documentIds.map(
    (id) => documents.data?.find((item) => item.id === id)?.filename ?? `Documento ${id}`,
  )
  const folderNames = selection.topicIds.map(
    (id) => topics.data?.find((item) => item.id === id)?.name ?? `Carpeta ${id}`,
  )

  return (
    <section aria-label="Contenido elegido" className="flex flex-col gap-1">
      <h2 className="font-medium">Contenido elegido</h2>
      <ul className="flex flex-col gap-1 text-muted-foreground">
        {folderNames.map((name, index) => (
          <li key={`f${selection.topicIds[index]}`} className="wrap-anywhere">
            Carpeta «{name}» y sus subcarpetas
          </li>
        ))}
        {documentNames.map((name, index) => (
          <li key={`d${selection.documentIds[index]}`} className="wrap-anywhere">
            {name}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Configure({ selection }: { selection: Selection }) {
  const api = useApi()
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const estimate = useEstimate(selection)
  const me = useMe()

  const requestIds = useRef(new RequestIds())
  // A synchronous guard: state would update too late for a fast double click.
  const sending = useRef(false)
  const [submitting, setSubmitting] = useState(false)
  const [countText, setCountText] = useState<string | null>(null)
  const [changes, setChanges] = useState<Partial<Settings>>({})
  const [failure, setFailure] = useState<Failure | null>(null)

  if (estimate.isPending || me.isPending) return <p role="status">Cargando…</p>

  if (estimate.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
        <p>No se ha podido calcular cuántas preguntas puedes generar. {describeFailure(estimate.error).message}</p>
        <Button variant="outline" onClick={() => void estimate.refetch()}>
          Reintentar
        </Button>
      </div>
    )
  }

  const data = estimate.data
  const blocked = blockedReason(data)
  // If /me failed the saved preferences are not known: defaults are fine.
  const settings: Settings = { ...initialSettings(me.data?.preferences), ...changes }
  const countValue = countText ?? String(defaultCount(data.max_questions))
  const count = parseCount(countValue, data.max_questions)
  const minutes = settings.limited ? parseMinutes(settings.minutes) : null
  const valid = !blocked && count.ok && (minutes === null || minutes.ok)

  function change(patch: Partial<Settings>) {
    setChanges((current) => ({ ...current, ...patch }))
  }

  async function submit(event: FormEvent) {
    event.preventDefault()

    if (sending.current || !valid || !count.ok) return

    sending.current = true
    setSubmitting(true)
    setFailure(null)

    // The same request keeps its id, so a retry cannot create a second test.
    const draft = buildBody(
      selection,
      { count: count.value, settings, minutes: minutes?.ok ? minutes.value : null },
      '',
    )
    const id = requestIds.current.idFor(JSON.stringify(draft))
    const body = { ...draft, client_request_id: id }

    try {
      const created = await api<PracticeCreated>('/practices', {
        method: 'POST',
        body: JSON.stringify(body),
      })

      if (typeof created?.id !== 'number') {
        throw new ApiError(200, 'La API ha respondido algo inesperado.')
      }

      void queryClient.invalidateQueries({ queryKey: ['me'] })
      void queryClient.invalidateQueries({ queryKey: ['practices'] })
      // `sending` stays on: this screen is going away.
      // The configuration travels with the navigation, so the next screen can
      // offer to go back to it.
      navigate(`/tests/${created.id}`, {
        state: { configure: `${location.pathname}${location.search}` },
      })
    } catch (error) {
      // An answer that refused the request (4xx) ends this id; no answer keeps it.
      if (error instanceof ApiError) requestIds.current.answered(error.status)

      let problem = describeFailure(error)

      if (problem.kind === 'too-many' || problem.kind === 'limit') {
        const allowed = problem.kind === 'too-many' ? problem.max : problem.remaining

        if (allowed > 0) {
          setCountText(String(Math.min(count.value, allowed)))
          problem = { ...problem, message: `${problem.message} Hemos ajustado el número de preguntas.` }
        }
        if (problem.kind === 'limit') void queryClient.invalidateQueries({ queryKey: ['me'] })
        void estimate.refetch()
      }

      setFailure(problem)
      sending.current = false
      setSubmitting(false)
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <SelectionSummary selection={selection} />
      <EstimateNotice estimate={data} />

      {!blocked && (
        <form onSubmit={(event) => void submit(event)} noValidate className="flex flex-col gap-6">
          <div className="flex flex-col gap-2">
            <Label htmlFor="question-count">Número de preguntas</Label>
            <Input
              id="question-count"
              inputMode="numeric"
              autoComplete="off"
              className="max-w-40"
              value={countValue}
              aria-invalid={count.ok ? undefined : true}
              aria-describedby="question-count-help"
              onChange={(event) => setCountText(event.target.value)}
            />
            <p
              id="question-count-help"
              role={count.ok ? undefined : 'alert'}
              className={count.ok ? 'text-sm text-muted-foreground' : 'text-sm text-destructive'}
            >
              {count.ok ? `Entre 1 y ${data.max_questions}.` : count.message}
            </p>
          </div>

          <fieldset className="flex flex-col gap-2">
            <legend id="option-legend" className="mb-1 font-medium">
              Opciones por pregunta
            </legend>
            <RadioGroup
              aria-labelledby="option-legend"
              value={String(settings.optionCount)}
              onValueChange={(value) => change({ optionCount: Number(value) as OptionCount })}
            >
              {[3, 4, 5].map((n) => (
                <Choice key={n} value={String(n)}>
                  {n} opciones
                </Choice>
              ))}
            </RadioGroup>
          </fieldset>

          <fieldset className="flex flex-col gap-2">
            <legend id="penalty-legend" className="mb-1 font-medium">
              Penalización
            </legend>
            <RadioGroup
              aria-labelledby="penalty-legend"
              value={settings.penalty}
              onValueChange={(value) => change({ penalty: value as Penalty })}
            >
              <Choice value="standard">Con penalización</Choice>
              <Choice value="none">Sin penalización</Choice>
            </RadioGroup>
            <p className="text-sm text-muted-foreground">
              {settings.penalty === 'standard'
                ? penaltyHint(settings.optionCount)
                : 'Los errores no restan: solo cuentan los aciertos.'}
            </p>
          </fieldset>

          <fieldset className="flex flex-col gap-2">
            <legend id="time-legend" className="mb-1 font-medium">
              Tiempo
            </legend>
            <RadioGroup
              aria-labelledby="time-legend"
              value={settings.limited ? 'limited' : 'none'}
              onValueChange={(value) => change({ limited: value === 'limited' })}
            >
              <Choice value="none">Sin límite de tiempo</Choice>
              <Choice value="limited">Con límite de tiempo</Choice>
            </RadioGroup>
            {settings.limited && minutes && (
              <div className="mt-2 flex flex-col gap-2">
                <Label htmlFor="minutes">Minutos</Label>
                <Input
                  id="minutes"
                  inputMode="numeric"
                  autoComplete="off"
                  className="max-w-40"
                  value={settings.minutes}
                  aria-invalid={minutes.ok ? undefined : true}
                  aria-describedby="minutes-help"
                  onChange={(event) => change({ minutes: event.target.value })}
                />
                <p
                  id="minutes-help"
                  role={minutes.ok ? undefined : 'alert'}
                  className={minutes.ok ? 'text-sm text-muted-foreground' : 'text-sm text-destructive'}
                >
                  {minutes.ok
                    ? `Entre 1 y ${MAX_MINUTES} minutos. El reloj empieza al pulsar «Empezar», no al generar; hasta entonces no verás las preguntas.`
                    : minutes.message}
                </p>
              </div>
            )}
          </fieldset>

          {failure && (
            <p role="alert" className="rounded-lg bg-destructive-soft p-3 text-destructive">
              {failure.message}
            </p>
          )}

          <div className="flex flex-wrap gap-3">
            <Button type="submit" disabled={!valid || submitting}>
              {submitting ? 'Creando…' : 'Crear test'}
            </Button>
          </div>
        </form>
      )}
    </div>
  )
}

export function NewTestScreen() {
  const [params] = useSearchParams()
  const selection = useMemo(() => parseSelection(params), [params])

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">Nuevo test</h1>
      {selection ? (
        <Configure selection={selection} />
      ) : (
        <p>
          No hay documentos ni carpetas elegidos para el test. Elígelos en la biblioteca.
        </p>
      )}
      <BackToLibrary />
    </div>
  )
}
