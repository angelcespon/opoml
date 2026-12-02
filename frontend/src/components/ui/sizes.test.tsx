// Touch targets: below the md breakpoint every control is at least 44 px tall.
// (The class names are checked; the real layout was measured in a browser.)

import { describe, expect, test } from 'vitest'

import { buttonVariants } from './button'

/** The height that applies on a phone, in Tailwind units of 4 px. */
function phoneHeight(classes: string): number {
  const found = classes
    .split(/\s+/)
    .map((name) => /^(?:h|size)-(\d+)$/.exec(name))
    .filter((match) => match !== null)

  return Math.max(0, ...found.map((match) => Number(match[1])))
}

describe('button sizes on a phone', () => {
  test.each([
    'default', 'xs', 'sm', 'lg', 'icon', 'icon-xs', 'icon-sm', 'icon-lg',
  ] as const)('%s is at least 44 px', (size) => {
    expect(phoneHeight(buttonVariants({ size }))).toBeGreaterThanOrEqual(11)
  })
})
