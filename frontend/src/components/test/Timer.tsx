import { AlarmClock, Clock } from 'lucide-react'

import { formatTime, timeLevel, type TimeLevel } from './time'

const STYLE: Record<TimeLevel, string> = {
  normal: 'text-foreground',
  low: 'bg-warning-soft text-warning',
  critical: 'bg-destructive-soft text-destructive',
  over: 'bg-destructive-soft text-destructive',
}

// Said in words too: colour alone would not tell everyone.
const LABEL: Record<TimeLevel, string> = {
  normal: '',
  low: 'Poco tiempo',
  critical: 'Último minuto',
  over: 'Tiempo agotado',
}

export function Timer({ seconds }: { seconds: number }) {
  const level = timeLevel(seconds)
  const Icon = level === 'normal' ? Clock : AlarmClock

  return (
    <div>
      <p
        data-level={level}
        className={`flex items-center gap-2 rounded-md px-2 py-1 text-base font-medium ${STYLE[level]}`}
      >
        <Icon aria-hidden className="size-5 shrink-0" />
        <span role="timer" aria-label="Tiempo restante" className="tabular-nums">
          {formatTime(seconds)}
        </span>
        {LABEL[level] && <span className="text-sm">{LABEL[level]}</span>}
      </p>
      {/* Read out once, when the level changes, not every second. Both
          regions exist from the start so that screen readers notice. */}
      <p className="sr-only" role="status">
        {level === 'low' ? 'Quedan menos de 5 minutos.' : ''}
      </p>
      <p className="sr-only" role="alert">
        {level === 'critical' ? 'Queda menos de un minuto.' : ''}
        {level === 'over' ? 'Se ha agotado el tiempo.' : ''}
      </p>
    </div>
  )
}
