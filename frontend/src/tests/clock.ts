// The countdown. The user's clock is never trusted: the server says what time
// it is (`server_now`) and when the test ends (`deadline_at`); from then on
// only the time elapsed in this browser is added, which a wrong clock does not
// change.

/**
 * Seconds left, or null if the server's dates cannot be read.
 * `receivedAt` is when this browser got `serverNow`, `now` is now (both in ms).
 */
export function remainingSeconds(
  deadlineAt: string | null,
  serverNow: string,
  receivedAt: number,
  now: number,
): number | null {
  if (deadlineAt === null) return null

  const deadline = Date.parse(deadlineAt)
  const server = Date.parse(serverNow)

  if (Number.isNaN(deadline) || Number.isNaN(server)) return null

  // Rounded up: «00:01» is shown until the last instant.
  return Math.ceil((deadline - server - (now - receivedAt)) / 1000)
}
