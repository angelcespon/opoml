import { AlertTriangle } from 'lucide-react'

import { blockedReason } from './form'
import type { Estimate } from './types'

const number = new Intl.NumberFormat('es-ES')

function Warning({ children }: { children: string }) {
  return (
    <p className="flex items-start gap-2 rounded-lg bg-warning-soft p-3 text-warning">
      <AlertTriangle aria-hidden className="mt-1 size-4 shrink-0" />
      <span>{children}</span>
    </p>
  )
}

/** The estimate and its warnings, in plain words. */
export function EstimateNotice({ estimate }: { estimate: Estimate }) {
  const blocked = blockedReason(estimate)
  const { ignored_documents: ignored } = estimate

  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      {blocked ? (
        <p role="alert" className="rounded-lg bg-destructive-soft p-3 text-destructive">
          {blocked}
        </p>
      ) : (
        <p className="text-lg">
          Puedes generar hasta{' '}
          <strong className="tabular-nums">{number.format(estimate.max_questions)}</strong>{' '}
          {estimate.max_questions === 1 ? 'pregunta' : 'preguntas'}.
        </p>
      )}
      <p className="text-sm text-muted-foreground">
        Hoy te {estimate.remaining_today === 1 ? 'queda' : 'quedan'}{' '}
        {number.format(estimate.remaining_today)}{' '}
        {estimate.remaining_today === 1 ? 'pregunta' : 'preguntas'} por generar.
      </p>
      {ignored > 0 && (
        <Warning>
          {ignored === 1
            ? 'Se ha omitido 1 documento de las carpetas elegidas porque aún se está procesando.'
            : `Se han omitido ${ignored} documentos de las carpetas elegidas porque aún se están procesando.`}
        </Warning>
      )}
      {estimate.few_chunks && !blocked && (
        <Warning>
          Hay poco contenido en lo que has elegido. El test podría salir con menos preguntas
          de las que pidas.
        </Warning>
      )}
    </div>
  )
}
