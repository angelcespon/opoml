// Hooks of the screen where a test is solved.

import { useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { remainingSeconds } from './clock'
import type { SaveQueue } from './save-queue'

/** Draws again whenever the queue changes. */
export function useQueueVersion<V>(queue: SaveQueue<V>) {
  return useSyncExternalStore(queue.subscribe, queue.getVersion)
}

/**
 * Seconds left, redrawn every second (and when the tab comes back, because a
 * hidden tab slows its timers down). null: the test has no time limit.
 * `receivedAt` is when `serverNow` arrived, so a wrong clock changes nothing.
 * `onTimeUp` is called once, the first time nothing is left.
 */
export function useRemaining(
  deadlineAt: string | null,
  serverNow: string,
  receivedAt: number,
  onTimeUp: () => void,
): number | null {
  const [now, setNow] = useState(() => Date.now())
  const timeUp = useRef(onTimeUp)
  const fired = useRef(false)

  useEffect(() => {
    timeUp.current = onTimeUp
  })

  useEffect(() => {
    if (deadlineAt === null) return

    // Runs from the timer and from the tab coming back, not from the effect.
    const tick = () => {
      const current = Date.now()

      setNow(current)

      const left = remainingSeconds(deadlineAt, serverNow, receivedAt, current)

      if (left !== null && left <= 0 && !fired.current) {
        fired.current = true
        timeUp.current()
      }
    }
    const timer = setInterval(tick, 1000)

    document.addEventListener('visibilitychange', tick)

    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [deadlineAt, serverNow, receivedAt])

  return remainingSeconds(deadlineAt, serverNow, receivedAt, now)
}
