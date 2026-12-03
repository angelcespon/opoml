// Solving a test (one question at a time). Saving, the clock and submitting
// are in their own files; this puts them together.

import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { QuestionCard } from '@/components/test/QuestionCard'
import { QuestionPanel } from '@/components/test/QuestionPanel'
import { SubmitDialog } from '@/components/test/SubmitDialog'
import { Timer } from '@/components/test/Timer'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { useApi } from '@/lib/api-context'
import { describeError } from '@/library/errors'

import { questionIndex } from './practice-state'
import { SaveQueue } from './save-queue'
import { useQueueVersion, useRemaining } from './solver-hooks'
import { submitWithRetry } from './submit'
import type { Practice } from './types'

/** Tries to submit for 30 s when the time is up and the network is down. */
const AUTO_ATTEMPTS = 10
const AUTO_DELAY_MS = 3000

export function Solver({
  practice,
  receivedAt,
}: {
  practice: Practice
  /** When the browser got `practice` (for the clock). */
  receivedAt: number
}) {
  const api = useApi()
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [dialog, setDialog] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [missing, setMissing] = useState(false)
  // A ref: two clicks in one instant must find it already set.
  const submitLock = useRef(false)
  const endedLock = useRef(false)
  const id = practice.id

  // The queues live as long as the screen: they ask for the latest `api`.
  const apiRef = useRef(api)

  useEffect(() => {
    apiRef.current = api
  })

  async function readAgain() {
    await queryClient.invalidateQueries({ queryKey: ['practice', id] })
    void queryClient.invalidateQueries({ queryKey: ['practices'] })
  }

  /** The server says this test is not (or no longer) open for answers: stop
   * sending, read it again once, and let the screen change. No retries. */
  function ended(error: unknown) {
    if (!(error instanceof ApiError)) return
    if (error.status !== 404 && error.status !== 409) return
    if (endedLock.current) return

    endedLock.current = true
    answers.halt()
    flags.halt()

    if (error.status === 404) setMissing(true)
    else void readAgain()
  }

  const [answers] = useState(
    () =>
      new SaveQueue<number | null>(
        (question, option) =>
          apiRef.current(`/practices/${id}/questions/${question}/answer`, {
            method: 'PUT',
            body: JSON.stringify({ option_id: option }),
          }),
        (_key, error) => ended(error),
      ),
  )
  const [flags] = useState(
    () =>
      new SaveQueue<boolean>(
        (question, flagged) =>
          apiRef.current(`/practices/${id}/questions/${question}`, {
            method: 'PATCH',
            body: JSON.stringify({ is_flagged: flagged }),
          }),
        (_key, error) => ended(error),
      ),
  )

  useQueueVersion(answers)
  useQueueVersion(flags)

  const questions = practice.questions
  const total = questions.length
  const index = questionIndex(params.get('pregunta'), total)
  const question = questions[index]
  // Time is up: submit by ourselves, once. It waits for the answers still
  // being saved and, if the network fails, tries again.
  const remaining = useRemaining(practice.deadline_at, practice.server_now, receivedAt, () => {
    void submit(AUTO_ATTEMPTS)
  })
  const timeUp = remaining !== null && remaining <= 0

  const chosen = (q: (typeof questions)[number]) => answers.value(q.question_id, q.selected_option_id)
  const doubtful = (q: (typeof questions)[number]) => flags.value(q.question_id, q.is_flagged)
  const items = questions.map((q) => ({ answered: chosen(q) !== null, flagged: doubtful(q) }))

  function goTo(next: number) {
    setParams({ pregunta: String(Math.min(Math.max(next, 0), total - 1) + 1) }, { replace: true })
  }

  async function submit(attempts: number) {
    if (submitLock.current) return

    submitLock.current = true
    setSubmitting(true)
    setProblem(null)

    const outcome = await submitWithRetry({
      settle: () => Promise.all([answers.settled(), flags.settled()]).then(() => undefined),
      send: () => api(`/practices/${id}/submit`, { method: 'POST' }),
      attempts,
      delayMs: AUTO_DELAY_MS,
    })

    if (outcome.kind === 'done' || outcome.kind === 'changed') {
      // The screen changes when the test is read again as submitted.
      answers.halt()
      flags.halt()
      await readAgain()
    } else if (outcome.kind === 'missing') {
      setMissing(true)
    } else {
      setProblem(describeError(outcome.error))
    }

    submitLock.current = false
    setSubmitting(false)
  }

  if (missing) {
    return (
      <>
        <p>Este test no existe.</p>
        <Link to="/" className="flex min-h-11 w-fit items-center font-medium underline">
          Ir a Inicio
        </Link>
      </>
    )
  }

  if (!question) return <p>Este test no tiene preguntas.</p>

  const position = (key: number) => questions.findIndex((q) => q.question_id === key) + 1
  const lost = [
    ...answers.failedKeys().map((key) => `No se ha guardado tu respuesta en la pregunta ${position(key)}. Vuelve a elegirla.`),
    ...flags.failedKeys().map((key) => `No se ha guardado la marca de duda en la pregunta ${position(key)}.`),
  ]

  return (
    <div className="flex flex-col gap-4 lg:grid lg:grid-cols-3 lg:items-start">
      {remaining !== null && (
        // Its own row with a fixed height, so the card does not jump when the
        // clock turns amber and grows a label; stuck to the top on a phone so
        // it stays in sight however long the statement is.
        <div className="sticky top-0 z-10 -mx-4 flex min-h-12 items-center border-b border-border bg-background px-4 lg:static lg:col-span-3 lg:mx-0 lg:border-0 lg:px-0">
          <Timer seconds={remaining} />
        </div>
      )}
      <div className="flex flex-col gap-4 lg:col-span-2">
        {lost.map((message) => (
          <p key={message} role="alert" className="rounded-lg bg-destructive-soft p-3 text-destructive">
            {message}
          </p>
        ))}
        {submitting && (
          <p role="status" className="rounded-lg bg-muted p-3">
            {timeUp ? 'Se ha acabado el tiempo. Entregando el test…' : 'Entregando el test…'}
          </p>
        )}
        {problem && (
          <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
            <p>No se ha podido entregar el test. {problem}</p>
            <Button variant="outline" onClick={() => void submit(timeUp ? AUTO_ATTEMPTS : 1)}>
              Reintentar la entrega
            </Button>
          </div>
        )}
        <QuestionCard
          // A new card per question: its radio group starts clean.
          key={question.question_id}
          index={index}
          total={total}
          statement={question.statement}
          options={question.options}
          selectedId={chosen(question)}
          flagged={doubtful(question)}
          onSelect={(option) => answers.set(question.question_id, option, question.selected_option_id)}
          onFlag={() => flags.set(question.question_id, !doubtful(question), question.is_flagged)}
          onGoTo={goTo}
          onReview={() => setDialog(true)}
        />
      </div>
      <QuestionPanel items={items} current={index} onSelect={goTo} onSubmit={() => setDialog(true)} />
      <SubmitDialog
        open={dialog}
        onOpenChange={setDialog}
        items={items}
        onGoTo={goTo}
        onConfirm={() => {
          setDialog(false)
          void submit(1)
        }}
      />
    </div>
  )
}
