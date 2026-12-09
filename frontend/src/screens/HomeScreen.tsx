// For now: today's limit from GET /me. It also shows that the whole chain
// works (login, token, CORS and the API).
//
// The card is never empty: loading, error or data. An answer that is not what
// the API sends is an error, not a blank card.

import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { useMe } from '@/lib/me'
import { RecentTests } from '@/tests/RecentTests'

const number = new Intl.NumberFormat('es-ES')

export function HomeScreen() {
  const me = useMe()

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-2xl font-semibold">Inicio</h1>
      <Card>
        <CardContent aria-live="polite">
          {me.isError ? (
            <div className="flex flex-col items-start gap-3">
              <p className="text-destructive">
                No se han podido cargar tus datos. {me.error.message}
              </p>
              <Button variant="outline" onClick={() => void me.refetch()}>
                Reintentar
              </Button>
            </div>
          ) : me.data ? (
            <p className="text-lg">
              Hoy puedes generar{' '}
              <strong className="tabular-nums">
                {number.format(me.data.usage.remaining)}
              </strong>{' '}
              de {number.format(me.data.usage.limit)} preguntas.
            </p>
          ) : (
            <p>Cargando…</p>
          )}
        </CardContent>
      </Card>
      <RecentTests />
    </div>
  )
}
