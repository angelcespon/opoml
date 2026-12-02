import { useQuery } from '@tanstack/react-query'
import { TriangleAlert } from 'lucide-react'

import { Button } from '@/components/ui/button'

/** Warns, on any screen, when the API cannot be used. It does not block: the
 *  API may simply not be started yet. */
export function ApiStatus({ check }: { check: () => Promise<string | null> }) {
  const health = useQuery({
    queryKey: ['api-health'],
    queryFn: check,
    retry: false,
    refetchOnWindowFocus: false,
  })

  if (!health.data) return null

  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 bg-warning-soft px-4 py-3 text-warning"
    >
      <TriangleAlert aria-hidden className="size-5 shrink-0" />
      {/* The basis makes the button drop under the text on a narrow screen. */}
      <p className="min-w-0 flex-1 basis-56">{health.data}</p>
      <Button
        variant="outline"
        disabled={health.isFetching}
        onClick={() => void health.refetch()}
      >
        {health.isFetching ? 'Comprobando…' : 'Volver a comprobar'}
      </Button>
    </div>
  )
}
