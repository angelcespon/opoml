import type { ReactNode } from 'react'

import { Label } from '@/components/ui/label'
import { RadioGroupItem } from '@/components/ui/radio-group'

/** One option of a radio group, as a bordered row that is easy to hit. */
export function Choice({
  value,
  children,
  disabled,
}: {
  value: string
  children: ReactNode
  disabled?: boolean
}) {
  return (
    <Label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-lg border border-input px-4 py-2 font-normal transition-colors hover:bg-muted has-data-[state=checked]:border-primary has-data-[state=checked]:bg-accent has-data-[state=checked]:text-accent-foreground">
      <RadioGroupItem value={value} disabled={disabled} />
      <span>{children}</span>
    </Label>
  )
}
