// «Tests recientes» of Inicio: never blank (loading, error, empty or the list).

import { Loader2 } from 'lucide-react'
import { Link } from 'react-router'

import { DocumentName } from '@/components/DocumentName'
import { Button } from '@/components/ui/button'
import { describeError } from '@/library/errors'

import { useRecentTests } from './queries'
import { describeDate, describeDocuments, describeItem, type Tone } from './recent'

const TONE: Record<Tone, string> = {
  normal: 'text-muted-foreground',
  working: 'text-warning',
  problem: 'text-destructive',
}

export function RecentTests() {
  const recent = useRecentTests()

  return (
    <section aria-labelledby="recent-title" className="flex flex-col gap-3">
      <h2 id="recent-title" className="text-lg font-semibold">
        Tests recientes
      </h2>

      {recent.isError && !recent.data ? (
        <div role="alert" className="flex flex-col items-start gap-3 rounded-lg bg-destructive-soft p-4 text-destructive">
          <p>No se han podido cargar tus tests. {describeError(recent.error)}</p>
          <Button variant="outline" onClick={() => void recent.refetch()}>
            Reintentar
          </Button>
        </div>
      ) : recent.data ? (
        recent.data.items.length === 0 ? (
          <p className="text-muted-foreground">
            Todavía no has creado ningún test.{' '}
            <Link to="/biblioteca" className="font-medium text-foreground underline">
              Elige documentos en la biblioteca
            </Link>{' '}
            para crear el primero.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {recent.data.items.map((item) => {
              const { label, tone } = describeItem(item)

              return (
                <li key={item.id}>
                  <Link
                    to={`/tests/${item.id}`}
                    className="flex min-h-11 flex-col gap-1 rounded-lg border border-border bg-card p-4 hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring"
                  >
                    <DocumentName name={describeDocuments(item.document_names)} />
                    <span className={`flex flex-wrap items-center gap-x-2 text-sm ${TONE[tone]}`}>
                      {tone === 'working' && (
                        <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
                      )}
                      {label}
                      <span className="text-muted-foreground">· {describeDate(item.created_at)}</span>
                    </span>
                  </Link>
                </li>
              )
            })}
          </ul>
        )
      ) : (
        <p role="status">Cargando…</p>
      )}
    </section>
  )
}
