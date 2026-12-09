// Components pass their own classes to a base style: cn must keep only the
// last one of each kind, also for the colours and sizes of our theme.
// (Without this, a Badge given bg-success-soft would keep its bg-primary and
// the winner would depend on the order of the CSS.)

import { cn } from 'cn'
import { describe, expect, test } from 'vitest'

describe('cn', () => {
  test.each([
    ['bg-primary text-sm', 'bg-success-soft text-lg', 'bg-success-soft text-lg'],
    ['bg-destructive-soft text-destructive', 'bg-warning-soft', 'text-destructive bg-warning-soft'],
    ['h-11 md:h-10', 'h-12', 'md:h-10 h-12'],
    ['p-2', 'p-4', 'p-4'],
    ['rounded-md', 'rounded-lg', 'rounded-lg'],
  ])('%s + %s', (base, extra, expected) => {
    expect(cn(base, extra).split(' ').sort()).toEqual(expected.split(' ').sort())
  })

  test('ignores what is not a class', () => {
    expect(cn('a', false, undefined, null, 'b')).toBe('a b')
  })
})
