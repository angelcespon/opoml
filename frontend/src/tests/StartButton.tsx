import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { useApi } from '@/lib/api-context'
import { describeError } from '@/library/errors'

/** «Empezar»: asks the server to start the clock and reads the test again,
 * which then comes with its questions. */
export function StartButton({ id, children }: { id: number; children: string }) {
  const api = useApi()
  const queryClient = useQueryClient()
  // A ref, not state: a second click in the same instant must find it set.
  const sending = useRef(false)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function start() {
    if (sending.current) return

    sending.current = true
    setBusy(true)
    setProblem(null)

    try {
      await api(`/practices/${id}/start`, { method: 'POST' })
      void queryClient.invalidateQueries({ queryKey: ['practices'] })
    } catch (error) {
      // 404 or 409: the test is not what we showed. Reading it again changes
      // the screen; anything else (the network) can be tried again.
      if (!(error instanceof ApiError && (error.status === 404 || error.status === 409))) {
        setProblem(describeError(error))
      }
    }

    // Repeating start is harmless on the server (only a ready test starts).
    await queryClient.invalidateQueries({ queryKey: ['practice', id] })
    sending.current = false
    setBusy(false)
  }

  return (
    <div className="flex flex-col items-start gap-3">
      {problem && (
        <p role="alert" className="rounded-lg bg-destructive-soft p-3 text-destructive">
          No se ha podido empezar el test. {problem}
        </p>
      )}
      <Button disabled={busy} onClick={() => void start()}>
        {busy ? 'Empezando…' : children}
      </Button>
    </div>
  )
}
