// Thresholds and format of the countdown.

export const LOW_SECONDS = 5 * 60
export const CRITICAL_SECONDS = 60

export type TimeLevel = 'normal' | 'low' | 'critical' | 'over'

export function timeLevel(seconds: number): TimeLevel {
  if (seconds <= 0) return 'over'
  if (seconds <= CRITICAL_SECONDS) return 'critical'
  if (seconds <= LOW_SECONDS) return 'low'
  return 'normal'
}

/** 24:36, or 1:05:00 for an hour or more (tests last up to 3 hours). */
export function formatTime(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = String(total % 60).padStart(2, '0')

  return hours > 0
    ? `${hours}:${String(minutes).padStart(2, '0')}:${rest}`
    : `${String(minutes).padStart(2, '0')}:${rest}`
}
